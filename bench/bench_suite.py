#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Advanced offline benchmark suite for triweb.

Sections (all deterministic and offline by default; no public internet calls):
  1. longitudinal   - resumable JSONL recorder self-test with mock faults
  2. geo            - per-region proxy/no-proxy self-test using a loopback proxy
  3. reliability    - fault injection: 429/500/408/timeout/403/captcha + recovery
  4. independence   - labelled source-family accuracy/confusion vs mock fixtures
  5. concurrency    - p50/p95/p99 latency at concurrency 1,2,4,8,16 (ThreadPoolExecutor)
  6. memory         - ru_maxrss via os.wait4 for --top 1,2,5,8,15,25

Default run is --quick; use --full for larger sample counts and --sections to
select a subset.  Writes bench/results/advanced_bench.json and prints a
Markdown-friendly summary.  Live multi-day or multi-region measurements require
running bench/longitudinal_bench.py and bench/geo_bench.py with real endpoints
and proxies; this suite never claims those were performed.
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
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import bench_mock  # noqa: E402
import geo_bench  # noqa: E402
import longitudinal_bench as lb  # noqa: E402

DEFAULT_QUERIES = HERE / "queries_120.json"
DEFAULT_LABELS = HERE / "independence_labels.json"
DEFAULT_OUTPUT = HERE / "results" / "advanced_bench.json"

SECTION_ALIASES = {
    "longitudinal": "longitudinal", "long": "longitudinal", "1": "longitudinal",
    "geo": "geo", "regions": "geo", "region": "geo", "2": "geo",
    "reliability": "reliability", "faults": "reliability", "fault": "reliability", "3": "reliability",
    "independence": "independence", "families": "independence", "accuracy": "independence", "4": "independence",
    "concurrency": "concurrency", "latency": "concurrency", "5": "concurrency",
    "memory": "memory", "rss": "memory", "6": "memory",
}
ALL_SECTIONS = ["longitudinal", "geo", "reliability", "independence", "concurrency", "memory"]


# ---------------------------------------------------------------------------
# Shared helpers

def resolve_binary(value: str | None = None) -> str:
    return value or os.environ.get("TRIWEB") or str(ROOT / "triweb")


def run_json_command(binary: str, args: list[str], env: dict, timeout: float = 10.0) -> dict:
    started = time.time()
    t0 = time.perf_counter()
    timed_out = False
    proc = None
    try:
        proc = subprocess.run([binary, *args], env=env, capture_output=True, text=True, timeout=timeout)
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
        "exit": None if proc is None else proc.returncode,
        "wall_ms": round(wall_ms, 2),
        "ok": False,
        "error": None,
        "results": 0,
        "elapsed_ms": None,
        "backends_used": [],
        "backends_failed": [],
        "hops": [],
        "_started_unix": started,
        "_doc": doc,
    }
    if timed_out:
        row["error"] = "PROCESS_TIMEOUT"
    elif doc is None:
        row["error"] = "INVALID_OUTPUT"
    else:
        doc_ok = bool(doc.get("ok")) and proc is not None and proc.returncode == 0
        results = doc.get("results") if isinstance(doc.get("results"), list) else []
        tri = doc.get("triangulation") if isinstance(doc.get("triangulation"), dict) else {}
        stats = doc.get("stats") if isinstance(doc.get("stats"), dict) else {}
        hops = [lb._compact_hop(h) for h in (doc.get("hops") or []) if isinstance(h, dict)]
        row.update({
            "ok": bool(doc_ok and len(results) > 0),
            "error": None if doc_ok and len(results) > 0 else (((doc.get("error") or {}).get("code")) or ("NO_RESULTS" if doc_ok else "UNKNOWN")),
            "results": len(results),
            "elapsed_ms": stats.get("elapsed_ms"),
            "backends_used": list(tri.get("backends_used") or []),
            "backends_failed": list(tri.get("backends_failed") or []),
            "hops": hops,
        })
    return row


def _public_row(row: dict) -> dict:
    return {k: v for k, v in row.items() if not k.startswith("_")}


# ---------------------------------------------------------------------------
# Section 3: deterministic provider fault injection & recovery

