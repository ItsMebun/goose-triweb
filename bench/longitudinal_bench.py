#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Resumable longitudinal query benchmark for triweb.

Live mode appends one timestamped JSON object per query to a JSONL file, so a
scheduled batch can be started once per day (or hour) for days or weeks without
losing earlier observations.  Existing rows determine which queries run next
(least-run queries first), making runs resumable even after crashes.

Offline self-test mode (--mock) uses bench/bench_mock.py on loopback with
isolated temporary HOME/cache and optional deterministic fault injection.  It
is a functional self-test, not a multi-day live measurement.

Examples:
  python3 bench/longitudinal_bench.py --dry-run --batch-size 10
  python3 bench/longitudinal_bench.py --mock --mock-faults --batch-size 12 \\
      --output bench/results/longitudinal_selftest.jsonl
  python3 bench/longitudinal_bench.py --summarize-only bench/results/longitudinal.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

DEFAULT_QUERIES = HERE / "queries_120.json"
DEFAULT_LIVE_OUTPUT = HERE / "results" / "longitudinal.jsonl"
DEFAULT_MOCK_OUTPUT = HERE / "results" / "longitudinal_selftest.jsonl"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def resolve_binary(value: str | None = None) -> str:
    return value or os.environ.get("TRIWEB") or str(ROOT / "triweb")


def load_queries(path: str | Path) -> list[dict]:
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    items: list[dict] = []
    if p.suffix.lower() == ".json":
        doc = json.loads(text)
        raw = doc.get("queries", doc) if isinstance(doc, dict) else doc
        if not isinstance(raw, list):
            raise SystemExit(f"{path}: expected a list of queries or object with 'queries'")
        for i, item in enumerate(raw, 1):
            if isinstance(item, str):
                items.append({"id": f"q{i:03d}", "category": "uncategorized", "query": item})
            elif isinstance(item, dict) and item.get("query"):
                items.append({
                    "id": str(item.get("id") or f"q{i:03d}"),
                    "category": str(item.get("category") or "uncategorized"),
                    "query": str(item["query"]),
                    "freshness": item.get("freshness"),
                    "mode": item.get("mode"),
                })
            else:
                raise SystemExit(f"{path}: invalid query entry at index {i - 1}")
    else:
        for line in text.splitlines():
            q = line.strip()
            if q and not q.startswith("#"):
                items.append({"id": f"q{len(items) + 1:03d}", "category": "uncategorized", "query": q})
    if not items:
        raise SystemExit(f"{path}: no queries found")
    return items


def read_jsonl(path: str | Path) -> tuple[list[dict], int]:
    rows: list[dict] = []
    malformed = 0
    p = Path(path)
    if not p.exists():
        return rows, malformed
    with p.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    rows.append(obj)
                else:
                    malformed += 1
            except json.JSONDecodeError:
                malformed += 1
    return rows, malformed


def counts_for(queries: list[dict], rows: list[dict], resume: bool = True) -> dict[str, int]:
    counts = {q["id"]: 0 for q in queries}
    if not resume:
        return counts
    for row in rows:
        qid = row.get("query_id")
        if qid in counts:
            counts[qid] += 1
    return counts


def select_batch(queries: list[dict], counts: dict[str, int], size: int) -> list[dict]:
    order = sorted(range(len(queries)), key=lambda i: (counts.get(queries[i]["id"], 0), i))
    return [queries[i] for i in order[:max(0, size)]]


