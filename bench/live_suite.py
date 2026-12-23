#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in live benchmark suite for triweb.

Unlike bench_suite.py (offline loopback mocks only), this script makes real
network requests through a running SearXNG companion (and, for the live
fallback section, live DuckDuckGo endpoints when SearXNG is deliberately
pointed at an unavailable URL).

Sections:
  concurrency - fresh triweb subprocesses against live SearXNG at concurrency
                1,2,4,8 (16 requests/level quick; 24 full), reporting
                p50/p95/p99 wall latency, throughput and error codes.
  memory      - fresh process ru_maxrss for --top 1,5,10,25 via the minimal
                python3 -S launcher used by bench_suite.py.
  faults      - deliberately unavailable SearXNG URL so auto cascade must fall
                back to live DDG HTML/Lite; reports failed hops and recovery.
  extract     - live --extract 2 page retrieval over real result URLs plus a
                persistent-cache replay check (stats.cached vs page.cached).

No cache hits are possible: every request passes --no-cache and
TRIWEB_CACHE_TTL=0 with an isolated temporary HOME.  Results are written to
bench/results/live_suite.json by default.  This is a single-host live capture
unless run repeatedly across days; it is not a geographic measurement.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import bench_suite as bs  # noqa: E402
import longitudinal_bench as lb  # noqa: E402

DEFAULT_QUERIES = HERE / "queries_120.json"
DEFAULT_OUTPUT = HERE / "results" / "live_suite.json"
ALL_SECTIONS = ["concurrency", "memory", "faults", "extract"]


def searx_url(cli_value: str | None) -> str:
    if cli_value:
        return cli_value.rstrip("/")
    for var in ("SEARXNG_URL", "TRIWEB_SEARXNG_URL"):
        v = os.environ.get(var, "").strip()
        if v:
            return v.rstrip("/")
    for base in (Path.home() / ".local/share/triweb/searxng.url",
                 Path(os.environ.get("TRIWEB_DATA_DIR", "")) / "searxng.url" if os.environ.get("TRIWEB_DATA_DIR") else None):
        if base and base.exists():
            return base.read_text(encoding="utf-8").strip().rstrip("/")
    raise SystemExit("no SearXNG URL found; pass --searxng-url or set SEARXNG_URL")


def _base_env(tmp_root: Path) -> dict:
    env = dict(os.environ)
    env["HOME"] = str(tmp_root / "home")
    Path(env["HOME"]).mkdir(parents=True, exist_ok=True)
    env["TRIWEB_CACHE_DIR"] = str(tmp_root / "cache")
    env["TRIWEB_CACHE_TTL"] = "0"
    env.setdefault("PATH", "/usr/bin:/bin")
    env.setdefault("LANG", "C.UTF-8")
    env.setdefault("LC_ALL", "C.UTF-8")
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy", "TRIWEB_PROXY"):
        env.pop(key, None)
    return env


def _batch_rows(rows: list[dict]) -> dict:
    error_codes: dict[str, int] = {}
    backends_used: dict[str, int] = {}
    backends_failed: dict[str, int] = {}
    for r in rows:
        if not r.get("ok"):
            code = str(r.get("error") or "UNKNOWN")
            error_codes[code] = error_codes.get(code, 0) + 1
        for b in r.get("backends_used") or []:
            backends_used[b] = backends_used.get(b, 0) + 1
        for b in r.get("backends_failed") or []:
            backends_failed[b] = backends_failed.get(b, 0) + 1
    return {
        "ok": sum(1 for r in rows if r.get("ok")),
        "errors": sum(1 for r in rows if not r.get("ok")),
        "error_codes": dict(sorted(error_codes.items())),
        "backends_used_counts": dict(sorted(backends_used.items())),
        "backends_failed_counts": dict(sorted(backends_failed.items())),
    }