def fault_scenarios() -> list[dict]:
    return [
        {
            "id": "retry_429_then_ok",
            "description": "SearXNG HTTP 429 once, then 200 on retry attempt 2.",
            "category": "retry_recovery",
            "scripts": {"searxng": [{"kind": "http", "status": 429, "body": "Too Many Requests"}, {"kind": "ok"}]},
            "args": ["--backends", "searxng", "--retries", "1", "--top", "2", "--max-time", "2000"],
            "runs": 1,
            "expected": {"final_ok": True, "recovery": True, "fallback": False, "attempts_to_recovery": 2, "final_error": None},
        },
        {
            "id": "retry_500_then_ok",
            "description": "SearXNG HTTP 500 once, then 200 on retry attempt 2.",
            "category": "retry_recovery",
            "scripts": {"searxng": [{"kind": "http", "status": 500, "body": "Internal Server Error"}, {"kind": "ok"}]},
            "args": ["--backends", "searxng", "--retries", "1", "--top", "2", "--max-time", "2000"],
            "runs": 1,
            "expected": {"final_ok": True, "recovery": True, "fallback": False, "attempts_to_recovery": 2},
        },
        {
            "id": "retry_403_blocked_then_ok",
            "description": "SearXNG HTTP 403 blocked once, then 200 on retry attempt 2.",
            "category": "retry_recovery",
            "scripts": {"searxng": [{"kind": "http", "status": 403, "body": "Forbidden"}, {"kind": "ok"}]},
            "args": ["--backends", "searxng", "--retries", "1", "--top", "2", "--max-time", "2000"],
            "runs": 1,
            "expected": {"final_ok": True, "recovery": True, "fallback": False, "attempts_to_recovery": 2},
        },
        {
            "id": "retry_captcha_202_then_ok",
            "description": "SearXNG HTTP 202 human-verification page once, then 200 on retry attempt 2.",
            "category": "retry_recovery",
            "scripts": {"searxng": [{"kind": "captcha"}, {"kind": "ok"}]},
            "args": ["--backends", "searxng", "--retries", "1", "--top", "2", "--max-time", "2000"],
            "runs": 1,
            "expected": {"final_ok": True, "recovery": True, "fallback": False, "attempts_to_recovery": 2},
        },
        {
            "id": "retry_ddg_html_captcha_then_ok",
            "description": "DDG HTML returns 202 CAPTCHA once, then succeeds on retry attempt 2.",
            "category": "retry_recovery",
            "scripts": {"ddg_html": [{"kind": "captcha"}, {"kind": "ok"}]},
            "args": ["--backends", "ddg_html", "--retries", "1", "--top", "2", "--max-time", "3000"],
            "runs": 1,
            "expected": {"final_ok": True, "recovery": True, "fallback": False, "attempts_to_recovery": 2},
        },
        {
            "id": "fallback_searxng_429_to_ddg_html",
            "description": "SearXNG stays 429; auto cascade falls back to DDG HTML and succeeds.",
            "category": "fallback_recovery",
            "scripts": {"searxng": [{"kind": "http", "status": 429, "body": "Too Many Requests"}]},
            "args": ["--backends", "auto", "--retries", "0", "--top", "2", "--max-time", "3000"],
            "runs": 1,
            "expected": {"final_ok": True, "recovery": True, "fallback": True, "attempts_to_recovery": 1},
        },
        {
            "id": "fallback_searxng_500_to_ddg_html",
            "description": "SearXNG stays 500; auto cascade falls back to DDG HTML and succeeds.",
            "category": "fallback_recovery",
            "scripts": {"searxng": [{"kind": "http", "status": 500, "body": "Internal Server Error"}]},
            "args": ["--backends", "auto", "--retries", "0", "--top", "2", "--max-time", "3000"],
            "runs": 1,
            "expected": {"final_ok": True, "recovery": True, "fallback": True, "attempts_to_recovery": 1},
        },
        {
            "id": "fallback_searxng_403_to_ddg_html",
            "description": "SearXNG stays 403 blocked; auto cascade falls back to DDG HTML and succeeds.",
            "category": "fallback_recovery",
            "scripts": {"searxng": [{"kind": "http", "status": 403, "body": "Forbidden"}]},
            "args": ["--backends", "auto", "--retries", "0", "--top", "2", "--max-time", "3000"],
            "runs": 1,
            "expected": {"final_ok": True, "recovery": True, "fallback": True, "attempts_to_recovery": 1},
        },
        {
            "id": "fallback_searxng_captcha_to_ddg_html",
            "description": "SearXNG stays CAPTCHA 202; auto cascade falls back to DDG HTML and succeeds.",
            "category": "fallback_recovery",
            "scripts": {"searxng": [{"kind": "captcha"}]},
            "args": ["--backends", "auto", "--retries", "0", "--top", "2", "--max-time", "3000"],
            "runs": 1,
            "expected": {"final_ok": True, "recovery": True, "fallback": True, "attempts_to_recovery": 1},
        },
        {
            "id": "fallback_searxng_http408_timeout_to_ddg_html",
            "description": "SearXNG HTTP 408 maps to TIMEOUT quickly; auto cascade falls back to DDG HTML.",
            "category": "fallback_recovery",
            "scripts": {"searxng": [{"kind": "http", "status": 408, "body": "Request Timeout"}]},
            "args": ["--backends", "auto", "--retries", "0", "--top", "2", "--max-time", "3000"],
            "runs": 1,
            "expected": {"final_ok": True, "recovery": True, "fallback": True, "attempts_to_recovery": 1},
        },
        {
            "id": "timeout_cross_query_recovery",
            "description": "Real transport timeout via slow SearXNG on query 1; identical query 2 succeeds.",
            "category": "cross_query_recovery",
            "scripts": {"searxng": [{"kind": "ok", "sleep": 0.9}, {"kind": "ok"}]},
            "args": ["--backends", "searxng", "--retries", "0", "--top", "2", "--max-time", "500"],
            "runs": 2,
            "expected": {"final_ok": True, "recovery": True, "fallback": False, "first_error": "TIMEOUT", "attempts_to_recovery": 1},
        },
        {
            "id": "fallback_two_failures_to_ddg_lite",
            "description": "SearXNG 429 and DDG HTML 202, then DDG Lite succeeds (multi-step fallback).",
            "category": "fallback_recovery",
            "scripts": {
                "searxng": [{"kind": "http", "status": 429, "body": "Too Many Requests"}],
                "ddg_html": [{"kind": "captcha"}],
            },
            "args": ["--backends", "auto", "--retries", "0", "--top", "2", "--max-time", "3000"],
            "runs": 1,
            "expected": {"final_ok": True, "recovery": True, "fallback": True, "attempts_to_recovery": 1},
        },
        {
            "id": "permanent_429_no_retry",
            "description": "SearXNG stays 429 with retries=0; no recovery expected.",
            "category": "permanent_failure",
            "scripts": {"searxng": [{"kind": "http", "status": 429, "body": "Too Many Requests"}]},
            "args": ["--backends", "searxng", "--retries", "0", "--top", "2", "--max-time", "2000"],
            "runs": 1,
            "expected": {"final_ok": False, "recovery": False, "fallback": False, "final_error": "RATE_LIMITED", "failed_hops": 1},
        },
        {
            "id": "permanent_429_exhaust_retries",
            "description": "SearXNG stays 429 with retries=2; all 3 attempts fail, no recovery.",
            "category": "permanent_failure",
            "scripts": {"searxng": [{"kind": "http", "status": 429, "body": "Too Many Requests"}]},
            "args": ["--backends", "searxng", "--retries", "2", "--top", "2", "--max-time", "2000"],
            "runs": 1,
            "expected": {"final_ok": False, "recovery": False, "fallback": False, "final_error": "RATE_LIMITED", "failed_hops": 3},
        },
        {
            "id": "permanent_all_captcha",
            "description": "All three backends stay CAPTCHA 202; typed CAPTCHA error, no recovery.",
            "category": "permanent_failure",
            "scripts": {
                "searxng": [{"kind": "captcha"}],
                "ddg_html": [{"kind": "captcha"}],
                "ddg_lite": [{"kind": "captcha"}],
            },
            "args": ["--backends", "auto", "--retries", "0", "--top", "2", "--max-time", "3000"],
            "runs": 1,
            "expected": {"final_ok": False, "recovery": False, "fallback": False, "final_error": "CAPTCHA"},
        },
    ]


def _is_err_hop(h: dict) -> bool:
    return h.get("outcome") == "error" and bool(h.get("error"))


