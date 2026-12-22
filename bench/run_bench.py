#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Resource, cold-start and deterministic-overhead benchmarks for triweb.

Measures:
  - stripped and unstripped binary size
  - Goose core lines and C shim lines
  - cold-start (triweb version, no network): median/p95 wall via posix_spawn
  - peak RSS for a live 10-result query (ru_maxrss from wait4)
  - deterministic same-response overhead vs direct curl against tests/mock_server.py
  - optional built-in OpenCode websearch provider availability

Writes bench/results/bench.json and prints markdown-ready numbers.
"""
from __future__ import annotations

import json
import os
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "bench" / "results"
BIN = os.environ.get("TRIWEB", str(ROOT / "triweb"))
HOME = os.environ.get("HOME", str(Path.home()))
sys.path.insert(0, str(ROOT / "tests"))
import mock_server  # noqa: E402


def pct(xs, q):
    s = sorted(xs)
    return s[min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))]


def spawn_once(exe, args):
    dn = os.open("/dev/null", os.O_WRONLY)
    try:
        t0 = time.perf_counter()
        pid = os.posix_spawn(exe, [exe, *args], os.environ,
                             file_actions=[(os.POSIX_SPAWN_DUP2, dn, 1)])
        _, _, ru = os.wait4(pid, 0)
        wall = (time.perf_counter() - t0) * 1000.0
        cpu = (ru.ru_utime + ru.ru_stime) * 1000.0
        return wall, cpu
    finally:
        os.close(dn)


def cold_start_multi(cases, runs=150, warmup=15):
    """Interleave cases in shuffled rounds so load drift affects all alike."""
    for _ in range(warmup):
        for exe, args in cases.values():
            spawn_once(exe, args)
    walls = {name: [] for name in cases}
    cpus = {name: [] for name in cases}
    names = list(cases)
    rng = random.Random(20261222)
    for _ in range(runs):
        order = names[:]
        rng.shuffle(order)
        for name in order:
            exe, args = cases[name]
            wall, cpu = spawn_once(exe, args)
            walls[name].append(wall)
            cpus[name].append(cpu)
    out = {}
    for name in names:
        w, c = walls[name], cpus[name]
        out[name] = {
            "runs": runs,
            "warmup_per_case": warmup,
            "method": "posix_spawn + wait4, stdout to /dev/null, no network; interleaved shuffled rounds",
            "median_ms": round(statistics.median(w), 2),
            "p95_ms": round(pct(w, 0.95), 2),
            "mean_ms": round(statistics.mean(w), 2),
            "min_ms": round(min(w), 2),
            "cpu_median_ms": round(statistics.median(c), 2),
        }
    return out


def peak_rss_live_query(top=10):
    args = [BIN, "query", "--query", "python programming language", "--top", str(top),
            "--max-time", "5000", "--backends", "auto"]
    out = tempfile.NamedTemporaryFile(delete=False)
    err = tempfile.NamedTemporaryFile(delete=False)
    t0 = time.perf_counter()
    pid = os.posix_spawn(BIN, args, os.environ, file_actions=[
        (os.POSIX_SPAWN_DUP2, out.fileno(), 1),
        (os.POSIX_SPAWN_DUP2, err.fileno(), 2),
    ])
    _, status, ru = os.wait4(pid, 0)
    wall = (time.perf_counter() - t0) * 1000.0
    out.close(); err.close()
    text = Path(out.name).read_text(encoding="utf-8", errors="replace")
    Path(out.name).unlink(missing_ok=True)
    Path(err.name).unlink(missing_ok=True)
    doc = None
    try:
        doc = json.loads(text)
    except Exception:
        pass
    return {
        "query": "python programming language",
        "requested_top": top,
        "exit": os.waitstatus_to_exitcode(status),
        "wall_ms": round(wall, 1),
        "results": len((doc or {}).get("results") or []),
        "ok": bool((doc or {}).get("ok")),
        "backends_used": ((doc or {}).get("triangulation") or {}).get("backends_used"),
        "elapsed_ms": ((doc or {}).get("stats") or {}).get("elapsed_ms"),
        "ru_maxrss_kb": ru.ru_maxrss,
        "ru_maxrss_mb": round(ru.ru_maxrss / 1024.0, 2),
    }


def deterministic_overhead(rounds=12):
    srv = mock_server.start_server(0)
    port = srv.server_address[1]
    sx = f"http://127.0.0.1:{port}"
    q = "goose programming language aardappel"
    url = f"{sx}/search?q=goose+programming+language+aardappel&format=json&language=en&safesearch=0"
    tri, curl = [], []
    order = ["curl", "triweb"]
    for i in range(rounds):
        random.shuffle(order)
        for which in order:
            if which == "triweb":
                t = time.perf_counter()
                p = subprocess.run([BIN, "query", "--query", q, "--top", "3", "--backends", "searxng",
                                    "--searxng-url", sx, "--retries", "0"], capture_output=True, text=True)
                dt = (time.perf_counter() - t) * 1000.0
                if p.returncode != 0:
                    raise SystemExit(f"triweb mock query failed: {p.stdout[:500]}")
                doc = json.loads(p.stdout)
                if len(doc["results"]) != 3:
                    raise SystemExit("expected 3 mock results")
                tri.append(dt)
            else:
                t = time.perf_counter()
                p = subprocess.run(["/bin/curl", "-sS", "-o", "/dev/null", url], capture_output=True, text=True)
                dt = (time.perf_counter() - t) * 1000.0
                if p.returncode != 0:
                    raise SystemExit(f"curl mock query failed: {p.stderr}")
                curl.append(dt)
    srv.shutdown()
    tm = statistics.median(tri); cm = statistics.median(curl)
    return {
        "rounds": rounds,
        "mock_results_per_query": 3,
        "triweb_median_ms": round(tm, 2),
        "triweb_p95_ms": round(pct(tri, 0.95), 2),
        "curl_median_ms": round(cm, 2),
        "curl_p95_ms": round(pct(curl, 0.95), 2),
        "delta_ms": round(tm - cm, 2),
        "ratio_triweb_over_curl": round(tm / cm, 3) if cm else None,
        "note": "Local loopback mock; process spawn dominates. Live 20-query comparison is in live_reliability.json.",
    }


def opencode_websearch_provider():
    exe = Path(HOME) / ".opencode/bin/opencode"
    if exe.exists():
        try:
            p = subprocess.run([str(exe), "api", "GET", "/api/websearch/provider"], capture_output=True, text=True, timeout=15)
            out = {"available": True, "exit": p.returncode}
            try:
                doc = json.loads(p.stdout)
                out["providers"] = [item.get("id") for item in (doc.get("data") or [])]
            except Exception:
                out["error"] = "provider response was not JSON"
            if p.returncode != 0:
                out["error"] = (p.stderr or p.stdout).strip()[:500]
            return out
        except Exception as exc:
            return {"available": False, "error": str(exc)}
    return {"available": False, "error": "opencode binary not found"}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    goose_lines = len((ROOT / "triweb.goose").read_text(encoding="utf-8").splitlines())
    c_lines = len((ROOT / "net.c").read_text(encoding="utf-8").splitlines())
    strip_dir = tempfile.mkdtemp(prefix="triweb-strip-")
    stripped = Path(strip_dir) / "triweb"
    shutil.copy2(BIN, stripped)
    subprocess.run(["strip", "-s", str(stripped)], check=True)
    result = {
        "generated_at_unix": int(time.time()),
        "host": {
            "platform": os.uname().sysname.lower() + "-" + os.uname().machine,
            "kernel": os.uname().release,
        },
        "binary": {
            "unstripped_bytes": Path(BIN).stat().st_size,
            "stripped_bytes": stripped.stat().st_size,
            "stripped_mb": round(stripped.stat().st_size / (1024 * 1024), 3),
        },
        "source_lines": {
            "triweb.goose_total": goose_lines,
            "triweb.goose_non_comment": sum(1 for l in (ROOT / "triweb.goose").read_text(encoding="utf-8").splitlines()
                                             if l.strip() and not l.strip().startswith("//")),
            "net.c": c_lines,
        },
        "cold_start": cold_start_multi({
            "triweb_unstripped": (BIN, ["version"]),
            "triweb_stripped": (str(stripped), ["version"]),
            "process_baseline_true": ("/bin/true", []),
        }),
        "peak_rss_live_10_result_query": peak_rss_live_query(10),
        "deterministic_overhead_vs_curl": deterministic_overhead(),
        "opencode_websearch_provider": opencode_websearch_provider(),
        "mcp_searxng": {
            "installed": shutil.which("mcp-searxng") is not None,
            "npx_available": shutil.which("npx") is not None,
        },
    }
    shutil.rmtree(strip_dir, ignore_errors=True)
    (OUT / "bench.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