def run_live_concurrency(binary: str, sx: str, queries: list[dict], quick: bool, backends: str = "searxng") -> dict:
    levels = [1, 2, 4, 8] if quick else [1, 2, 4, 8, 16]
    requests_per_level = 16 if quick else 24
    top = 5
    level_results = []
    for level in levels:
        tmp_root = Path(tempfile.mkdtemp(prefix="triweb-live-concurrency-"))
        base_env = _base_env(tmp_root)
        try:
            def worker(slot: int) -> dict:
                item = queries[(level * 7 + slot) % len(queries)]
                env = dict(base_env)
                env["TRIWEB_CACHE_DIR"] = str(tmp_root / "cache" / f"l{level}-slot-{slot}")
                args = [binary, "query", "--query", item["query"], "--backends", backends,
                        "--searxng-url", sx, "--top", str(top), "--retries", "0",
                        "--max-time", "5000", "--no-cache"]
                t0 = time.perf_counter()
                timed_out = False
                proc = None
                try:
                    proc = subprocess.run(args, env=env, capture_output=True, text=True, timeout=10)
                except subprocess.TimeoutExpired:
                    timed_out = True
                wall_ms = (time.perf_counter() - t0) * 1000.0
                rec = {
                    "slot": slot,
                    "query_id": item.get("id"),
                    "wall_ms": round(wall_ms, 2),
                    "ok": False,
                    "error": None,
                    "results": 0,
                    "triweb_elapsed_ms": None,
                    "backends_used": [],
                    "backends_failed": [],
                }
                if timed_out:
                    rec["error"] = "PROCESS_TIMEOUT"
                    return rec
                doc = None
                if proc is not None and proc.stdout:
                    try:
                        parsed = json.loads(proc.stdout)
                        if isinstance(parsed, dict):
                            doc = parsed
                    except json.JSONDecodeError:
                        doc = None
                if proc is None or doc is None:
                    rec["error"] = "INVALID_OUTPUT"
                    return rec
                rs = doc.get("results") if isinstance(doc.get("results"), list) else []
                tri = doc.get("triangulation") if isinstance(doc.get("triangulation"), dict) else {}
                rec["results"] = len(rs)
                rec["backends_used"] = list(tri.get("backends_used") or [])
                rec["backends_failed"] = list(tri.get("backends_failed") or [])
                if isinstance(doc.get("stats"), dict):
                    rec["triweb_elapsed_ms"] = doc["stats"].get("elapsed_ms")
                if proc.returncode == 0 and bool(doc.get("ok")) and len(rs) > 0:
                    rec["ok"] = True
                else:
                    rec["error"] = ((doc.get("error") or {}).get("code")) or "UNKNOWN"
                return rec

            t_batch = time.perf_counter()
            with ThreadPoolExecutor(max_workers=level) as ex:
                futures = [ex.submit(worker, i) for i in range(requests_per_level)]
                rows = [f.result() for f in futures]
            batch_wall_s = time.perf_counter() - t_batch
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)

        walls = [r["wall_ms"] for r in rows]
        ok_walls = [r["wall_ms"] for r in rows if r["ok"]]
        tri_elapsed = [r["triweb_elapsed_ms"] for r in rows if isinstance(r["triweb_elapsed_ms"], (int, float))]
        summary = _batch_rows(rows)
        level_results.append({
            "concurrency": level,
            "requests": requests_per_level,
            "errors": summary["errors"],
            "error_codes": summary["error_codes"],
            "batch_wall_ms": round(batch_wall_s * 1000.0, 2),
            "throughput_requests_per_s": round(requests_per_level / batch_wall_s, 2) if batch_wall_s else None,
            "latency_wall_ms": lb.latency_stats(walls),
            "latency_success_wall_ms": lb.latency_stats(ok_walls),
            "triweb_elapsed_ms": lb.latency_stats(tri_elapsed),
            "backends_used_counts": summary["backends_used_counts"],
            "backends_failed_counts": summary["backends_failed_counts"],
            "requests_raw": rows,
        })
    return {
        "mode": "live",
        "measurement_note": "Concurrent independent triweb subprocess invocations against live backends; no mock server.",
        "backends_requested": backends,
        "latency_method": "linear-interpolation percentile; wall_ms includes subprocess spawn and live SearXNG round-trip",
        "cache_isolation": "Each request gets --no-cache, TRIWEB_CACHE_TTL=0 and a unique TRIWEB_CACHE_DIR; HOME is temporary.",
        "top": top,
        "levels": level_results,
    }


