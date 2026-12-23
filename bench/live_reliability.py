#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Live 20-query reliability and latency comparison.

Paths compared, alternating order per query to limit ordering bias:
  1. triweb auto cascade (SearXNG -> DDG HTML -> DDG Lite), top 10, max 5000ms.
  2. SearXNG JSON only via direct curl (the closest trivial keyless path).

Writes bench/results/live_reliability.json and prints a markdown summary.
Requires a running SearXNG companion (scripts/searxng.sh ensure) or SEARXNG_URL.
"""
from __future__ import annotations

import hashlib
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "bench" / "results"
BIN = os.environ.get("TRIWEB", str(ROOT / "triweb"))
HOME = os.environ.get("HOME", str(Path.home()))


def searx_url() -> str:
    for var in ("SEARXNG_URL", "TRIWEB_SEARXNG_URL"):
        v = os.environ.get(var, "").strip()
        if v:
            return v.rstrip("/")
    p = Path(HOME) / ".local/share/triweb/searxng.url"
    if p.exists():
        return p.read_text(encoding="utf-8").strip().rstrip("/")
    raise SystemExit("no SearXNG URL found; run scripts/searxng.sh ensure or set SEARXNG_URL")


QUERIES = [
    "python official documentation",
    "rust ownership borrow checker",
    "goose programming language aardappel",
    "sqlite json1 functions",
    "postgresql vacuum documentation",
    "linux kernel official website",
    "searxng documentation",
    "opencode plugin documentation",
    "rfc 9110 http semantics",
    "wikipedia ada lovelace",
    "duckduckgo html search",
    "systemd journalctl vacuum",
    "git rebase interactive documentation",
    "curl error 28 timeout",
    "東京 天気",
    "café résumé guide",
    "machine learning overfitting regularization",
    "nginx reverse proxy websocket configuration",
    "docker compose healthcheck example",
    "python asyncio task group documentation",
]


def pct(xs, q):
    if not xs:
        return None
    s = sorted(xs)
    idx = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return s[idx]


def run_triweb(query: str):
    args = [BIN, "query", "--query", query, "--top", "10", "--max-time", "5000", "--backends", "auto", "--no-cache"]
    t0 = time.perf_counter()
    p = subprocess.run(args, capture_output=True, text=True, timeout=8)
    wall = (time.perf_counter() - t0) * 1000.0
    try:
        doc = json.loads(p.stdout)
    except Exception:
        doc = None
    row = {
        "path": "triweb_auto",
        "query": query,
        "exit": p.returncode,
        "wall_ms": round(wall, 2),
        "status": "ok" if (p.returncode == 0 and doc and doc.get("ok")) else "error",
        "error": None if (doc and doc.get("ok")) else ((doc or {}).get("error", {}) or {}).get("code", "INVALID_OUTPUT"),
        "results": 0,
        "top_url": None,
        "backends_used": [],
        "backends_failed": [],
        "hops": [],
        "elapsed_ms": None,
        "rate_limited_hops": 0,
        "blocked_hops": 0,
        "captcha_hops": 0,
        "timeout_hops": 0,
    }
    if doc:
        rs = doc.get("results") or []
        row["results"] = len(rs)
        row["top_url"] = rs[0]["url"] if rs else None
        tr = doc.get("triangulation") or {}
        row["backends_used"] = tr.get("backends_used") or []
        row["backends_failed"] = tr.get("backends_failed") or []
        for h in doc.get("hops") or []:
            row["hops"].append({
                "backend": h.get("backend"), "stage": h.get("stage"), "status": h.get("status"),
                "outcome": h.get("outcome"), "error": h.get("error"), "elapsed_ms": h.get("elapsed_ms"),
            })
            if h.get("error") == "RATE_LIMITED":
                row["rate_limited_hops"] += 1
            if h.get("error") == "BLOCKED":
                row["blocked_hops"] += 1
            if h.get("error") == "CAPTCHA":
                row["captcha_hops"] += 1
            if h.get("error") == "TIMEOUT":
                row["timeout_hops"] += 1
        row["elapsed_ms"] = (doc.get("stats") or {}).get("elapsed_ms")
        if not (p.returncode == 0 and doc.get("ok")) and row["error"] is None:
            row["error"] = ((doc.get("error") or {}).get("code"))
    if row["results"] == 0 and row["status"] == "ok":
        row["status"] = "empty"
    return row


def run_curl(query: str, base: str):
    url = f"{base}/search?q={urllib.parse.quote_plus(query)}&format=json&language=en&safesearch=0"
    t0 = time.perf_counter()
    p = subprocess.run(["/bin/curl", "-sS", "-m", "5", "-w", "\n__HTTP__%{http_code}", url],
                       capture_output=True, text=True, timeout=8)
    wall = (time.perf_counter() - t0) * 1000.0
    text = p.stdout
    code = None
    if "\n__HTTP__" in text:
        text, tail = text.rsplit("\n__HTTP__", 1)
        try:
            code = int(tail.strip())
        except ValueError:
            code = None
    row = {
        "path": "searxng_curl",
        "query": query,
        "exit": p.returncode,
        "http_status": code,
        "wall_ms": round(wall, 2),
        "status": "error",
        "error": None,
        "results": 0,
        "top_url": None,
    }
    if p.returncode != 0:
        if p.returncode == 28:
            row["error"] = "TIMEOUT"
        else:
            row["error"] = "BACKEND_UNAVAILABLE"
        return row
    if code == 403:
        row["error"] = "BLOCKED"
        return row
    if code == 429:
        row["error"] = "RATE_LIMITED"
        return row
    # A 200 JSON document is parsed before any CAPTCHA heuristic: result text
    # can legitimately mention "captcha".  CAPTCHA checks apply to non-JSON
    # responses (HTML challenge pages) or explicit 202.
    if code == 200:
        try:
            doc = json.loads(text)
            rs = doc.get("results") or []
            row["results"] = len(rs)
            row["top_url"] = rs[0].get("url") if rs else None
            row["status"] = "ok" if rs else "empty"
            if not rs:
                row["error"] = "NO_RESULTS"
            return row
        except Exception:
            pass
    body_lower = text.lower()
    captcha = "anomaly-modal" in body_lower or "human verification" in body_lower or "verify you are human" in body_lower
    if code == 202 or captcha:
        row["error"] = "CAPTCHA"
        return row
    row["error"] = "BACKEND_UNAVAILABLE"
    return row


def summarize(rows, path):
    r = [x for x in rows if x["path"] == path]
    n = len(r)
    ok = sum(1 for x in r if x["status"] == "ok")
    walls = [x["wall_ms"] for x in r]
    errs = {}
    for x in r:
        if x["error"]:
            errs[x["error"]] = errs.get(x["error"], 0) + 1
    return {
        "n": n,
        "success": ok,
        "success_rate": round(ok / n * 100.0, 1) if n else 0.0,
        "errors": errs,
        "median_wall_ms": round(statistics.median(walls), 1) if walls else None,
        "p95_wall_ms": round(pct(walls, 0.95), 1) if walls else None,
        "mean_wall_ms": round(statistics.mean(walls), 1) if walls else None,
        "rate_limit_hops": sum(x.get("rate_limited_hops", 0) for x in r),
        "blocked_hops": sum(x.get("blocked_hops", 0) for x in r),
        "captcha_hops": sum(x.get("captcha_hops", 0) for x in r),
        "timeout_hops": sum(x.get("timeout_hops", 0) for x in r),
    }


def main():
    base = searx_url()
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, q in enumerate(QUERIES):
        if i % 2 == 0:
            a = run_curl(q, base)
            b = run_triweb(q)
        else:
            b = run_triweb(q)
            a = run_curl(q, base)
        rows.extend([a, b])
        print(f"{i + 1:02d} curl={a['status']}/{a['error']} {a['wall_ms']}ms | "
              f"triweb={b['status']}/{b['error']} {b['wall_ms']}ms used={','.join(b['backends_used'])}", flush=True)
    binary_path = Path(BIN)
    binary_sha256 = None
    binary_version = None
    if binary_path.exists():
        binary_sha256 = hashlib.sha256(binary_path.read_bytes()).hexdigest()
        try:
            binary_version = subprocess.run([str(binary_path), "version"], capture_output=True,
                                            text=True, timeout=5).stdout.strip()
        except Exception:
            binary_version = None
    summary = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated_at_unix": int(time.time()),
        "binary": binary_path.name,
        "binary_sha256": binary_sha256,
        "binary_version": binary_version,
        "searxng_url": base,
        "measurement_note": "Single-host live 20-query capture against the local SearXNG companion; --no-cache disables triweb persistent cache. Not a multi-day or geographic measurement.",
        "order": "alternating: even queries curl then triweb; odd queries triweb then curl",
        "queries": len(QUERIES),
        "triweb_auto": summarize(rows, "triweb_auto"),
        "searxng_curl": summarize(rows, "searxng_curl"),
        "rows": rows,
    }
    tri = summary["triweb_auto"]
    base_s = summary["searxng_curl"]
    summary["overhead"] = {
        "median_wall_ratio_triweb_over_curl": round(tri["median_wall_ms"] / base_s["median_wall_ms"], 3)
        if tri["median_wall_ms"] and base_s["median_wall_ms"] else None,
        "median_wall_delta_ms": round(tri["median_wall_ms"] - base_s["median_wall_ms"], 1)
        if tri["median_wall_ms"] is not None and base_s["median_wall_ms"] is not None else None,
    }
    (OUT / "live_reliability.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print("\n== summary ==")
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}, indent=2))


if __name__ == "__main__":
    main()