def percentile(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    if len(s) == 1:
        return float(s[0])
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(len(s) - 1, lo + 1)
    if lo == hi:
        return float(s[lo])
    frac = pos - lo
    return float(s[lo] + (s[hi] - s[lo]) * frac)


def latency_stats(values: list[float]) -> dict:
    vals = [float(v) for v in values if isinstance(v, (int, float))]
    if not vals:
        return {"count": 0, "min_ms": None, "p50_ms": None, "p95_ms": None,
                "p99_ms": None, "max_ms": None, "mean_ms": None}
    return {
        "count": len(vals),
        "min_ms": round(min(vals), 2),
        "p50_ms": round(percentile(vals, 0.50), 2),  # type: ignore[arg-type]
        "p95_ms": round(percentile(vals, 0.95), 2),  # type: ignore[arg-type]
        "p99_ms": round(percentile(vals, 0.99), 2),  # type: ignore[arg-type]
        "max_ms": round(max(vals), 2),
        "mean_ms": round(sum(vals) / len(vals), 2),
    }


def _row_hops(row: dict) -> list[dict]:
    hops = row.get("hops")
    return [h for h in hops if isinstance(h, dict)] if isinstance(hops, list) else []


def _is_ok(row: dict) -> bool:
    return bool(row.get("ok")) and row.get("status") == "ok"


def _bucket(rows: list[dict]) -> dict:
    n = len(rows)
    ok = sum(1 for r in rows if _is_ok(r))
    error_codes: dict[str, int] = {}
    backends_used: dict[str, int] = {}
    backends_failed: dict[str, int] = {}
    failed_hops = 0
    retry_hops = 0
    for r in rows:
        if not _is_ok(r):
            code = str(r.get("error") or "UNKNOWN")
            error_codes[code] = error_codes.get(code, 0) + 1
        for b in r.get("backends_used") or []:
            backends_used[b] = backends_used.get(b, 0) + 1
        for b in r.get("backends_failed") or []:
            backends_failed[b] = backends_failed.get(b, 0) + 1
        for h in _row_hops(r):
            if h.get("outcome") == "error" and h.get("error"):
                failed_hops += 1
            if isinstance(h.get("attempt"), int) and h["attempt"] > 1:
                retry_hops += 1
    return {
        "rows": n,
        "ok": ok,
        "errors": n - ok,
        "success_rate_pct": round(ok / n * 100.0, 1) if n else 0.0,
        "error_rate_pct": round((n - ok) / n * 100.0, 1) if n else 0.0,
        "error_codes": dict(sorted(error_codes.items())),
        "wall_ms": latency_stats([r.get("wall_ms") for r in rows]),
        "triweb_elapsed_ms": latency_stats([r.get("elapsed_ms") for r in rows]),
        "backends_used_counts": dict(sorted(backends_used.items())),
        "backends_failed_counts": dict(sorted(backends_failed.items())),
        "failed_hops": failed_hops,
        "retry_hops": retry_hops,
        "recovered_rows": sum(1 for r in rows if _is_ok(r) and (r.get("failed_hops") or 0) > 0),
    }


def summarize_rows(rows: list[dict], malformed_lines: int = 0) -> dict:
    """Summarize longitudinal JSONL rows without claiming unobserved days."""
    rows = sorted(rows, key=lambda r: (r.get("ts_unix", 0) or 0))
    overall = _bucket(rows)

    by_day: dict[str, dict] = {}
    day_rows: dict[str, list[dict]] = {}
    for r in rows:
        day = str(r.get("day") or (str(r.get("timestamp", ""))[:10]) or "unknown")
        day_rows.setdefault(day, []).append(r)
    for day in sorted(day_rows):
        by_day[day] = _bucket(day_rows[day])

    query_rows: dict[str, list[dict]] = {}
    query_meta: dict[str, dict] = {}
    for r in rows:
        qid = str(r.get("query_id") or r.get("query") or "unknown")
        query_rows.setdefault(qid, []).append(r)
        query_meta.setdefault(qid, {
            "query": r.get("query"),
            "category": r.get("category"),
        })
    by_query: dict[str, dict] = {}
    for qid in sorted(query_rows):
        b = _bucket(query_rows[qid])
        b.update({"query": query_meta[qid]["query"], "category": query_meta[qid]["category"]})
        by_query[qid] = b

    # Provider failures at the hop level and retry counts.
    provider_attempts: dict[str, int] = {}
    provider_failures: dict[str, dict[str, int]] = {}
    provider_failure_totals: dict[str, int] = {}
    retry_hops_total = 0
    rows_with_failed_hops = 0
    for r in rows:
        row_failed = False
        for h in _row_hops(r):
            backend = str(h.get("backend") or "unknown")
            outcome = h.get("outcome")
            if outcome in ("ok", "error"):
                provider_attempts[backend] = provider_attempts.get(backend, 0) + 1
            if outcome == "error" and h.get("error"):
                row_failed = True
                err = str(h.get("error"))
                provider_failures.setdefault(backend, {})
                provider_failures[backend][err] = provider_failures[backend].get(err, 0) + 1
                provider_failure_totals[backend] = provider_failure_totals.get(backend, 0) + 1
            if isinstance(h.get("attempt"), int) and h["attempt"] > 1:
                retry_hops_total += 1
        if row_failed:
            rows_with_failed_hops += 1

    # Intra-query recovery: a row that saw a failed hop but still returned ok.
    recovered_rows = [r for r in rows if rows_with_failed_hops and _is_ok(r) and (r.get("failed_hops") or 0) > 0]
    recovery_types: dict[str, int] = {}
    for r in recovered_rows:
        kind = str(r.get("recovery_type") or "unknown")
        recovery_types[kind] = recovery_types.get(kind, 0) + 1

    # Cross-query provider failure episodes and time-to-recovery.
    episodes: dict[str, dict[str, list[dict]]] = {}
    active: dict[str, dict] = {}
    for idx, r in enumerate(rows):
        ts = float(r.get("ts_unix") or 0.0)
        wall_s = float(r.get("wall_ms") or 0.0) / 1000.0
        for h in _row_hops(r):
            backend = str(h.get("backend") or "unknown")
            outcome = h.get("outcome")
            if outcome == "error" and h.get("error"):
                if backend not in active:
                    active[backend] = {
                        "start_row": idx,
                        "start_ts": ts,
                        "failed_hops": 0,
                        "first_error": str(h.get("error")),
                    }
                active[backend]["failed_hops"] += 1
                active[backend]["last_error"] = str(h.get("error"))
            elif outcome == "ok" and backend in active:
                ep = active.pop(backend)
                t_ms = max(0.0, (ts + wall_s - ep["start_ts"]) * 1000.0)
                ep.update({
                    "recovered": True,
                    "end_row": idx,
                    "time_to_recovery_ms": round(t_ms, 2),
                })
                episodes.setdefault(backend, {"recovered": [], "unrecovered": []})["recovered"].append(ep)
    for backend, ep in active.items():
        ep.update({"recovered": False, "end_row": None, "time_to_recovery_ms": None})
        episodes.setdefault(backend, {"recovered": [], "unrecovered": []})["unrecovered"].append(ep)

    provider_recovery: dict[str, dict] = {}
    all_episodes: list[dict] = []
    for backend in sorted(episodes):
        rec = episodes[backend]["recovered"]
        unrec = episodes[backend]["unrecovered"]
        times = [e["time_to_recovery_ms"] for e in rec if e.get("time_to_recovery_ms") is not None]
        all_episodes.extend(rec)
        all_episodes.extend(unrec)
        total = len(rec) + len(unrec)
        provider_recovery[backend] = {
            "failure_episodes": total,
            "recovered_episodes": len(rec),
            "unrecovered_episodes": len(unrec),
            "recovery_rate_pct": round(len(rec) / total * 100.0, 1) if total else None,
            "median_time_to_recovery_ms": round(percentile(times, 0.50), 2) if times else None,  # type: ignore[arg-type]
            "max_time_to_recovery_ms": round(max(times), 2) if times else None,
        }

    overall_failed_hops = sum(provider_failure_totals.values())
    overall_attempts = sum(provider_attempts.values())
    return {
        "schema": "triweb.longitudinal.summary.v1",
        "total_rows": len(rows),
        "malformed_lines": malformed_lines,
        "days_observed": sorted(by_day.keys()),
        "days_count": len(by_day),
        "multi_day_observed": len(by_day) > 1,
        "measurement_note": "Summary covers only rows present in the JSONL input; no claim is made about calendar days or regions without rows.",
        "overall": overall,
        "latency_method": "linear-interpolation percentile; wall_ms includes subprocess spawn",
        "by_day": by_day,
        "by_query": by_query,
        "provider_failures": {
            "failed_hops_by_backend_error": {b: dict(sorted(v.items())) for b, v in sorted(provider_failures.items())},
            "failed_hops_by_backend": dict(sorted(provider_failure_totals.items())),
            "attempts_by_backend": dict(sorted(provider_attempts.items())),
            "failure_rate_pct_by_backend": {
                b: round(provider_failure_totals.get(b, 0) / provider_attempts[b] * 100.0, 1)
                for b in sorted(provider_attempts)
            },
            "total_failed_hops": overall_failed_hops,
            "total_attempt_hops": overall_attempts,
            "hop_failure_rate_pct": round(overall_failed_hops / overall_attempts * 100.0, 1) if overall_attempts else 0.0,
            "rows_with_provider_failures": rows_with_failed_hops,
            "retry_hops": retry_hops_total,
        },
        "recovery": {
            "intra_query": {
                "rows_with_failed_hops": rows_with_failed_hops,
                "recovered_rows": len(recovered_rows),
                "unrecovered_rows": rows_with_failed_hops - len(recovered_rows),
                "recovery_success_rate_pct": round(len(recovered_rows) / rows_with_failed_hops * 100.0, 1)
                if rows_with_failed_hops else None,
                "recovery_types": dict(sorted(recovery_types.items())),
            },
            "cross_query_provider": provider_recovery,
            "note": "Cross-query elapsed time is wall-clock from the start of the first failing row to completion of the first later ok hop for that backend.",
        },
    }


def _compact_hop(h: dict) -> dict:
    return {
        "backend": h.get("backend"),
        "attempt": h.get("attempt"),
        "stage": h.get("stage"),
        "status": h.get("status"),
        "outcome": h.get("outcome"),
        "error": h.get("error"),
        "results": h.get("results"),
        "elapsed_ms": h.get("elapsed_ms"),
    }


def run_triweb_query(binary: str, query_item: dict, cfg: dict, env: dict, searxng_url: str | None,
                     timeout_s: float) -> dict:
    args = [
        binary, "query", "--query", query_item["query"],
        "--backends", cfg["backends"],
        "--top", str(cfg["top"]),
        "--max-time", str(cfg["max_time"]),
        "--retries", str(cfg["retries"]),
        "--no-cache",
    ]
    mode = query_item.get("mode") or cfg.get("mode")
    freshness = query_item.get("freshness") or cfg.get("freshness")
    if mode:
        args += ["--mode", str(mode)]
    if freshness:
        args += ["--freshness", str(freshness)]
    if searxng_url:
        args += ["--searxng-url", searxng_url]
    started_unix = time.time()
    started_iso = utc_now_iso()
    t0 = time.perf_counter()
    timed_out = False
    proc = None
    try:
        proc = subprocess.run(args, env=env, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
    wall_ms = (time.perf_counter() - t0) * 1000.0

    doc = None
    if proc is not None and proc.stdout:
        try:
            parsed = json.loads(proc.stdout)
            if isinstance(parsed, dict):
                doc = parsed
        except json.JSONDecodeError:
            doc = None

    row = {
        "schema": "triweb.longitudinal.row.v1",
        "timestamp": started_iso,
        "day": started_iso[:10],
        "ts_unix": round(started_unix, 3),
        "run_id": cfg.get("run_id"),
        "batch_index": cfg.get("batch_index"),
        "query_id": query_item["id"],
        "query": query_item["query"],
        "category": query_item.get("category"),
        "backends_requested": cfg["backends"],
        "exit": None if proc is None else proc.returncode,
        "ok": False,
        "status": "error",
        "error": None,
        "results": 0,
        "wall_ms": round(wall_ms, 2),
        "elapsed_ms": None,
        "backends_used": [],
        "backends_failed": [],
        "hops": [],
        "failed_hops": 0,
        "retry_hops": 0,
        "recovered": False,
        "recovery_type": None,
        "fallback_used": False,
    }

    if timed_out:
        row["error"] = "PROCESS_TIMEOUT"
    elif doc is None:
        row["error"] = "INVALID_OUTPUT"
    else:
        doc_ok = bool(doc.get("ok")) and proc is not None and proc.returncode == 0
        results = doc.get("results") if isinstance(doc.get("results"), list) else []
        tri = doc.get("triangulation") if isinstance(doc.get("triangulation"), dict) else {}
        hops = [_compact_hop(h) for h in (doc.get("hops") or []) if isinstance(h, dict)]
        stats = doc.get("stats") if isinstance(doc.get("stats"), dict) else {}
        failed_hops = sum(1 for h in hops if h.get("outcome") == "error" and h.get("error"))
        retry_hops = sum(1 for h in hops if isinstance(h.get("attempt"), int) and h["attempt"] > 1)
        failed_backends = {h.get("backend") for h in hops if h.get("outcome") == "error" and h.get("backend")}
        ok_backends = {h.get("backend") for h in hops if h.get("outcome") == "ok"
                       and h.get("backend") and (h.get("results") or 0) > 0}
        row.update({
            "ok": doc_ok and len(results) > 0,
            "status": "ok" if doc_ok and len(results) > 0 else ("empty" if doc_ok else "error"),
            "error": None if doc_ok and len(results) > 0 else (((doc.get("error") or {}).get("code")) or ("NO_RESULTS" if doc_ok else "UNKNOWN")),
            "results": len(results),
            "elapsed_ms": stats.get("elapsed_ms"),
            "backends_used": list(tri.get("backends_used") or []),
            "backends_failed": list(tri.get("backends_failed") or []),
            "hops": hops,
            "failed_hops": failed_hops,
            "retry_hops": retry_hops,
        })
        if doc_ok and len(results) > 0 and failed_hops > 0:
            row["recovered"] = True
            if failed_backends & ok_backends:
                row["recovery_type"] = "retry"
            else:
                row["recovery_type"] = "fallback"
                row["fallback_used"] = True
        elif doc_ok and failed_hops > 0 and failed_backends - ok_backends:
            row["fallback_used"] = True
    return row


def _mock_env(tmp_root: Path, port: int) -> dict:
    base = f"http://127.0.0.1:{port}"
    home = tmp_root / "home"
    home.mkdir(parents=True, exist_ok=True)
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TRIWEB_DDG_VQD_URL": f"{base}/vqd",
        "TRIWEB_DDG_HTML_URL": f"{base}/html/",
        "TRIWEB_DDG_LITE_URL": f"{base}/lite/",
        "TRIWEB_CACHE_DIR": str(tmp_root / "cache"),
        "TRIWEB_CACHE_TTL": "0",
    }


def _configure_mock_faults(srv, queries: list[dict]) -> None:
    for idx, item in enumerate(queries):
        q = item["query"]
        if idx % 11 == 5:
            srv.state.set_script(q, "searxng", [{"kind": "captcha"}])
            srv.state.set_script(q, "ddg_html", [{"kind": "captcha"}])
            srv.state.set_script(q, "ddg_lite", [{"kind": "captcha"}])
        elif idx % 7 == 4:
            srv.state.set_script(q, "searxng", [{"kind": "http", "status": 500, "body": "Internal Server Error"}])
        elif idx % 5 == 2:
            srv.state.set_script(q, "searxng", [
                {"kind": "http", "status": 429, "body": "Too Many Requests"},
                {"kind": "ok"},
            ])


def execute_run(cfg: dict) -> dict:
    queries = load_queries(cfg["queries"])
    output = Path(cfg["output"])
    resume = bool(cfg.get("resume", True))
    existing_rows: list[dict] = []
    if output.exists():
        existing_rows, _ = read_jsonl(output)
    counts = counts_for(queries, existing_rows, resume=resume)

    run_id = cfg.get("run_id") or datetime.now(timezone.utc).strftime("run-%Y%m%dT%H%M%SZ")
    cfg["run_id"] = run_id
    binary = resolve_binary(cfg.get("triweb"))

    if cfg.get("dry_run"):
        plan = []
        remaining = cfg["max_queries"] if cfg["max_queries"] > 0 else cfg["batch_size"] * cfg["batches"]
        for batch_index in range(cfg["batches"]):
            if remaining <= 0:
                break
            take = min(cfg["batch_size"], remaining)
            batch = select_batch(queries, counts, take)
            for item in batch:
                plan.append({
                    "batch_index": batch_index,
                    "query_id": item["id"],
                    "query": item["query"],
                    "category": item.get("category"),
                    "next_run_number": counts.get(item["id"], 0) + 1,
                })
                counts[item["id"]] = counts.get(item["id"], 0) + 1
                remaining -= 1
        return {
            "mode": "dry-run",
            "queries_file": str(Path(cfg["queries"]).relative_to(ROOT)) if Path(cfg["queries"]).is_relative_to(ROOT) else str(cfg["queries"]),
            "output": str(output.relative_to(ROOT)) if output.is_relative_to(ROOT) else str(output),
            "existing_rows": len(existing_rows),
            "planned_queries": plan,
            "planned_count": len(plan),
        }

    srv = None
    tmp_root: Path | None = None
    env: dict
    searxng_url: str | None = cfg.get("searxng_url")
    try:
        if cfg.get("mock"):
            import bench_mock  # noqa: E402
            tmp_root = Path(tempfile.mkdtemp(prefix="triweb-longitudinal-"))
            srv = bench_mock.start_mock_server(0)
            if cfg.get("mock_faults"):
                _configure_mock_faults(srv, queries)
            port = srv.server_address[1]
            env = _mock_env(tmp_root, port)
            searxng_url = f"http://127.0.0.1:{port}"
        else:
            env = dict(os.environ)
            env.setdefault("PATH", "/usr/bin:/bin")
            env.setdefault("HOME", str(Path.home()))
            env.setdefault("LANG", "C.UTF-8")
            env.setdefault("LC_ALL", "C.UTF-8")

        output.parent.mkdir(parents=True, exist_ok=True)
        run_rows: list[dict] = []
        remaining = cfg["max_queries"] if cfg["max_queries"] > 0 else cfg["batch_size"] * cfg["batches"]
        ran = 0
        for batch_index in range(cfg["batches"]):
            if remaining <= 0:
                break
            take = min(cfg["batch_size"], remaining)
            batch = select_batch(queries, counts, take)
            if not batch:
                break
            for item in batch:
                if remaining <= 0:
                    break
                qcfg = dict(cfg)
                qcfg["batch_index"] = batch_index
                row = run_triweb_query(binary, item, qcfg, env, searxng_url, cfg["per_query_timeout"])
                with output.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                    fh.flush()
                    os.fsync(fh.fileno())
                run_rows.append(row)
                counts[item["id"]] = counts.get(item["id"], 0) + 1
                remaining -= 1
                ran += 1
                if cfg.get("interval", 0) > 0 and ran < (cfg["max_queries"] if cfg["max_queries"] > 0 else cfg["batch_size"] * cfg["batches"]):
                    time.sleep(float(cfg["interval"]))
            if batch_index + 1 < cfg["batches"] and cfg.get("batch_interval", 0) > 0 and remaining > 0:
                time.sleep(float(cfg["batch_interval"]))
    finally:
        if srv is not None:
            srv.shutdown()
            srv.server_close()
        if tmp_root is not None:
            shutil.rmtree(tmp_root, ignore_errors=True)

    all_rows, malformed = read_jsonl(output)
    summary = summarize_rows(all_rows, malformed)
    return {
        "mode": "offline-mock" if cfg.get("mock") else "live",
        "run_id": run_id,
        "rows_written_this_run": len(run_rows),
        "new_rows": run_rows,
        "summary": summary,
    }


def run_mock_selftest(queries_path: str | Path, output_path: str | Path,
                      queries_to_run: int = 12, mock_faults: bool = True,
                      **overrides) -> dict:
    """Convenience helper for bench/bench_suite.py (writes to output_path)."""
    cfg = {
        "queries": str(queries_path),
        "output": str(output_path),
        "batch_size": int(overrides.get("batch_size", queries_to_run)),
        "batches": int(overrides.get("batches", 1)),
        "max_queries": int(overrides.get("max_queries", queries_to_run)),
        "interval": float(overrides.get("interval", 0.0)),
        "batch_interval": float(overrides.get("batch_interval", 0.0)),
        "per_query_timeout": float(overrides.get("per_query_timeout", 10.0)),
        "top": int(overrides.get("top", 5)),
        "backends": str(overrides.get("backends", "auto")),
        "retries": int(overrides.get("retries", 1)),
        "max_time": int(overrides.get("max_time", 3000)),
        "mode": overrides.get("mode"),
        "freshness": overrides.get("freshness"),
        "searxng_url": None,
        "resume": bool(overrides.get("resume", True)),
        "dry_run": False,
        "mock": True,
        "mock_faults": bool(mock_faults),
        "triweb": overrides.get("triweb"),
    }
    return execute_run(cfg)


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Resumable longitudinal benchmark for triweb")
    p.add_argument("--queries", default=str(DEFAULT_QUERIES), help="JSON or text query list")
    p.add_argument("--output", default=None,
                   help="JSONL rows path (default bench/results/longitudinal.jsonl, or *_selftest.jsonl with --mock)")
    p.add_argument("--batch-size", type=int, default=20, help="queries per batch (default 20)")
    p.add_argument("--batches", type=int, default=1, help="batches to run in this invocation (default 1)")
    p.add_argument("--interval", type=float, default=0.0, help="seconds to wait between queries (default 0)")
    p.add_argument("--batch-interval", type=float, default=0.0,
                   help="seconds to wait between batches in one invocation (default 0)")
    p.add_argument("--max-queries", type=int, default=0,
                   help="max queries this invocation (0 => batch_size * batches)")
    p.add_argument("--per-query-timeout", type=float, default=12.0,
                   help="subprocess timeout per query in seconds (default 12)")
    p.add_argument("--top", type=int, default=8, help="triweb --top value (default 8)")
    p.add_argument("--backends", default="auto", help="triweb --backends value (default auto)")
    p.add_argument("--retries", type=int, default=1, help="triweb --retries value (default 1)")
    p.add_argument("--max-time", type=int, default=5000, help="triweb --max-time ms (default 5000)")
    p.add_argument("--mode", choices=["balanced", "primary", "recent"], default=None)
    p.add_argument("--freshness", choices=["any", "day", "week", "month", "year"], default=None)
    p.add_argument("--searxng-url", default=None, help="forwarded to triweb for live runs")
    p.add_argument("--triweb", default=None, help="binary path (default env TRIWEB or repo triweb)")
    p.add_argument("--resume", dest="resume", action="store_true", default=True,
                   help="select least-run queries using existing JSONL rows (default)")
    p.add_argument("--no-resume", dest="resume", action="store_false",
                   help="ignore existing rows for selection (still appends)")
    p.add_argument("--dry-run", action="store_true", help="show the planned batch without network or writes")
    p.add_argument("--mock", "--offline-mock", dest="mock", action="store_true",
                   help="run against local loopback mock server (offline self-test)")
    p.add_argument("--mock-faults", action="store_true",
                   help="with --mock, inject deterministic retry/fallback/permanent failures")
    p.add_argument("--summarize-only", metavar="JSONL", default=None,
                   help="summarize an existing JSONL file and exit")
    p.add_argument("--summary-json", default=None, help="write summary JSON to this path")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.mock_faults and not args.mock:
        args.mock = True
    if args.summarize_only:
        rows, malformed = read_jsonl(args.summarize_only)
        summary = summarize_rows(rows, malformed)
        text = json.dumps(summary, indent=2, ensure_ascii=False)
        if args.summary_json:
            Path(args.summary_json).parent.mkdir(parents=True, exist_ok=True)
            Path(args.summary_json).write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(text)
        return 0
    output = args.output
    if output is None:
        output = str(DEFAULT_MOCK_OUTPUT if args.mock else DEFAULT_LIVE_OUTPUT)
    cfg = {
        "queries": args.queries,
        "output": output,
        "batch_size": args.batch_size,
        "batches": args.batches,
        "max_queries": args.max_queries,
        "interval": args.interval,
        "batch_interval": args.batch_interval,
        "per_query_timeout": args.per_query_timeout,
        "top": args.top,
        "backends": args.backends,
        "retries": args.retries,
        "max_time": args.max_time,
        "mode": args.mode,
        "freshness": args.freshness,
        "searxng_url": args.searxng_url,
        "resume": args.resume,
        "dry_run": args.dry_run,
        "mock": args.mock,
        "mock_faults": args.mock_faults,
        "triweb": args.triweb,
    }
    result = execute_run(cfg)
    summary = result.get("summary")
    if args.summary_json and summary is not None:
        Path(args.summary_json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.summary_json).write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
