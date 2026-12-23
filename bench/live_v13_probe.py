#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Opt-in live probe for triweb v1.3 session and direct-youtube behavior.

Runs two real-network probes against the compiled triweb binary and writes a
compact, timestamped JSON capture (binary version/SHA-256, wall times, parsed
hop/results summaries, cookie-jar file names only). It is not part of the
deterministic test suite and does not require or start SearXNG: the fallback
probe points --searxng-url at a closed loopback port so the cascade exercises
DDG HTML/Lite retries and per-profile cookie-jar persistence.

Usage:
  TRIWEB="$PWD/triweb" python3 bench/live_v13_probe.py --output bench/results/v13_live_probe.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def binary_meta(binary: Path) -> dict:
    p = subprocess.run([str(binary), "version"], capture_output=True, text=True, timeout=5)
    return {"version": p.stdout.strip(), "sha256": sha256(binary), "bytes": binary.stat().st_size}


def run_probe(binary: Path, args: list[str], home: Path, cache_dir: Path, timeout: float = 12.0) -> dict:
    env = dict(os.environ)
    env["HOME"] = str(home)
    env.pop("SEARXNG_URL", None)
    env.pop("TRIWEB_SEARXNG_URL", None)
    t0 = time.monotonic()
    p = subprocess.run([str(binary), *args], env=env, capture_output=True, text=True, timeout=timeout)
    wall_ms = round((time.monotonic() - t0) * 1000.0, 2)
    try:
        doc = json.loads(p.stdout)
    except Exception as exc:
        return {"args": args, "exit_code": p.returncode, "wall_ms": wall_ms,
                "parse_error": str(exc), "stdout_head": p.stdout[:400], "stderr_head": p.stderr[:400]}
    hops = []
    for h in doc.get("hops", []):
        hops.append({k: h.get(k) for k in
                     ("backend", "attempt", "stage", "status", "outcome", "error",
                      "results", "elapsed_ms", "message")})
    results = []
    for r in doc.get("results", []):
        results.append({k: r.get(k) for k in
                        ("rank", "title", "url", "snippet", "confidence", "confidence_label",
                         "source_families", "backends", "corroborated")})
    tri = doc.get("triangulation", {})
    files = sorted(x.name for x in cache_dir.iterdir()) if cache_dir.exists() else []
    public_args = []
    skip = False
    for a in args:
        if skip:
            public_args.append("<temporary cache dir>")
            skip = False
            continue
        public_args.append(a)
        if a == "--cache-dir":
            skip = True
    return {
        "args": public_args,
        "exit_code": p.returncode,
        "wall_ms": wall_ms,
        "ok": doc.get("ok"),
        "error": doc.get("error"),
        "stats": doc.get("stats"),
        "triangulation": {k: tri.get(k) for k in
                          ("candidate_evidence", "cluster_count", "returned", "corroborated_results",
                           "multi_backend_results", "mean_confidence", "backends_used",
                           "backends_failed", "diversity_skipped")},
        "hops": hops,
        "results": results,
        "cookie_jar_files": files,
        "stderr_head": p.stderr[:200],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--triweb", default=os.environ.get("TRIWEB", "triweb"))
    ap.add_argument("--output", default="bench/results/v13_live_probe.json")
    ap.add_argument("--query", default="anime recap full series 5 hour")
    ap.add_argument("--youtube-query", default="anime recaps 5 hours")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--max-time", type=int, default=5000)
    args = ap.parse_args()

    binary = Path(args.triweb).resolve()
    if not binary.exists():
        print(f"triweb binary not found: {binary}", file=sys.stderr)
        return 2
    meta = binary_meta(binary)
    with tempfile.TemporaryDirectory(prefix="triweb-v13-probe-") as td:
        tmp = Path(td)
        home = tmp / "home"
        home.mkdir()
        yt_cache = tmp / "yt-cache"
        ddg_cache = tmp / "ddg-cache"
        yt_cache.mkdir()
        ddg_cache.mkdir()
        yt_args = [
            "query", args.youtube_query, "--domain", "youtube.com", "--backends", "youtube",
            "--top", str(args.top), "--retries", "0", "--max-time", str(args.max_time),
            "--no-cache", "--cache-dir", str(yt_cache),
        ]
        ddg_args = [
            "query", args.query, "--backends", "auto", "--searxng-url", "http://127.0.0.1:1",
            "--top", str(args.top), "--retries", "1", "--max-time", str(args.max_time),
            "--no-cache", "--cache-dir", str(ddg_cache),
        ]
        capture = {
            "schema": "triweb.live_probe.v1",
            "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "binary": meta,
            "probes": {
                "youtube_direct": run_probe(binary, yt_args, home, yt_cache),
                "auto_with_closed_searxng": run_probe(binary, ddg_args, home, ddg_cache),
            },
        }
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(capture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    yt = capture["probes"]["youtube_direct"]
    fb = capture["probes"]["auto_with_closed_searxng"]
    print(f"wrote {out_path} at {capture['generated_at']}")
    print(f"youtube_direct: ok={yt.get('ok')} returned={yt.get('triangulation', {}).get('returned')} wall_ms={yt.get('wall_ms')}")
    print(f"auto_with_closed_searxng: ok={fb.get('ok')} used={fb.get('triangulation', {}).get('backends_used')} "
          f"failed={fb.get('triangulation', {}).get('backends_failed')} wall_ms={fb.get('wall_ms')} "
          f"cookies={len(fb.get('cookie_jar_files', []))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
