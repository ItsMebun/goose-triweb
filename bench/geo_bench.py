#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Per-region reliability benchmark for triweb.

Runs the same query set once per configured region, setting TRIWEB_PROXY for
proxied regions and clearing proxy variables for direct/no-proxy regions.
Results are appended/persisted as timestamped JSONL rows; the summary reports
success/error/latency/backends per region.

Honesty rule: only labels actually executed in this run appear in
regions_measured.  The built-in --mock-self-test uses loopback labels
(local_direct and local_proxy) and is an infrastructure test, not a geographic
measurement.

Examples:
  python3 bench/geo_bench.py --regions direct=direct,eu=socks5h://proxy.example:1080 \\
      --limit 10 --output bench/results/geo.jsonl --summary-json bench/results/geo_summary.json
  python3 bench/geo_bench.py --regions-file bench/regions.template.json --limit 10
  python3 bench/geo_bench.py --mock-self-test --limit 4
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import longitudinal_bench as lb  # noqa: E402

DEFAULT_QUERIES = HERE / "queries_120.json"
DEFAULT_OUTPUT = HERE / "results" / "geo.jsonl"
DEFAULT_MOCK_OUTPUT = HERE / "results" / "geo_selftest.jsonl"

DIRECT_VALUES = {"", "direct", "none", "no-proxy", "noproxy", "null"}


def normalize_proxy(value) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if s.lower() in DIRECT_VALUES:
        return None
    return s


def parse_regions_arg(spec: str) -> list[dict]:
    regions: list[dict] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            label, value = part.split("=", 1)
            label = label.strip()
            proxy = normalize_proxy(value)
        else:
            label = part
            proxy = None
        if not label:
            raise SystemExit("empty region label in --regions")
        regions.append({"label": label, "proxy_url": proxy})
    if not regions:
        raise SystemExit("--regions did not contain any labels")
    labels = [r["label"] for r in regions]
    if len(set(labels)) != len(labels):
        raise SystemExit("duplicate region labels in --regions")
    return regions


def load_regions_file(path: str | Path) -> list[dict]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    raw = doc.get("regions", doc) if isinstance(doc, dict) else doc
    regions: list[dict] = []
    if isinstance(raw, dict):
        for label, value in raw.items():
            regions.append({"label": str(label), "proxy_url": normalize_proxy(value)})
    elif isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict) or not item.get("label"):
                raise SystemExit(f"{path}: each region needs a label")
            regions.append({"label": str(item["label"]),
                            "proxy_url": normalize_proxy(item.get("proxy_url", item.get("proxy")))})
    else:
        raise SystemExit(f"{path}: expected regions list or mapping")
    if not regions:
        raise SystemExit(f"{path}: no regions found")
    labels = [r["label"] for r in regions]
    if len(set(labels)) != len(labels):
        raise SystemExit(f"{path}: duplicate region labels")
    return regions


def _proxy_scheme(proxy_url: str | None) -> str | None:
    if not proxy_url:
        return None
    if "://" in proxy_url:
        return proxy_url.split("://", 1)[0].lower()
    return "unspecified"


def _region_env(base_env: dict, proxy_url: str | None, tmp_root: Path) -> dict:
    env = dict(base_env)
    for key in ("TRIWEB_PROXY", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                "http_proxy", "https_proxy", "all_proxy"):
        env.pop(key, None)
    env.setdefault("TRIWEB_CACHE_DIR", str(tmp_root / "cache"))
    env["TRIWEB_CACHE_TTL"] = "0"
    if proxy_url:
        env["TRIWEB_PROXY"] = proxy_url
    return env


def _geo_bucket(rows: list[dict]) -> dict:
    n = len(rows)
    ok = sum(1 for r in rows if lb._is_ok(r))
    error_codes: dict[str, int] = {}
    backends_used: dict[str, int] = {}
    backends_failed: dict[str, int] = {}
    proxy_modes = {"direct": 0, "proxy": 0}
    failed_hops = 0
    retry_hops = 0
    for r in rows:
        if not lb._is_ok(r):
            code = str(r.get("error") or "UNKNOWN")
            error_codes[code] = error_codes.get(code, 0) + 1
        for b in r.get("backends_used") or []:
            backends_used[b] = backends_used.get(b, 0) + 1
        for b in r.get("backends_failed") or []:
            backends_failed[b] = backends_failed.get(b, 0) + 1
        if r.get("proxy_configured"):
            proxy_modes["proxy"] += 1
        else:
            proxy_modes["direct"] += 1
        failed_hops += int(r.get("failed_hops") or 0)
        retry_hops += int(r.get("retry_hops") or 0)
    return {
        "rows": n,
        "ok": ok,
        "errors": n - ok,
        "success_rate_pct": round(ok / n * 100.0, 1) if n else 0.0,
        "error_rate_pct": round((n - ok) / n * 100.0, 1) if n else 0.0,
        "error_codes": dict(sorted(error_codes.items())),
        "wall_ms": lb.latency_stats([r.get("wall_ms") for r in rows]),
        "triweb_elapsed_ms": lb.latency_stats([r.get("elapsed_ms") for r in rows]),
        "backends_used_counts": dict(sorted(backends_used.items())),
        "backends_failed_counts": dict(sorted(backends_failed.items())),
        "proxy_mode_counts": proxy_modes,
        "failed_hops": failed_hops,
        "retry_hops": retry_hops,
    }