def _evaluate_scenario(sc: dict, rows: list[dict]) -> dict:
    all_hops: list[dict] = []
    for ri, row in enumerate(rows):
        for h in row["hops"]:
            item = dict(h)
            item["_row"] = ri
            all_hops.append(item)
    failed = [h for h in all_hops if _is_err_hop(h)]
    ok_hops = [h for h in all_hops if h.get("outcome") == "ok"]
    retry_hops = [h for h in all_hops if isinstance(h.get("attempt"), int) and h["attempt"] > 1]
    final_ok = bool(rows and rows[-1]["ok"])
    final_error = None
    if not final_ok:
        for row in reversed(rows):
            if row.get("error"):
                final_error = row["error"]
                break
    first_fail_idx = next((i for i, h in enumerate(all_hops) if _is_err_hop(h)), None)
    success_idx = None
    if first_fail_idx is not None:
        for i in range(first_fail_idx + 1, len(all_hops)):
            h = all_hops[i]
            if h.get("outcome") == "ok" and (h.get("results") or 0) > 0:
                success_idx = i
                break
    recovered = bool(final_ok and failed and success_idx is not None)
    fallback_used = any(bool(r.get("ok")) and bool(r.get("backends_failed")) for r in rows)
    recovering_backend = None
    attempts_to_recovery = None
    hops_to_recovery = None
    failed_hops_before_recovery = None
    time_to_recovery_ms = None
    if success_idx is not None:
        sh = all_hops[success_idx]
        recovering_backend = sh.get("backend")
        attempts_to_recovery = sh.get("attempt")
        hops_to_recovery = success_idx + 1
        assert first_fail_idx is not None
        failed_hops_before_recovery = sum(1 for h in all_hops[:success_idx] if _is_err_hop(h))
        first_row = all_hops[first_fail_idx]["_row"]
        success_row = sh["_row"]
        start = rows[first_row]["_started_unix"]
        end = rows[success_row]["_started_unix"] + rows[success_row]["wall_ms"] / 1000.0
        time_to_recovery_ms = round(max(0.0, (end - start) * 1000.0), 2)

    error_codes: dict[str, int] = {}
    for h in failed:
        code = str(h.get("error"))
        error_codes[code] = error_codes.get(code, 0) + 1

    expected = sc["expected"]
    checks: dict[str, bool] = {}
    checks["final_ok"] = final_ok == bool(expected.get("final_ok", True))
    if "recovery" in expected:
        checks["recovery"] = recovered == bool(expected["recovery"])
    if "fallback" in expected:
        checks["fallback"] = fallback_used == bool(expected["fallback"])
    if "final_error" in expected:
        checks["final_error"] = final_error == expected["final_error"]
    if "first_error" in expected:
        checks["first_error"] = (failed[0].get("error") if failed else None) == expected["first_error"]
    if "failed_hops" in expected:
        checks["failed_hops"] = len(failed) == int(expected["failed_hops"])
    if "attempts_to_recovery" in expected:
        checks["attempts_to_recovery"] = attempts_to_recovery == int(expected["attempts_to_recovery"])
    failed_checks = [k for k, v in checks.items() if not v]

    return {
        "id": sc["id"],
        "description": sc["description"],
        "category": sc["category"],
        "expected": expected,
        "expectations_met": not failed_checks,
        "failed_expectations": failed_checks,
        "final_ok": final_ok,
        "final_error": final_error,
        "recovered": recovered,
        "fallback_used": fallback_used,
        "recovering_backend": recovering_backend,
        "attempts_to_recovery": attempts_to_recovery,
        "extra_attempts": (attempts_to_recovery - 1) if isinstance(attempts_to_recovery, int) else None,
        "hops_to_recovery": hops_to_recovery,
        "failed_hops_before_recovery": failed_hops_before_recovery,
        "time_to_recovery_ms": time_to_recovery_ms,
        "total_hops": len(all_hops),
        "failed_hops": len(failed),
        "ok_hops": len(ok_hops),
        "retry_hops": len(retry_hops),
        "error_codes": dict(sorted(error_codes.items())),
        "backends_used_final": rows[-1]["backends_used"] if rows else [],
        "backends_failed_final": rows[-1]["backends_failed"] if rows else [],
        "rows": [_public_row(r) for r in rows],
    }


