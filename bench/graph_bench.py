#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Deterministic headless-graph benchmark vs flat per-question search.

Uses only the loopback mock server in tests/mock_server.py and an isolated
temporary HOME/cache directory; no public internet calls are made.

Measured:
  - ingest: graph-enabled mock queries and resulting nodes/edges/observations
  - graph_path_multihop: local proof-carrying `graph path Alpha Corp -> Epsilon AI`
    (2 hops) with zero HTTP requests
  - flat_two_query_refetch: two fresh flat `query` calls for the same source
    facts (no cache), the flat baseline for answering the 2-hop question
  - graph_connect_negative_cached vs flat_negative_refetch: repeat lookup of a
    previously disproven pair (negative evidence receipt) vs fresh flat search

Writes bench/results/graph_bench.json and prints a Markdown-ready summary.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tests"))
import mock_server  # noqa: E402


def pct(xs: list[float], q: float) -> float:
    s = sorted(xs)
    return s[min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def run_json(binary: str, args: list[str], env: dict[str, str], timeout: float = 15.0):
    t0 = time.perf_counter()
    p = subprocess.run([binary, *args], env=env, capture_output=True, text=True, timeout=timeout)
    wall_ms = (time.perf_counter() - t0) * 1000.0
    try:
        doc = json.loads(p.stdout)
    except Exception as exc:
        raise RuntimeError(f"non-JSON output (exit {p.returncode}): {p.stdout[:400]} {p.stderr[:200]}") from exc
    if p.returncode != 0 or not doc.get("ok"):
        raise RuntimeError(f"command failed (exit {p.returncode}): {doc}")
    return wall_ms, doc, p.stdout


def measure(fn, rounds: int, warmup: int = 2):
    for _ in range(warmup):
        fn()
    walls: list[float] = []
    for _ in range(rounds):
        wall, _ = fn()
        walls.append(wall)
    return {
        "rounds": rounds,
        "warmup_per_case": warmup,
        "median_ms": round(statistics.median(walls), 2),
        "p95_ms": round(pct(walls, 0.95), 2),
        "mean_ms": round(statistics.mean(walls), 2),
        "min_ms": round(min(walls), 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--rounds", type=int, default=15)
    ap.add_argument("--binary", default=os.environ.get("TRIWEB", str(ROOT / "triweb")))
    ap.add_argument("--output", default=str(HERE / "results" / "graph_bench.json"))
    args = ap.parse_args()
    binary = str(Path(args.binary).resolve())
    if not Path(binary).exists():
        raise SystemExit(f"triweb binary not found: {binary}")

    srv = mock_server.start_server(0)
    sx_url = f"http://127.0.0.1:{srv.server_port}/search"
    tmp = Path(tempfile.mkdtemp(prefix="triweb-graph-bench-"))
    cache = tmp / "cache"
    env = dict(
        os.environ,
        HOME=str(tmp),
        TRIWEB_IMPERSONATE="0",
        TRIWEB_CAPTCHA_HELPER="/nonexistent/captcha-helper",
        TRIWEB_HEALTH="0",
    )
    common = ["--cache-dir", str(cache)]
    sx = ["--backends", "searxng", "--searxng-url", sx_url, "--retries", "0"]

    def req_count() -> int:
        return len(srv.state.requests)

    try:
        version_proc = subprocess.run([binary, "version"], env=env, capture_output=True, text=True, check=True)
        ingest_rows = []
        for q, space in (
            ("alpha beta acquisition", "bench"),
            ("beta epsilon partnership", "bench"),
            ("gamma holdings alias acquisition", "bench"),
        ):
            before = req_count()
            wall, doc, raw = run_json(
                binary,
                ["query", q, "--graph", "on", "--graph-space", space, "--top", "4", *sx, *common],
                env,
            )
            g = doc["graph"]
            ingest_rows.append({
                "query": q,
                "wall_ms": round(wall, 2),
                "http_requests": req_count() - before,
                "events_added": g["events_added"],
                "new_edges": len(g["new_edges"]),
                "nodes": g["nodes"],
                "edges": g["edges"],
                "output_bytes": len(raw.encode("utf-8")),
            })
        _, stats_doc, _ = run_json(binary, ["graph", "stats", "--graph-space", "bench", *common], env)
        stats = stats_doc["stats"]

        def graph_path():
            before = req_count()
            wall, doc, raw = run_json(
                binary,
                ["graph", "path", "Alpha Corp", "Epsilon AI", "--graph-space", "bench", "--evidence", *common],
                env,
            )
            if not doc.get("found") or not doc.get("paths"):
                raise RuntimeError(f"graph path failed: {doc}")
            if req_count() != before:
                raise RuntimeError("local graph path issued HTTP requests")
            one = doc["paths"][0]
            if one["hop_count"] != 2 or [e["predicate"] for e in one["edges"]] != ["acquired", "partnered_with"]:
                raise RuntimeError(f"unexpected path: {one}")
            for edge in one["edges"]:
                if not (edge.get("quote") and edge.get("source_url") and edge.get("source_family")
                        and edge.get("backend") and edge.get("observed_at") and edge.get("evidence")):
                    raise RuntimeError(f"edge missing proof fields: {edge}")
            return wall, len(raw.encode("utf-8"))

        def flat_two_query_refetch():
            before = req_count()
            wall_a, doc_a, raw_a = run_json(
                binary,
                ["query", "alpha beta acquisition", "--top", "4", *sx, "--no-cache", *common],
                env,
            )
            wall_b, doc_b, raw_b = run_json(
                binary,
                ["query", "beta epsilon partnership", "--top", "4", *sx, "--no-cache", *common],
                env,
            )
            if req_count() - before != 2:
                raise RuntimeError("flat refetch expected 2 HTTP requests")
            if not doc_a.get("results") or not doc_b.get("results"):
                raise RuntimeError("flat refetch returned no results")
            return wall_a + wall_b, len(raw_a.encode("utf-8")) + len(raw_b.encode("utf-8"))

        path_row = measure(graph_path, args.rounds)
        flat_row = measure(flat_two_query_refetch, args.rounds)
        path_row.update({
            "http_requests_per_call": 0,
            "hops": 2,
            "proof_carrying_edges": 2,
            "output_bytes": graph_path()[1],
        })
        flat_row.update({
            "http_requests_per_call": 2,
            "proof_carrying_edges": 0,
            "output_bytes": flat_two_query_refetch()[1],
            "note": "Fresh flat queries return source snippets but no persistent cross-query path or per-edge receipt graph.",
        })

        # Negative evidence: first connect searches the web and records no_evidence,
        # repeat calls replay the receipt locally with zero HTTP requests.
        _, neg_first, _ = run_json(
            binary,
            ["graph", "connect", "Novel One", "Unseen Two", "--graph-space", "bench", *sx, *common],
            env,
        )
        if neg_first.get("connected") is not False or neg_first.get("negative_evidence") is not True:
            raise RuntimeError(f"negative evidence was not recorded: {neg_first}")
        exp = neg_first.get("negative_expires_at")

        def graph_neg_cached():
            before = req_count()
            wall, doc, raw = run_json(
                binary,
                ["graph", "connect", "Novel One", "Unseen Two", "--graph-space", "bench", *common],
                env,
            )
            if req_count() != before:
                raise RuntimeError("cached negative evidence issued HTTP requests")
            if doc.get("source") != "negative_cache" or doc.get("negative_expires_at") != exp:
                raise RuntimeError(f"unexpected negative replay: {doc}")
            return wall, len(raw.encode("utf-8"))

        def flat_neg_refetch():
            before = req_count()
            wall, doc, raw = run_json(
                binary,
                ["query", "novel one unseen two", "--top", "4", *sx, "--no-cache", *common],
                env,
            )
            if req_count() - before != 1:
                raise RuntimeError("flat negative refetch expected 1 HTTP request")
            return wall, len(raw.encode("utf-8"))

        neg_graph_row = measure(graph_neg_cached, args.rounds)
        neg_flat_row = measure(flat_neg_refetch, args.rounds)
        neg_graph_row.update({"http_requests_per_call": 0, "negative_evidence": True, "output_bytes": graph_neg_cached()[1]})
        neg_flat_row.update({"http_requests_per_call": 1, "negative_evidence": False, "output_bytes": flat_neg_refetch()[1]})

        # Local-first connect on already remembered facts (0 HTTP requests).
        def graph_connect_local():
            before = req_count()
            wall, doc, raw = run_json(
                binary,
                ["graph", "connect", "Alpha Corp", "Epsilon AI", "--graph-space", "bench", "--evidence", *common],
                env,
            )
            if doc.get("source") != "graph" or doc.get("web_requests") != 0 or req_count() != before:
                raise RuntimeError(f"local connect used web: {doc}")
            if not doc.get("connected") or doc["paths"][0]["hop_count"] != 2:
                raise RuntimeError(f"unexpected local connect result: {doc}")
            return wall, len(raw.encode("utf-8"))

        connect_row = measure(graph_connect_local, args.rounds)
        connect_row.update({"http_requests_per_call": 0, "hops": 2, "output_bytes": graph_connect_local()[1]})

        checks = {
            "local_graph_path_zero_http": True,
            "local_graph_connect_zero_http": True,
            "negative_evidence_replayed_without_http": True,
            "all_path_edges_have_receipts": True,
            "ingest_events_added_matches": sum(r["events_added"] for r in ingest_rows) == stats["total_events"],
            "expected_bench_graph_shape": (stats["nodes"], stats["edges"], stats["contradictions"]) == (6, 4, 0),
        }
        if not all(checks.values()):
            raise RuntimeError(f"benchmark checks failed: {checks}")

        result = {
            "schema": "triweb.graph_bench.v1",
            "captured_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "binary": {"path": binary, "sha256": sha256(Path(binary)), "version": version_proc.stdout.strip()},
            "environment": {
                "method": "deterministic loopback mock (tests/mock_server.py), isolated HOME/cache, no internet",
                "impersonation": "disabled",
                "captcha_helper": "nonexistent",
                "host": os.uname().machine if hasattr(os, "uname") else "unknown",
                "note": "Absolute milliseconds are process-spawn and host dependent; HTTP request counts and proof checks are deterministic.",
            },
            "ingest": {"queries": ingest_rows, "stats": stats},
            "cases": {
                "graph_path_multihop": path_row,
                "flat_two_query_refetch": flat_row,
                "graph_connect_local": connect_row,
                "graph_connect_negative_cached": neg_graph_row,
                "flat_negative_refetch": neg_flat_row,
            },
            "comparisons": {
                "path_speedup_flat_over_graph": round(flat_row["median_ms"] / path_row["median_ms"], 3) if path_row["median_ms"] else None,
                "negative_speedup_flat_over_graph": round(neg_flat_row["median_ms"] / neg_graph_row["median_ms"], 3) if neg_graph_row["median_ms"] else None,
                "path_http_requests_saved_per_call": flat_row["http_requests_per_call"] - path_row["http_requests_per_call"],
                "negative_http_requests_saved_per_call": neg_flat_row["http_requests_per_call"] - neg_graph_row["http_requests_per_call"],
            },
            "checks": checks,
        }
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")

        print(f"graph bench: {result['binary']['version']} (sha256 {result['binary']['sha256'][:12]}…)")
        print(f"ingest: {stats['queries']} queries, {stats['nodes']} nodes, {stats['edges']} edges, "
              f"{stats['relation_observations']} observations, {stats['sources']} sources")
        print(f"graph path (2 hops):      median {path_row['median_ms']} ms, p95 {path_row['p95_ms']} ms, "
              f"{path_row['http_requests_per_call']} HTTP/call, {path_row['output_bytes']} B")
        print(f"flat 2-query refetch:     median {flat_row['median_ms']} ms, p95 {flat_row['p95_ms']} ms, "
              f"{flat_row['http_requests_per_call']} HTTP/call, {flat_row['output_bytes']} B")
        print(f"graph connect (local):    median {connect_row['median_ms']} ms, p95 {connect_row['p95_ms']} ms, 0 HTTP/call")
        print(f"graph negative (cached):  median {neg_graph_row['median_ms']} ms, p95 {neg_graph_row['p95_ms']} ms, 0 HTTP/call")
        print(f"flat negative refetch:    median {neg_flat_row['median_ms']} ms, p95 {neg_flat_row['p95_ms']} ms, 1 HTTP/call")
        print(f"speedups: path x{result['comparisons']['path_speedup_flat_over_graph']}, "
              f"negative x{result['comparisons']['negative_speedup_flat_over_graph']}")
        print(f"checks: {json.dumps(checks, sort_keys=True)}")
        print(f"wrote {out}")
        return 0
    finally:
        srv.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