def run_live_memory(binary: str, sx: str, quick: bool, backends: str = "searxng") -> dict:
    tops = [1, 5, 10, 25]
    repeats = 1 if quick else 2
    tmp_root = Path(tempfile.mkdtemp(prefix="triweb-live-memory-"))
    base_env = _base_env(tmp_root)
    try:
        rows = []
        for top in tops:
            runs = []
            for rep in range(repeats):
                env = dict(base_env)
                env["TRIWEB_CACHE_DIR"] = str(tmp_root / "cache" / f"top{top}-run{rep}")
                out_path = tmp_root / f"out-{top}-{rep}.json"
                err_path = tmp_root / f"err-{top}-{rep}.txt"
                cmd = [binary, "query", "--query", "python official documentation", "--searxng-url", sx,
                       "--backends", backends, "--retries", "0", "--top", str(top),
                       "--max-time", "5000", "--no-cache"]
                measured = bs._measure_via_minimal_launcher(binary, cmd, env, out_path, err_path)
                ru_maxrss_kb = int(measured["ru_maxrss_kb"])
                text = out_path.read_text(encoding="utf-8", errors="replace")
                doc = None
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, dict):
                        doc = parsed
                except json.JSONDecodeError:
                    doc = None
                results_count = len((doc or {}).get("results") or [])
                runs.append({
                    "run": rep + 1,
                    "exit": int(measured["exit"]),
                    "ok": bool((doc or {}).get("ok")) and results_count > 0,
                    "results_returned": results_count,
                    "ru_maxrss_kb": ru_maxrss_kb,
                    "rss_mb": round(ru_maxrss_kb / 1024.0, 3),
                    "wall_ms": round(float(measured["wall_ms"]), 2),
                    "triweb_elapsed_ms": ((doc or {}).get("stats") or {}).get("elapsed_ms"),
                })
            rss_vals = [r["rss_mb"] for r in runs]
            counts = [r["results_returned"] for r in runs]
            rows.append({
                "top": top,
                "repeats": repeats,
                "results_returned": counts[0] if len(set(counts)) == 1 else counts,
                "all_ok": all(r["ok"] for r in runs),
                "rss_mb_median": round(statistics.median(rss_vals), 3),
                "rss_mb_min": round(min(rss_vals), 3),
                "rss_mb_max": round(max(rss_vals), 3),
                "runs": runs,
            })
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    return {
        "mode": "live",
        "measurement_note": "Live query for a fixed public query at --top values 1,5,10,25; fresh process per run; results_returned reflects the live provider count (may be less than --top).",
        "backends_requested": backends,
        "rss_method": "minimal python3 -S launcher -> os.posix_spawn + os.wait4 ru_maxrss (Linux KiB converted to MiB); launcher baseline ~7 MiB.",
        "limits": tops,
        "by_top": rows,
    }