def run_reliability(binary: str, quick: bool = True) -> dict:
    scenarios = fault_scenarios()
    # Use neutral query text so fixture titles/snippets never contain words
    # like "captcha" or "blocked" that triweb's HTML heuristics would flag.
    scenario_queries = {sc["id"]: f"fault scenario {i + 1:02d}" for i, sc in enumerate(scenarios)}
    scripts = {scenario_queries[sc["id"]]: sc["scripts"] for sc in scenarios}
    tmp_root = Path(tempfile.mkdtemp(prefix="triweb-reliability-"))
    srv = None
    try:
        srv = bench_mock.start_mock_server(0, scripts=scripts)
        port = srv.server_address[1]
        sx = f"http://127.0.0.1:{port}"
        env = lb._mock_env(tmp_root, port)
        scenario_results = []
        for sc in scenarios:
            query = scenario_queries[sc["id"]]
            rows: list[dict] = []
            for _ in range(int(sc["runs"])):
                args = ["query", "--query", query, "--searxng-url", sx, *sc["args"]]
                row = run_json_command(binary, args, env, timeout=8.0)
                rows.append(row)
            scenario_results.append(_evaluate_scenario(sc, rows))
    finally:
        if srv is not None:
            srv.shutdown()
            srv.server_close()
        shutil.rmtree(tmp_root, ignore_errors=True)

    recoverable = [s for s in scenario_results if s["expected"].get("final_ok")]
    recovered_ok = [s for s in recoverable if s["recovered"] and s["final_ok"]]
    initial_failure = [s for s in scenario_results if s["failed_hops"] > 0]
    fallback_scenarios = [s for s in initial_failure if s["fallback_used"]]
    all_rows = [r for s in scenario_results for r in s["rows"]]
    failed_rows = sum(1 for r in all_rows if not r["ok"])
    total_hops = sum(s["ok_hops"] + s["failed_hops"] for s in scenario_results)
    failed_hops = sum(s["failed_hops"] for s in scenario_results)
    provider_failures: dict[str, dict[str, int]] = {}
    for s in scenario_results:
        for r in s["rows"]:
            for h in r["hops"]:
                if _is_err_hop(h):
                    b = str(h.get("backend"))
                    e = str(h.get("error"))
                    provider_failures.setdefault(b, {})
                    provider_failures[b][e] = provider_failures[b].get(e, 0) + 1
    retry_scenarios = [s for s in recoverable if s["retry_hops"] > 0]
    retry_ok = [s for s in retry_scenarios if s["recovered"]]
    times = [s["time_to_recovery_ms"] for s in recovered_ok if isinstance(s["time_to_recovery_ms"], (int, float))]
    attempts = [s["attempts_to_recovery"] for s in recovered_ok if isinstance(s["attempts_to_recovery"], int)]
    hops = [s["hops_to_recovery"] for s in recovered_ok if isinstance(s["hops_to_recovery"], int)]

    def _stat(vals: list[float]) -> dict:
        if not vals:
            return {"count": 0, "mean": None, "median": None, "min": None, "max": None}
        return {
            "count": len(vals),
            "mean": round(statistics.mean(vals), 2),
            "median": round(statistics.median(vals), 2),
            "min": min(vals),
            "max": max(vals),
        }

    aggregate = {
        "scenarios_total": len(scenario_results),
        "scenarios_expectations_met": sum(1 for s in scenario_results if s["expectations_met"]),
        "scenario_expectation_accuracy_pct": round(
            sum(1 for s in scenario_results if s["expectations_met"]) / len(scenario_results) * 100.0, 1),
        "recoverable_scenarios": len(recoverable),
        "recovered_scenarios": len(recovered_ok),
        "recovery_success_rate_pct": round(len(recovered_ok) / len(recoverable) * 100.0, 1) if recoverable else None,
        "failure_rate": {
            "hop_failure_rate_pct": round(failed_hops / total_hops * 100.0, 1) if total_hops else 0.0,
            "failed_hops": failed_hops,
            "total_attempt_hops": total_hops,
            "query_failure_rate_pct": round(failed_rows / len(all_rows) * 100.0, 1) if all_rows else 0.0,
            "failed_queries": failed_rows,
            "total_queries": len(all_rows),
            "note": "Fault-injection rates characterize these deliberately injected scenarios, not real-world provider failure rates.",
        },
        "fallback_rate": {
            "fallback_used_scenarios": len(fallback_scenarios),
            "scenarios_with_injected_failure": len(initial_failure),
            "fallback_rate_pct": round(len(fallback_scenarios) / len(initial_failure) * 100.0, 1) if initial_failure else 0.0,
            "successful_fallback_scenarios": sum(1 for s in fallback_scenarios if s["final_ok"]),
            "note": "Share of fault-injected scenarios whose successful final query came from a fallback backend.",
        },
        "retry_recovery": {
            "recovery_scenarios_with_retries": len(retry_scenarios),
            "recovered_with_retries": len(retry_ok),
            "retry_recovery_success_rate_pct": round(len(retry_ok) / len(retry_scenarios) * 100.0, 1) if retry_scenarios else None,
            "retry_hops_total": sum(s["retry_hops"] for s in scenario_results),
        },
        "time_to_recovery": {
            "elapsed_ms": _stat(times),
            "attempts_to_recovery": _stat(attempts),
            "hops_to_recovery": _stat(hops),
            "definition": "elapsed_ms is wall-clock from start of first failing invocation to completion of first recovering invocation; hops_to_recovery counts 1-based hops up to the first result-producing ok hop; attempts_to_recovery is the recovering backend attempt number.",
        },
        "provider_failures_by_backend_error": {b: dict(sorted(v.items())) for b, v in sorted(provider_failures.items())},
    }
    return {
        "mode": "offline-fault-injection",
        "measurement_note": "Deterministic local mock fault sequences against the real triweb binary; no public internet calls.",
        "aggregate": aggregate,
        "scenarios": scenario_results,
    }


# ---------------------------------------------------------------------------
# Section 4: source-family independence accuracy