def summarize_geo(rows: list[dict], malformed_lines: int = 0, self_test: bool = False,
                  extra: dict | None = None) -> dict:
    grouped: dict[str, list[dict]] = {}
    for r in rows:
        grouped.setdefault(str(r.get("region") or "unknown"), []).append(r)
    regions = {label: _geo_bucket(grouped[label]) for label in sorted(grouped)}
    summary = {
        "schema": "triweb.geo.summary.v1",
        "total_rows": len(rows),
        "malformed_lines": malformed_lines,
        "regions_measured": sorted(regions.keys()),
        "measurement_scope": "Only regions listed in regions_measured were executed in this run; no claims are made about unmeasured regions.",
        "self_test": bool(self_test),
        "latency_method": "linear-interpolation percentile; wall_ms includes subprocess spawn",
        "regions": regions,
    }
    if self_test:
        summary["self_test_note"] = ("Loopback self-test only: local_direct uses no proxy and local_proxy uses a "
                                     "local forwarding proxy. These labels are infrastructure tests, not geographic locations.")
    if extra:
        summary.update(extra)
    return summary


def execute_geo(cfg: dict) -> dict:
    queries = lb.load_queries(cfg["queries"])
    limit = int(cfg.get("limit") or 0)
    selected = queries[:limit] if limit > 0 else queries
    output = Path(cfg["output"])
    output.parent.mkdir(parents=True, exist_ok=True)
    binary = lb.resolve_binary(cfg.get("triweb"))
    run_id = cfg.get("run_id") or datetime.now(timezone.utc).strftime("geo-%Y%m%dT%H%M%SZ")

    srv = None
    proxy_srv = None
    tmp_root = Path(tempfile.mkdtemp(prefix="triweb-geo-"))
    try:
        if cfg.get("mock_self_test"):
            import bench_mock  # noqa: E402
            srv = bench_mock.start_mock_server(0)
            proxy_srv = bench_mock.start_forward_proxy(0)
            mock_port = srv.server_address[1]
            proxy_port = proxy_srv.server_address[1]
            base_env = lb._mock_env(tmp_root, mock_port)
            searxng_url = f"http://127.0.0.1:{mock_port}"
            regions = [
                {"label": "local_direct", "proxy_url": None},
                {"label": "local_proxy", "proxy_url": f"http://127.0.0.1:{proxy_port}"},
            ]
        else:
            base_env = dict(os.environ)
            base_env.setdefault("PATH", "/usr/bin:/bin")
            base_env.setdefault("HOME", str(Path.home()))
            base_env.setdefault("LANG", "C.UTF-8")
            base_env.setdefault("LC_ALL", "C.UTF-8")
            searxng_url = cfg.get("searxng_url")
            regions = cfg["regions"]

        rows: list[dict] = []
        existing: list[dict] = []
        append_mode = bool(cfg.get("append")) and output.exists()
        if append_mode:
            existing, _ = lb.read_jsonl(output)
        mode = "a" if append_mode else "w"
        with output.open(mode, encoding="utf-8") as fh:
            for region in regions:
                label = region["label"]
                proxy_url = region.get("proxy_url")
                env = _region_env(base_env, proxy_url, tmp_root)
                for item in selected:
                    qcfg = {
                        "run_id": run_id,
                        "batch_index": 0,
                        "backends": cfg["backends"],
                        "top": cfg["top"],
                        "max_time": cfg["max_time"],
                        "retries": cfg["retries"],
                        "mode": cfg.get("mode"),
                        "freshness": cfg.get("freshness"),
                    }
                    row = lb.run_triweb_query(binary, item, qcfg, env, searxng_url, cfg["per_query_timeout"])
                    row["schema"] = "triweb.geo.row.v1"
                    row["region"] = label
                    row["proxy_configured"] = proxy_url is not None
                    row["proxy_scheme"] = _proxy_scheme(proxy_url)
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                    rows.append(row)
        all_rows = existing + rows
        extra = None
        if cfg.get("mock_self_test"):
            extra = {
                "self_test_infrastructure": {
                    "local_proxy_forwarded_requests": int(getattr(proxy_srv.state, "forwarded", 0)),
                    "local_proxy_errors": int(getattr(proxy_srv.state, "errors", 0)),
                }
            }
        summary = summarize_geo(all_rows, 0, self_test=bool(cfg.get("mock_self_test")), extra=extra)
    finally:
        if srv is not None:
            srv.shutdown()
            srv.server_close()
        if proxy_srv is not None:
            proxy_srv.shutdown()
            proxy_srv.server_close()
        shutil.rmtree(tmp_root, ignore_errors=True)

    return {
        "mode": "offline-self-test" if cfg.get("mock_self_test") else "live",
        "run_id": run_id,
        "output": str(output.relative_to(ROOT)) if output.is_relative_to(ROOT) else str(output),
        "regions_configured": [r["label"] for r in regions],
        "queries_selected": len(selected),
        "rows_written_this_run": len(rows),
        "rows": rows,
        "summary": summary,
    }