def run_live_faults(binary: str, queries: list[dict], quick: bool) -> dict:
    count = 5 if quick else 10
    selected = queries[:count]
    dead_sx = "http://127.0.0.1:9"
    tmp_root = Path(tempfile.mkdtemp(prefix="triweb-live-faults-"))
    base_env = _base_env(tmp_root)
    rows = []
    try:
        for idx, item in enumerate(selected):
            env = dict(base_env)
            env["TRIWEB_CACHE_DIR"] = str(tmp_root / "cache" / f"q{idx}")
            args = [binary, "query", "--query", item["query"], "--backends", "auto",
                    "--searxng-url", dead_sx, "--top", "5", "--retries", "0",
                    "--max-time", "5000", "--no-cache"]
            t0 = time.perf_counter()
            timed_out = False
            proc = None
            try:
                proc = subprocess.run(args, env=env, capture_output=True, text=True, timeout=10)
            except subprocess.TimeoutExpired:
                timed_out = True
            wall_ms = (time.perf_counter() - t0) * 1000.0
            rec = {
                "query_id": item.get("id"),
                "query": item.get("query"),
                "wall_ms": round(wall_ms, 2),
                "ok": False,
                "error": None,
                "results": 0,
                "failed_hops": 0,
                "recovery_type": None,
                "backends_used": [],
                "backends_failed": [],
                "hops": [],
            }
            if timed_out:
                rec["error"] = "PROCESS_TIMEOUT"
                rows.append(rec)
                continue
            doc = None
            if proc is not None and proc.stdout:
                try:
                    parsed = json.loads(proc.stdout)
                    if isinstance(parsed, dict):
                        doc = parsed
                except json.JSONDecodeError:
                    doc = None
            if proc is None or doc is None:
                rec["error"] = "INVALID_OUTPUT"
                rows.append(rec)
                continue
            rs = doc.get("results") if isinstance(doc.get("results"), list) else []
            tri = doc.get("triangulation") if isinstance(doc.get("triangulation"), dict) else {}
            hops = [lb._compact_hop(h) for h in (doc.get("hops") or []) if isinstance(h, dict)]
            failed = [h for h in hops if h.get("outcome") == "error" and h.get("error")]
            ok_backends = {h.get("backend") for h in hops if h.get("outcome") == "ok" and (h.get("results") or 0) > 0}
            failed_backends = {h.get("backend") for h in failed}
            rec.update({
                "ok": bool(doc.get("ok")) and proc.returncode == 0 and len(rs) > 0,
                "error": None if (doc.get("ok") and len(rs) > 0) else (((doc.get("error") or {}).get("code")) or "NO_RESULTS"),
                "results": len(rs),
                "failed_hops": len(failed),
                "backends_used": list(tri.get("backends_used") or []),
                "backends_failed": list(tri.get("backends_failed") or []),
                "hops": hops,
            })
            if rec["ok"] and failed:
                rec["recovery_type"] = "retry" if (failed_backends & ok_backends) else "fallback"
            rows.append(rec)
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    ok = sum(1 for r in rows if r["ok"])
    failed_rows = [r for r in rows if r["failed_hops"] > 0]
    recovered = [r for r in rows if r["ok"] and r["failed_hops"] > 0]
    return {
        "mode": "live-with-injected-provider-failure",
        "measurement_note": "SearXNG URL is deliberately set to an unavailable local port (connection refused) so auto cascade must fall back to live DDG HTML/Lite; actual DDG behavior is observed, not mocked.",
        "injected_failure": "searxng unavailable at http://127.0.0.1:9",
        "queries": count,
        "ok": ok,
        "success_rate_pct": round(ok / len(rows) * 100.0, 1) if rows else 0.0,
        "rows_with_failed_hops": len(failed_rows),
        "recovered_rows": len(recovered),
        "recovery_rate_pct": round(len(recovered) / len(failed_rows) * 100.0, 1) if failed_rows else None,
        "recovery_types": {k: sum(1 for r in recovered if r["recovery_type"] == k) for k in ("fallback", "retry")},
        "rows": rows,
    }