def run_independence(binary: str, labels_path: str | Path = DEFAULT_LABELS, quick: bool = True) -> dict:
    dataset = json.loads(Path(labels_path).read_text(encoding="utf-8"))
    cases = dataset.get("cases") or []
    fixtures: dict[str, dict] = {}
    queries: dict[str, str] = {}
    for case in cases:
        q = case.get("query") or ("independence " + case["id"].replace("_", " "))
        queries[case["id"]] = q
        fx = {"results": case.get("searxng_results") or []}
        if "ddg_html_results" in case:
            fx["ddg_html_results"] = case["ddg_html_results"]
        if "ddg_lite_results" in case:
            fx["ddg_lite_results"] = case["ddg_lite_results"]
        fixtures[q] = fx
    tmp_root = Path(tempfile.mkdtemp(prefix="triweb-independence-"))
    srv = None
    try:
        srv = bench_mock.start_mock_server(0, fixtures=fixtures)
        port = srv.server_address[1]
        sx = f"http://127.0.0.1:{port}"
        env = lb._mock_env(tmp_root, port)
        results = []
        for case in cases:
            q = queries[case["id"]]
            args = ["query", "--query", q, "--backends", case["backends"],
                    "--searxng-url", sx, "--top", "10", "--retries", "0", "--max-time", "2000"]
            row = run_json_command(binary, args, env, timeout=8.0)
            doc = row.get("_doc") or {}
            returned = doc.get("results") if isinstance(doc.get("results"), list) else []
            expected_canonical = case.get("expected_canonical_url")
            target = None
            if expected_canonical:
                for r in returned:
                    if isinstance(r, dict) and (r.get("provenance") or {}).get("canonical_url") == expected_canonical:
                        target = r
                        break
            if target is None and not expected_canonical and len(returned) == 1:
                target = returned[0]
            actual_family_count = None
            actual_corroborated = None
            actual_backend_count = None
            actual_labels: list[str] = []
            actual_backends: list[str] = []
            actual_evidence = []
            if target is not None:
                prov = target.get("provenance") or {}
                actual_family_count = prov.get("family_count")
                actual_corroborated = bool(target.get("corroborated"))
                actual_backend_count = prov.get("backend_count")
                actual_labels = sorted(set(target.get("source_families") or []))
                actual_backends = sorted(set(target.get("backends") or []))
                actual_evidence = [
                    {"backend": ev.get("backend"), "engine": ev.get("engine"), "family": ev.get("family")}
                    for ev in (prov.get("evidence") or []) if isinstance(ev, dict)
                ]
            expected_families = case.get("expected_family_labels")
            expected_backend_count = case.get("expected_backend_count")
            checks = {
                "target_result_found": target is not None,
                "family_count": target is not None and actual_family_count == case.get("expected_family_count"),
                "corroborated": target is not None and actual_corroborated == bool(case.get("expected_corroborated")),
            }
            if expected_families is not None:
                checks["family_labels"] = target is not None and actual_labels == sorted(expected_families)
            if expected_backend_count is not None:
                checks["backend_count"] = target is not None and actual_backend_count == expected_backend_count
            failed_checks = [k for k, v in checks.items() if not v]
            results.append({
                "id": case["id"],
                "description": case.get("description"),
                "tags": case.get("tags") or [],
                "backends_requested": case["backends"],
                "query": q,
                "expected_canonical_url": expected_canonical,
                "expected_family_count": case.get("expected_family_count"),
                "expected_corroborated": bool(case.get("expected_corroborated")),
                "expected_family_labels": sorted(expected_families) if expected_families is not None else None,
                "expected_backend_count": expected_backend_count,
                "actual_family_count": actual_family_count,
                "actual_corroborated": actual_corroborated,
                "actual_family_labels": actual_labels,
                "actual_backend_count": actual_backend_count,
                "actual_backends": actual_backends,
                "actual_evidence": actual_evidence,
                "returned_results": len(returned),
                "wall_ms": row["wall_ms"],
                "passed": not failed_checks,
                "failed_checks": failed_checks,
            })
    finally:
        if srv is not None:
            srv.shutdown()
            srv.server_close()
        shutil.rmtree(tmp_root, ignore_errors=True)

    n = len(results)
    passed = [r for r in results if r["passed"]]
    family_ok = [r for r in results if r["expected_family_count"] == r["actual_family_count"]]
    corr_ok = [r for r in results if r["expected_corroborated"] == r["actual_corroborated"]]
    label_cases = [r for r in results if r["expected_family_labels"] is not None]
    label_ok = [r for r in label_cases if r["expected_family_labels"] == r["actual_family_labels"]]
    backend_cases = [r for r in results if r["expected_backend_count"] is not None]
    backend_ok = [r for r in backend_cases if r["expected_backend_count"] == r["actual_backend_count"]]

    family_confusion: dict[str, dict[str, int]] = {}
    corr_confusion: dict[str, dict[str, int]] = {}
    extra_labels: dict[str, int] = {}
    missing_labels: dict[str, int] = {}
    for r in results:
        ek = str(r["expected_family_count"])
        ak = str(r["actual_family_count"])
        family_confusion.setdefault(ek, {})
        family_confusion[ek][ak] = family_confusion[ek].get(ak, 0) + 1
        ck = "expected_" + str(r["expected_corroborated"]).lower()
        cv = "actual_" + str(r["actual_corroborated"]).lower()
        corr_confusion.setdefault(ck, {})
        corr_confusion[ck][cv] = corr_confusion[ck].get(cv, 0) + 1
        if r["expected_family_labels"] is not None:
            exp = set(r["expected_family_labels"])
            act = set(r["actual_family_labels"] or [])
            for lab in sorted(act - exp):
                extra_labels[lab] = extra_labels.get(lab, 0) + 1
            for lab in sorted(exp - act):
                missing_labels[lab] = missing_labels.get(lab, 0) + 1
    failed = [r for r in results if not r["passed"]]
    failed_summary = [{
        "id": r["id"],
        "failed_checks": r["failed_checks"],
        "expected": {
            "family_count": r["expected_family_count"],
            "corroborated": r["expected_corroborated"],
            "family_labels": r["expected_family_labels"],
            "backend_count": r["expected_backend_count"],
        },
        "actual": {
            "family_count": r["actual_family_count"],
            "corroborated": r["actual_corroborated"],
            "family_labels": r["actual_family_labels"],
            "backend_count": r["actual_backend_count"],
        },
        "tags": r["tags"],
    } for r in failed]

    summary = {
        "schema": "triweb.independence.summary.v1",
        "dataset": "bench/independence_labels.json",
        "cases_total": n,
        "cases_passed": len(passed),
        "case_accuracy_pct": round(len(passed) / n * 100.0, 1) if n else 0.0,
        "family_count_accuracy_pct": round(len(family_ok) / n * 100.0, 1) if n else 0.0,
        "corroborated_accuracy_pct": round(len(corr_ok) / n * 100.0, 1) if n else 0.0,
        "family_labels_exact_accuracy_pct": round(len(label_ok) / len(label_cases) * 100.0, 1) if label_cases else None,
        "backend_count_accuracy_pct": round(len(backend_ok) / len(backend_cases) * 100.0, 1) if backend_cases else None,
        "confusion": {
            "family_count": family_confusion,
            "corroborated": corr_confusion,
            "extra_actual_family_labels": dict(sorted(extra_labels.items())),
            "missing_expected_family_labels": dict(sorted(missing_labels.items())),
        },
        "failed_cases": failed_summary,
        "failed_known_mapping_gap_cases": [r["id"] for r in failed if "known-mapping-gap" in r["tags"]],
        "failed_other_cases": [r["id"] for r in failed if "known-mapping-gap" not in r["tags"]],
        "honesty_note": "Accuracy is computed against the external ground-truth labels for the triweb binary at run time; failed cases are reported, not excluded or faked. Extend bench/independence_labels.json to add cases as the family mapping improves.",
    }
    return {
        "mode": "offline-mock",
        "measurement_note": "Mock fixtures exercise real triweb parsing/clustering/family mapping without public internet calls.",
        "summary": summary,
        "cases": results,
    }


# ---------------------------------------------------------------------------
# Section 5: p50/p95/p99 latency under concurrent subprocess requests