def run_mock_selftest(queries_path: str | Path, output_path: str | Path,
                      limit: int = 4, **overrides) -> dict:
    cfg = {
        "queries": str(queries_path),
        "output": str(output_path),
        "limit": int(limit),
        "backends": str(overrides.get("backends", "auto")),
        "top": int(overrides.get("top", 5)),
        "max_time": int(overrides.get("max_time", 3000)),
        "retries": int(overrides.get("retries", 1)),
        "mode": overrides.get("mode"),
        "freshness": overrides.get("freshness"),
        "per_query_timeout": float(overrides.get("per_query_timeout", 10.0)),
        "searxng_url": None,
        "mock_self_test": True,
        "append": False,
        "triweb": overrides.get("triweb"),
    }
    return execute_geo(cfg)


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Per-region reliability benchmark for triweb")
    p.add_argument("--regions", default=None,
                   help="label=proxy_url,... ; use =direct or label=direct for no proxy")
    p.add_argument("--regions-file", default=None, help="JSON region config template/file")
    p.add_argument("--mock-self-test", action="store_true",
                   help="offline loopback test: local_direct and local_proxy regions")
    p.add_argument("--queries", default=str(DEFAULT_QUERIES), help="JSON or text query list")
    p.add_argument("--limit", type=int, default=0, help="first N queries (0 = all)")
    p.add_argument("--output", default=None, help="JSONL rows path")
    p.add_argument("--append", action="store_true", help="append to existing output instead of replacing")
    p.add_argument("--summary-json", default=None, help="write summary JSON to this path")
    p.add_argument("--top", type=int, default=8)
    p.add_argument("--backends", default="auto")
    p.add_argument("--retries", type=int, default=1)
    p.add_argument("--max-time", type=int, default=5000)
    p.add_argument("--mode", choices=["balanced", "primary", "recent"], default=None)
    p.add_argument("--freshness", choices=["any", "day", "week", "month", "year"], default=None)
    p.add_argument("--per-query-timeout", type=float, default=12.0)
    p.add_argument("--searxng-url", default=None)
    p.add_argument("--triweb", default=None)
    p.add_argument("--summarize-only", metavar="JSONL", default=None)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.summarize_only:
        rows, malformed = lb.read_jsonl(args.summarize_only)
        summary = summarize_geo(rows, malformed)
        text = json.dumps(summary, indent=2, ensure_ascii=False)
        if args.summary_json:
            Path(args.summary_json).parent.mkdir(parents=True, exist_ok=True)
            Path(args.summary_json).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0
    if not args.mock_self_test:
        if args.regions:
            regions = parse_regions_arg(args.regions)
        elif args.regions_file:
            regions = load_regions_file(args.regions_file)
        else:
            raise SystemExit("provide --regions label=proxy_url,... or --regions-file PATH (or --mock-self-test)")
    else:
        regions = []
    output = args.output
    if output is None:
        output = str(DEFAULT_MOCK_OUTPUT if args.mock_self_test else DEFAULT_OUTPUT)
    cfg = {
        "queries": args.queries,
        "output": output,
        "limit": args.limit,
        "backends": args.backends,
        "top": args.top,
        "max_time": args.max_time,
        "retries": args.retries,
        "mode": args.mode,
        "freshness": args.freshness,
        "per_query_timeout": args.per_query_timeout,
        "searxng_url": args.searxng_url,
        "mock_self_test": args.mock_self_test,
        "regions": regions,
        "append": args.append,
        "triweb": args.triweb,
    }
    result = execute_geo(cfg)
    if args.summary_json:
        Path(args.summary_json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.summary_json).write_text(
            json.dumps(result["summary"], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    printable = {k: v for k, v in result.items() if k != "rows"}
    print(json.dumps(printable, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