def run_live_extract(binary: str, sx: str, queries: list[dict], quick: bool, backends: str = "searxng") -> dict:
    count = 3 if quick else 5
    selected = queries[:count]
    tmp_root = Path(tempfile.mkdtemp(prefix="triweb-live-extract-"))
    base_env = _base_env(tmp_root)
    rows = []
    cache_check = None
    try:
        for idx, item in enumerate(selected):
            env = dict(base_env)
            cache_dir = tmp_root / "cache" / f"q{idx}"
            env["TRIWEB_CACHE_DIR"] = str(cache_dir)
            env["TRIWEB_CACHE_TTL"] = "0"
            args = [binary, "query", "--query", item["query"], "--backends", backends,
                    "--searxng-url", sx, "--top", "3", "--retries", "0",
                    "--max-time", "5000", "--no-cache", "--extract", "2"]
            t0 = time.perf_counter()
            timed_out = False
            proc = None
            try:
                proc = subprocess.run(args, env=env, capture_output=True, text=True, timeout=12)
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
            rec = {
                "query_id": item.get("id"),
                "query": item.get("query"),
                "wall_ms": round(wall_ms, 2),
                "exit": None if proc is None else proc.returncode,
                "ok": False,
                "error": "PROCESS_TIMEOUT" if timed_out else None,
                "results": 0,
                "pages_ok": 0,
                "pages_failed": 0,
                "pages": [],
            }
            if doc is not None:
                rs = doc.get("results") if isinstance(doc.get("results"), list) else []
                stats = doc.get("stats") if isinstance(doc.get("stats"), dict) else {}
                rec.update({
                    "ok": bool(doc.get("ok")) and proc.returncode == 0 and len(rs) > 0,
                    "error": None if doc.get("ok") else ((doc.get("error") or {}).get("code")),
                    "results": len(rs),
                    "pages_ok": stats.get("pages_ok", 0),
                    "pages_failed": stats.get("pages_failed", 0),
                    "triweb_elapsed_ms": stats.get("elapsed_ms"),
                })
                for r in rs:
                    page = r.get("page") if isinstance(r, dict) else None
                    if isinstance(page, dict):
                        rec["pages"].append({
                            "url": page.get("url"),
                            "ok": page.get("ok"),
                            "status": page.get("status"),
                            "words": page.get("words"),
                            "truncated": page.get("truncated"),
                            "cached": page.get("cached"),
                            "elapsed_ms": page.get("elapsed_ms"),
                            "error": page.get("error"),
                            "text_chars": len(page.get("text") or ""),
                            "text_preview": (page.get("text") or "")[:120],
                        })
            rows.append(rec)
            if idx == 0 and doc is not None and doc.get("ok"):
                # Live extraction + persistent-cache replay check: same query/options, cache enabled.
                cache_dir.mkdir(parents=True, exist_ok=True)
                env2 = dict(base_env)
                env2["TRIWEB_CACHE_DIR"] = str(cache_dir)
                env2["TRIWEB_CACHE_TTL"] = "0"
                args2 = [binary, "query", "--query", item["query"], "--backends", backends,
                         "--searxng-url", sx, "--top", "3", "--retries", "0",
                         "--max-time", "5000", "--extract", "2", "--cache-dir", str(cache_dir),
                         "--cache-ttl", "300"]
                try:
                    p1 = subprocess.run(args2, env=env2, capture_output=True, text=True, timeout=12)
                    p2 = subprocess.run(args2, env=env2, capture_output=True, text=True, timeout=12)
                    d1 = json.loads(p1.stdout) if p1.stdout else {}
                    d2 = json.loads(p2.stdout) if p2.stdout else {}
                    pages1 = [r.get("page") for r in d1.get("results", []) if isinstance(r.get("page"), dict)]
                    pages2 = [r.get("page") for r in d2.get("results", []) if isinstance(r.get("page"), dict)]
                    cache_check = {
                        "query": item.get("query"),
                        "first_cached": (d1.get("stats") or {}).get("cached"),
                        "second_cached": (d2.get("stats") or {}).get("cached"),
                        "second_matches_results": len(d1.get("results", [])) == len(d2.get("results", [])),
                        "pages_first_cached": [p.get("cached") for p in pages1],
                        "pages_second_cached": [p.get("cached") for p in pages2],
                        "page_text_equal": [p.get("text") for p in pages1] == [p.get("text") for p in pages2],
                        "first_results": len(d1.get("results", [])),
                        "second_results": len(d2.get("results", [])),
                        "second_exit": p2.returncode,
                    }
                except (subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
                    cache_check = {"query": item.get("query"), "error": type(exc).__name__}
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
    return {
        "mode": "live",
        "measurement_note": "Live query with --extract 2 and --no-cache; page text is fetched from real result URLs with 512 KiB / 1800 ms limits. The first query is then repeated with persistent cache enabled to check stats.cached vs page.cached.",
        "backends_requested": backends,
        "queries": count,
        "rows": rows,
        "cache_replay_check": cache_check,
    }


def run_suite(sections: list[str], quick: bool, binary: str, sx: str, queries: list[dict], backends: str = "searxng") -> dict:
    results = {
        "schema": "triweb.live_suite.v1",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": "live",
        "binary": Path(binary).name,
        "sections_selected": sections,
        "backends_requested": backends,
        "measurement_scope": "Single-host live capture against the local SearXNG companion (and live DuckDuckGo for injected-failure fallback). No geographic-region, multi-day, or real-world provider-outage claim is made beyond the observed queries.",
        "sections": {},
    }
    try:
        v = subprocess.run([binary, "version"], capture_output=True, text=True, timeout=5)
        results["binary_version"] = (v.stdout or "").strip()
    except Exception:
        results["binary_version"] = None
    if "concurrency" in sections:
        results["sections"]["concurrency"] = run_live_concurrency(binary, sx, queries, quick, backends)
    if "memory" in sections:
        results["sections"]["memory"] = run_live_memory(binary, sx, quick, backends)
    if "faults" in sections:
        results["sections"]["faults"] = run_live_faults(binary, queries, quick)
    if "extract" in sections:
        results["sections"]["extract"] = run_live_extract(binary, sx, queries, quick, backends)
    return results


def _parse_sections(value: str | None) -> list[str]:
    if not value:
        return list(ALL_SECTIONS)
    out = []
    for raw in value.split(","):
        key = raw.strip().lower()
        if not key:
            continue
        if key not in ALL_SECTIONS:
            raise SystemExit(f"unknown section '{raw}'; choose from {','.join(ALL_SECTIONS)}")
        if key not in out:
            out.append(key)
    if not out:
        raise SystemExit("no sections selected")
    return out


def markdown_summary(doc: dict) -> str:
    lines = [f"# triweb live benchmark summary", "",
             f"- Generated: {doc['generated_at']}",
             f"- Binary: {doc.get('binary_version')}",
             f"- Scope: {doc['measurement_scope']}", ""]
    sec = doc.get("sections", {})
    if "concurrency" in sec:
        s = sec["concurrency"]
        lines += ["## Live concurrency", "",
                  "| concurrency | requests | errors | p50 ms | p95 ms | p99 ms | throughput req/s |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        for lv in s["levels"]:
            ls = lv["latency_wall_ms"]
            lines.append(f"| {lv['concurrency']} | {lv['requests']} | {lv['errors']} | {ls['p50_ms']} | {ls['p95_ms']} | {ls['p99_ms']} | {lv['throughput_requests_per_s']} |")
        lines.append("")
    if "memory" in sec:
        s = sec["memory"]
        lines += ["## Live memory by --top", "",
                  "| --top | returned | RSS median MB | RSS min/max MB | all ok |",
                  "| --- | --- | --- | --- | --- |"]
        for row in s["by_top"]:
            lines.append(f"| {row['top']} | {row['results_returned']} | {row['rss_mb_median']} | {row['rss_mb_min']}–{row['rss_mb_max']} | {row['all_ok']} |")
        lines.append("")
    if "faults" in sec:
        s = sec["faults"]
        lines += ["## Live injected provider failure (SearXNG unavailable -> live DDG fallback)", "",
                  f"- Queries: {s['queries']}; ok: {s['ok']} ({s['success_rate_pct']}%); rows with failed hops: {s['rows_with_failed_hops']}; recovered: {s['recovered_rows']} ({s['recovery_rate_pct']}%); recovery types: {s['recovery_types']}", ""]
        for r in s["rows"]:
            lines.append(f"- {r['query_id']} `{r['query']}`: ok={r['ok']} results={r['results']} failed_hops={r['failed_hops']} recovery={r['recovery_type']} backends_used={r['backends_used']} backends_failed={r['backends_failed']}")
        lines.append("")
    if "extract" in sec:
        s = sec["extract"]
        lines += ["## Live page extraction and cache replay", "",
                  "| query | ok | results | pages ok/failed | page words (first page) | page elapsed ms |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for r in s["rows"]:
            p = r["pages"][0] if r.get("pages") else {}
            lines.append(f"| {r['query_id']} | {r['ok']} | {r['results']} | {r['pages_ok']}/{r['pages_failed']} | {p.get('words')} | {p.get('elapsed_ms')} |")
        lines.append("")
        cc = s.get("cache_replay_check")
        if cc:
            lines.append(f"- Cache replay check for `{cc['query']}`: first cached={cc['first_cached']}, second cached={cc['second_cached']}, results {cc['first_results']}→{cc['second_results']}, pages cached {cc['pages_first_cached']}→{cc['pages_second_cached']}, text equal={cc['page_text_equal']}")
            lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Opt-in live benchmark suite for triweb")
    p.add_argument("--sections", default=None, help="comma-separated: concurrency,memory,faults,extract")
    p.add_argument("--quick", action="store_true", default=True, help="smaller samples (default)")
    p.add_argument("--full", dest="quick", action="store_false", help="larger samples")
    p.add_argument("--searxng-url", default=None)
    p.add_argument("--backends", default="searxng", help="searxng (default), ddg_html, ddg_lite, or all (faults section always uses auto)")
    p.add_argument("--triweb", default=None)
    p.add_argument("--output", default=str(DEFAULT_OUTPUT))
    p.add_argument("--queries", default=str(DEFAULT_QUERIES))
    p.add_argument("--summary-only", metavar="JSON", default=None)
    args = p.parse_args(argv)
    if args.summary_only:
        doc = json.loads(Path(args.summary_only).read_text(encoding="utf-8"))
        print(markdown_summary(doc))
        return 0
    sections = _parse_sections(args.sections)
    binary = bs.resolve_binary(args.triweb)
    sx = searx_url(args.searxng_url)
    queries = lb.load_queries(args.queries)
    if not queries:
        raise SystemExit("no queries loaded")
    doc = run_suite(sections, args.quick, binary, sx, queries, args.backends)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(markdown_summary(doc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