def run_concurrency(binary: str, quick: bool = True) -> dict:
    levels = [1, 2, 4, 8, 16]
    requests_per_level = 16 if quick else 48
    warmup = 1 if quick else 3
    top = 5
    query = "concurrency benchmark query"
    level_results = []
    for level in levels:
        tmp_root = Path(tempfile.mkdtemp(prefix="triweb-concurrency-"))
        srv = None
        try:
            srv = bench_mock.start_mock_server(0)
            port = srv.server_address[1]
            sx = f"http://127.0.0.1:{port}"
            base_env = lb._mock_env(tmp_root, port)
            args = ["query", "--query", query, "--backends", "searxng", "--searxng-url", sx,
                    "--top", str(top), "--retries", "0", "--max-time", "2000"]

            def make_env(slot: int) -> dict:
                env = dict(base_env)
                env["TRIWEB_CACHE_DIR"] = str(tmp_root / "cache" / f"l{level}-slot-{slot}")
                env["TRIWEB_CACHE_TTL"] = "0"
                return env

            for _ in range(warmup):
                subprocess.run([binary, *args], env=make_env(-1), capture_output=True, text=True, timeout=8)

            def worker(slot: int) -> dict:
                timed_out = False
                proc = None
                t0 = time.perf_counter()
                try:
                    proc = subprocess.run([binary, *args], env=make_env(slot),
                                          capture_output=True, text=True, timeout=8)
                except subprocess.TimeoutExpired:
                    timed_out = True
                wall_ms = (time.perf_counter() - t0) * 1000.0
                rec = {
                    "slot": slot,
                    "wall_ms": round(wall_ms, 2),
                    "ok": False,
                    "error": None,
                    "results": 0,
                    "triweb_elapsed_ms": None,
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
                rec["results"] = len(rs)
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
            if srv is not None:
                srv.shutdown()
                srv.server_close()
            shutil.rmtree(tmp_root, ignore_errors=True)

        walls = [r["wall_ms"] for r in rows]
        ok_walls = [r["wall_ms"] for r in rows if r["ok"]]
        tri_elapsed = [r["triweb_elapsed_ms"] for r in rows if isinstance(r["triweb_elapsed_ms"], (int, float))]
        error_codes: dict[str, int] = {}
        for r in rows:
            if not r["ok"]:
                code = str(r.get("error") or "UNKNOWN")
                error_codes[code] = error_codes.get(code, 0) + 1
        level_results.append({
            "concurrency": level,
            "requests": requests_per_level,
            "warmup_requests": warmup,
            "errors": sum(1 for r in rows if not r["ok"]),
            "error_codes": dict(sorted(error_codes.items())),
            "batch_wall_ms": round(batch_wall_s * 1000.0, 2),
            "throughput_requests_per_s": round(requests_per_level / batch_wall_s, 2) if batch_wall_s else None,
            "latency_wall_ms": lb.latency_stats(walls),
            "latency_success_wall_ms": lb.latency_stats(ok_walls),
            "triweb_elapsed_ms": lb.latency_stats(tri_elapsed),
            "requests_raw": rows,
        })
    return {
        "mode": "offline-mock",
        "measurement_note": "Concurrent independent triweb subprocess invocations against a fresh local ThreadingHTTPServer mock per concurrency level.",
        "latency_method": "linear-interpolation percentile; wall_ms includes subprocess spawn and loopback HTTP",
        "cache_isolation": "Each request gets a unique TRIWEB_CACHE_DIR path plus TRIWEB_CACHE_TTL=0; HOME is a temporary directory.",
        "query": query,
        "top": top,
        "levels": level_results,
    }


# ---------------------------------------------------------------------------
# Section 6: memory consumption by --top value (ru_maxrss via os.wait4)
_RSS_HELPER = r"""
import json, os, sys, time
t = sys.argv[1:]
binary, outp, errp = t[0], t[1], t[2]
cmd = t[3:]
fd_out = os.open(outp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
fd_err = os.open(errp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
try:
    t0 = time.perf_counter()
    pid = os.posix_spawn(binary, cmd, os.environ, file_actions=[
        (os.POSIX_SPAWN_DUP2, fd_out, 1),
        (os.POSIX_SPAWN_DUP2, fd_err, 2),
    ])
finally:
    os.close(fd_out)
    os.close(fd_err)
_, status, ru = os.wait4(pid, 0)
print(json.dumps({
    "ru_maxrss_kb": ru.ru_maxrss,
    "exit": os.waitstatus_to_exitcode(status),
    "wall_ms": (time.perf_counter() - t0) * 1000.0,
}))
"""


def _measure_via_minimal_launcher(binary: str, cmd: list[str], env: dict, out_path: Path, err_path: Path):
    """Spawn through a minimal `python3 -S` helper so the wait4 ru_maxrss is not
    inflated by the heavy benchmark process's own resident set (Linux children
    inherit the parent's max-RSS watermark at fork/posix_spawn).  The helper
    baseline is ~7 MiB; reported values above that reflect the child binary."""
    args = [sys.executable, "-S", "-c", _RSS_HELPER, binary, str(out_path), str(err_path), *cmd]
    p = subprocess.run(args, env=env, capture_output=True, text=True, timeout=30)
    if p.returncode != 0:
        raise RuntimeError(f"rss launcher failed: {p.stderr[:300]}")
    return json.loads(p.stdout.strip())


def run_memory(binary: str, quick: bool = True) -> dict:
    tops = [1, 2, 5, 8, 15, 25]
    repeats = 2 if quick else 5
    tmp_root = Path(tempfile.mkdtemp(prefix="triweb-memory-"))
    srv = None
    try:
        fixtures = {"memory benchmark": bench_mock.make_fixture("memory benchmark", 30, ["google cse"])}
        srv = bench_mock.start_mock_server(0, fixtures=fixtures)
        port = srv.server_address[1]
        sx = f"http://127.0.0.1:{port}"
        base_env = lb._mock_env(tmp_root, port)
        top_results = []
        for top in tops:
            runs = []
            for rep in range(repeats):
                env = dict(base_env)
                env["TRIWEB_CACHE_DIR"] = str(tmp_root / "cache" / f"top{top}-run{rep}")
                env["TRIWEB_CACHE_TTL"] = "0"
                out_path = tmp_root / f"out-{top}-{rep}.json"
                err_path = tmp_root / f"err-{top}-{rep}.txt"
                out_fd = os.open(str(out_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                err_fd = os.open(str(err_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                cmd = [binary, "query", "--query", "memory benchmark", "--searxng-url", sx,
                       "--backends", "searxng", "--retries", "0", "--top", str(top), "--max-time", "3000"]
                os.close(out_fd)
                os.close(err_fd)
                measured = _measure_via_minimal_launcher(binary, cmd, env, out_path, err_path)
                ru_maxrss_kb = int(measured["ru_maxrss_kb"])
                exit_code = int(measured["exit"])
                wall_ms = float(measured["wall_ms"])
                text = out_path.read_text(encoding="utf-8", errors="replace")
                doc = None
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, dict):
                        doc = parsed
                except json.JSONDecodeError:
                    doc = None
                results_count = len((doc or {}).get("results") or [])
                rss_mb = ru_maxrss_kb / 1024.0
                runs.append({
                    "run": rep + 1,
                    "exit": exit_code,
                    "ok": bool((doc or {}).get("ok")) and results_count > 0,
                    "results_returned": results_count,
                    "ru_maxrss_kb": ru_maxrss_kb,
                    "rss_mb": round(rss_mb, 3),
                    "wall_ms": round(wall_ms, 2),
                    "triweb_elapsed_ms": ((doc or {}).get("stats") or {}).get("elapsed_ms"),
                })
            rss_vals = [r["rss_mb"] for r in runs]
            counts = [r["results_returned"] for r in runs]
            top_results.append({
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
        if srv is not None:
            srv.shutdown()
            srv.server_close()
        shutil.rmtree(tmp_root, ignore_errors=True)
    return {
        "mode": "offline-mock",
        "measurement_note": "Mock-backed query with 30 distinct-host results; --top slices returned results. Fresh process per run.",
        "rss_method": "minimal python3 -S launcher -> os.posix_spawn + os.wait4 ru_maxrss (Linux KiB converted to MiB); launcher baseline ~7 MiB.",
        "rss_measurement_note": "A minimal launcher avoids inflating child ru_maxrss with the heavy benchmark process's resident set; values above the ~7 MiB launcher baseline reflect the triweb process itself.",
        "limits": tops,
        "by_top": top_results,
    }


# ---------------------------------------------------------------------------
# Suite orchestration + Markdown summary

def _parse_sections(value: str | None) -> list[str]:
    if not value:
        return list(ALL_SECTIONS)
    out: list[str] = []
    for raw in value.split(","):
        key = raw.strip().lower()
        if not key:
            continue
        if key not in SECTION_ALIASES:
            raise SystemExit(f"unknown section '{raw}'; choose from {','.join(ALL_SECTIONS)}")
        canonical = SECTION_ALIASES[key]
        if canonical not in out:
            out.append(canonical)
    if not out:
        raise SystemExit("no sections selected")
    return out


def run_suite(sections: list[str], quick: bool, binary: str) -> dict:
    results: dict = {
        "schema": "triweb.advanced_bench.v1",
        "generated_at": lb.utc_now_iso(),
        "mode": "quick" if quick else "full",
        "binary": Path(binary).name,
        "binary_version": None,
        "sections_selected": sections,
        "offline_default": True,
        "measurement_scope": "All bench_suite sections run offline against loopback mock servers/proxies with isolated temporary HOME/cache. No live internet, geographic-region, or multi-day measurements are performed by bench_suite.py.",
        "sections": {},
    }
    try:
        p = subprocess.run([binary, "version"], capture_output=True, text=True, timeout=5)
        if p.returncode == 0:
            results["binary_version"] = p.stdout.strip().splitlines()[0] if p.stdout.strip() else ""
    except Exception:
        results["binary_version"] = None

    if "longitudinal" in sections:
        tmp_root = Path(tempfile.mkdtemp(prefix="triweb-suite-long-"))
        try:
            out = tmp_root / "longitudinal_selftest.jsonl"
            res = lb.run_mock_selftest(
                DEFAULT_QUERIES, out,
                queries_to_run=12 if quick else 24,
                mock_faults=True,
                batch_size=6 if quick else 12,
                batches=2,
                max_queries=12 if quick else 24,
                top=5, backends="auto", retries=1, max_time=2500,
            )
            summary = res["summary"]
            results["sections"]["longitudinal"] = {
                "mode": "offline-mock-self-test",
                "note": "Resumable JSONL recorder self-test in a temporary directory with deterministic mock faults; this is NOT a multi-day live run.",
                "rows_written": res["rows_written_this_run"],
                "rows": res["new_rows"],
                "summary": summary,
            }
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)

    if "geo" in sections:
        tmp_root = Path(tempfile.mkdtemp(prefix="triweb-suite-geo-"))
        try:
            out = tmp_root / "geo_selftest.jsonl"
            res = geo_bench.run_mock_selftest(
                DEFAULT_QUERIES, out,
                limit=4 if quick else 8,
                top=5, backends="auto", retries=1, max_time=2500,
            )
            results["sections"]["geo"] = {
                "mode": "offline-loopback-self-test",
                "note": "Loopback infrastructure test only: local_direct (no proxy) and local_proxy (local forwarding proxy) are not geographic regions.",
                "regions_configured": res["regions_configured"],
                "queries_selected": res["queries_selected"],
                "rows_written": res["rows_written_this_run"],
                "rows": res["rows"],
                "summary": res["summary"],
            }
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)

    if "reliability" in sections:
        results["sections"]["reliability"] = run_reliability(binary, quick=quick)
    if "independence" in sections:
        results["sections"]["independence"] = run_independence(binary, DEFAULT_LABELS, quick=quick)
    if "concurrency" in sections:
        results["sections"]["concurrency"] = run_concurrency(binary, quick=quick)
    if "memory" in sections:
        results["sections"]["memory"] = run_memory(binary, quick=quick)
    return results


def format_markdown(results: dict) -> str:
    lines: list[str] = []
    lines.append(f"# triweb advanced benchmark summary ({results['mode']})")
    lines.append("")
    lines.append(f"- Generated: {results['generated_at']}")
    lines.append(f"- Binary: {results['binary']} ({results.get('binary_version') or 'version unavailable'})")
    lines.append("- Scope: offline loopback mocks/proxies; no live internet, multi-day, or geographic-region claims.")
    lines.append(f"- Sections: {', '.join(results.get('sections_selected') or [])}")
    sec = results.get("sections", {})

    if "longitudinal" in sec:
        s = sec["longitudinal"]
        sm = s["summary"]
        ov = sm["overall"]
        lines += ["", "## 1. Longitudinal recorder self-test (offline mock)", ""]
        lines.append(f"- Rows written: {s['rows_written']}; days observed: {sm['days_count']} (not a multi-day run)")
        lines.append(f"- Success: {ov['ok']}/{ov['rows']} ({ov['success_rate_pct']}%); error codes: {ov['error_codes']}")
        lines.append(f"- Wall p50/p95: {ov['wall_ms']['p50_ms']}/{ov['wall_ms']['p95_ms']} ms; failed hops: {ov['failed_hops']}; retry hops: {ov['retry_hops']}")
        rec = sm["recovery"]["intra_query"]
        lines.append(f"- Intra-query recovery: {rec['recovered_rows']}/{rec['rows_with_failed_hops']} rows with failures recovered ({rec['recovery_success_rate_pct']}%), types={rec['recovery_types']}")

    if "geo" in sec:
        s = sec["geo"]
        sm = s["summary"]
        lines += ["", "## 2. Region/proxy self-test (loopback)", ""]
        lines.append(f"- Regions measured: {', '.join(sm['regions_measured']) or '(none)'} (local infrastructure labels, not geographic measurements)")
        for label, r in sm["regions"].items():
            lines.append(f"- {label}: ok={r['ok']}/{r['rows']} ({r['success_rate_pct']}%), errors={r['error_codes']}, wall p50/p95={r['wall_ms']['p50_ms']}/{r['wall_ms']['p95_ms']} ms, backends={r['backends_used_counts']}")
        infra = sm.get("self_test_infrastructure") or {}
        if infra:
            lines.append(f"- Local proxy forwarded requests: {infra.get('local_proxy_forwarded_requests')} (errors={infra.get('local_proxy_errors')})")

    if "reliability" in sec:
        s = sec["reliability"]
        a = s["aggregate"]
        lines += ["", "## 3. Provider fault injection & recovery (offline mock)", ""]
        lines.append(f"- Scenarios: {a['scenarios_total']}; expectations met: {a['scenarios_expectations_met']}/{a['scenarios_total']} ({a['scenario_expectation_accuracy_pct']}%)")
        lines.append(f"- Recovery success: {a['recovered_scenarios']}/{a['recoverable_scenarios']} recoverable scenarios ({a['recovery_success_rate_pct']}%)")
        fr = a["failure_rate"]
        fb = a["fallback_rate"]
        lines.append(f"- Failure rates: hop {fr['hop_failure_rate_pct']}% ({fr['failed_hops']}/{fr['total_attempt_hops']}), query {fr['query_failure_rate_pct']}% ({fr['failed_queries']}/{fr['total_queries']})")
        lines.append(f"- Fallback rate: {fb['fallback_used_scenarios']}/{fb['scenarios_with_injected_failure']} faulted scenarios ({fb['fallback_rate_pct']}%), successful fallback={fb['successful_fallback_scenarios']}")
        rr = a["retry_recovery"]
        lines.append(f"- Retry recovery: {rr['recovered_with_retries']}/{rr['recovery_scenarios_with_retries']} retry scenarios recovered ({rr['retry_recovery_success_rate_pct']}%); retry hops={rr['retry_hops_total']}")
        tr = a["time_to_recovery"]
        lines.append(f"- Time to recovery: elapsed median {tr['elapsed_ms']['median']} ms (min {tr['elapsed_ms']['min']}, max {tr['elapsed_ms']['max']}); attempts median {tr['attempts_to_recovery']['median']}; hops median {tr['hops_to_recovery']['median']}")
        lines.append(f"- Provider failures by backend/error: {a['provider_failures_by_backend_error']}")

    if "independence" in sec:
        s = sec["independence"]
        sm = s["summary"]
        lines += ["", "## 4. Source-family independence accuracy (labelled mock data)", ""]
        lines.append(f"- Cases passed: {sm['cases_passed']}/{sm['cases_total']} ({sm['case_accuracy_pct']}%)")
        lines.append(f"- Family-count accuracy: {sm['family_count_accuracy_pct']}%; corroborated accuracy: {sm['corroborated_accuracy_pct']}%; label-exact accuracy: {sm['family_labels_exact_accuracy_pct']}%; backend-count accuracy: {sm['backend_count_accuracy_pct']}%")
        lines.append(f"- Family-count confusion (expected -> actual): {sm['confusion']['family_count']}")
        if sm["failed_cases"]:
            lines.append(f"- Failed cases ({len(sm['failed_cases'])}): " + ", ".join(f"{c['id']} [{','.join(c['failed_checks'])}]" for c in sm["failed_cases"]))
        else:
            lines.append("- Failed cases: none")

    if "concurrency" in sec:
        s = sec["concurrency"]
        lines += ["", "## 5. Concurrent subprocess latency (offline mock)", ""]
        lines.append("| concurrency | requests | errors | p50 ms | p95 ms | p99 ms | min ms | max ms | throughput req/s |")
        lines.append("|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for lv in s["levels"]:
            ls = lv["latency_wall_ms"]
            lines.append(f"| {lv['concurrency']} | {lv['requests']} | {lv['errors']} | {ls['p50_ms']} | {ls['p95_ms']} | {ls['p99_ms']} | {ls['min_ms']} | {ls['max_ms']} | {lv['throughput_requests_per_s']} |")
        lines.append("- Each request is an independent triweb subprocess; cache isolated per request with TRIWEB_CACHE_DIR/TRIWEB_CACHE_TTL=0.")

    if "memory" in sec:
        s = sec["memory"]
        lines += ["", "## 6. Memory by --top limit (offline mock, ru_maxrss)", ""]
        lines.append("| --top | results returned | RSS median MB | RSS min MB | RSS max MB | repeats | all ok |")
        lines.append("|---:|---:|---:|---:|---:|---:|---|")
        for row in s["by_top"]:
            lines.append(f"| {row['top']} | {row['results_returned']} | {row['rss_mb_median']} | {row['rss_mb_min']} | {row['rss_mb_max']} | {row['repeats']} | {row['all_ok']} |")
        lines.append("- Measured via os.posix_spawn + os.wait4 ru_maxrss on fresh processes; includes process baseline and mock loopback overhead.")
    return "\n".join(lines) + "\n"


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Advanced offline benchmark suite for triweb")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--quick", action="store_true", help="quick run (default)")
    mode.add_argument("--full", action="store_true", help="larger sample counts")
    p.add_argument("--sections", default=None,
                   help="comma-separated subset: longitudinal,geo,reliability,independence,concurrency,memory")
    p.add_argument("--output", default=str(DEFAULT_OUTPUT), help="JSON result path (default bench/results/advanced_bench.json)")
    p.add_argument("--triweb", default=None, help="triweb binary (default env TRIWEB or repo triweb)")
    p.add_argument("--list-sections", action="store_true", help="print section names and exit")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.list_sections:
        print("\n".join(ALL_SECTIONS))
        return 0
    sections = _parse_sections(args.sections)
    quick = not args.full
    binary = resolve_binary(args.triweb)
    result = run_suite(sections, quick, binary)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(format_markdown(result))
    try:
        rel_out = out.resolve().relative_to(ROOT)
        print(f"\nWrote JSON: {rel_out}")
    except ValueError:
        print(f"\nWrote JSON: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
