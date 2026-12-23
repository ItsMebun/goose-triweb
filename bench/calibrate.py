#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Confidence calibration for triweb against a deterministic known-answer dataset.

The script starts a local HTTP mock server sourced from
bench/calibration_dataset.json, invokes the compiled triweb binary against it
for several backend configurations, labels each returned result by expected
URL/host membership, and fits a monotonic raw-confidence -> correctness
mapping (smoothed isotonic regression / PAVA, plus a compact piecewise-linear
lookup table and a Platt-scaling comparison).

No live internet calls are made: SearXNG and both DuckDuckGo endpoints are
overridden to the ephemeral loopback mock server for every invocation.

Usage:
  python3 bench/calibrate.py --json-out bench/calibration.json
  TRIWEB=./triweb python3 bench/calibrate.py
  python3 bench/calibrate.py --self-test
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_DATASET = HERE / "calibration_dataset.json"
DEFAULT_JSON_OUT = HERE / "calibration.json"

SCHEMA = "triweb.calibration.v1"
DATASET_SCHEMA = "triweb.calibration.dataset.v1"
VQD = "4-1234567890-calibration"
SEED = 20261222

# 9 knots: fixed grid suitable for embedding directly in triweb.goose.
LOOKUP_KNOT_X = [0.0, 0.25, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]

# Smoothed isotonic regression prior (Beta(1, 1) / Laplace pseudo-counts).
ISOTONIC_ALPHA = 1.0
ISOTONIC_BETA = 1.0

# Recommended label cutoffs are expressed on calibrated probability:
#   low < 0.50 <= medium < 0.75 <= high
PROB_MEDIUM = 0.50
PROB_HIGH = 0.75

CONFIGS = {
    # One backend, multiple search-engine families inside SearXNG JSON.
    "searxng": {"backends": "searxng"},
    # One backend, one engine/family (DuckDuckGo HTML).
    "ddg_html": {"backends": "ddg_html"},
    # Three local backends merged: searxng + ddg_html + ddg_lite.
    "all": {"backends": "all"},
}


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


# ---------------------------------------------------------------------------
# Dataset / URL matching helpers
# ---------------------------------------------------------------------------

def clean_query(q: str) -> str:
    q = q.split(" site:", 1)[0]
    return " ".join(tok for tok in q.split() if not tok.startswith("__")).strip()


def normalize_host(host: str) -> str:
    host = (host or "").strip().lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def normalize_url(url: str) -> str:
    """Compare canonical host+path, ignoring scheme, www, query and trailing slash."""
    parts = urllib.parse.urlsplit(url or "")
    host = normalize_host(parts.hostname or "")
    path = urllib.parse.unquote(parts.path or "")
    path = path.rstrip("/")
    if not path:
        path = ""
    return host + path


def result_matches_urls(result: dict, acceptable_urls: list[str]) -> bool:
    targets = {normalize_url(u) for u in acceptable_urls}
    candidates = [result.get("url") or ""]
    prov = result.get("provenance") or {}
    if prov.get("canonical_url"):
        candidates.append(prov["canonical_url"])
    return any(normalize_url(u) in targets for u in candidates)


def result_matches_hosts(result: dict, acceptable_hosts: list[str]) -> bool:
    if not acceptable_hosts:
        return False
    hosts = {normalize_host(h) for h in acceptable_hosts}
    prov = result.get("provenance") or {}
    cand = {normalize_host(urllib.parse.urlsplit(result.get("url") or "").hostname or ""),
            normalize_host(prov.get("host") or "")}
    for h in cand:
        if h in hosts or any(h.endswith("." + x) for x in hosts):
            return True
    return False


def result_is_correct(result: dict, item: dict) -> bool:
    if result_matches_urls(result, item.get("acceptable_urls") or []):
        return True
    return result_matches_hosts(result, item.get("acceptable_hosts") or [])


def result_is_expected_top(result: dict, item: dict) -> bool:
    if result_matches_urls(result, item.get("expected_top_urls") or []):
        return True
    return result_matches_hosts(result, item.get("expected_top_hosts") or [])


def validate_dataset(ds: dict) -> list[str]:
    problems: list[str] = []
    if ds.get("schema") != DATASET_SCHEMA:
        problems.append(f"unexpected schema: {ds.get('schema')!r}")
    queries = ds.get("queries")
    if not isinstance(queries, list) or not queries:
        return problems + ["queries must be a non-empty list"]
    seen_ids = set()
    seen_queries = set()
    for i, item in enumerate(queries):
        qid = item.get("id")
        query = item.get("query")
        if not qid or qid in seen_ids:
            problems.append(f"query[{i}] missing or duplicate id: {qid!r}")
        seen_ids.add(qid)
        if not query or query in seen_queries:
            problems.append(f"query[{i}] missing or duplicate query text: {query!r}")
        seen_queries.add(query)
        acceptable = item.get("acceptable_urls") or []
        if not acceptable:
            problems.append(f"{qid}: acceptable_urls is empty")
        expected = item.get("expected_top_urls") or []
        if not expected and not (item.get("expected_top_hosts") or []):
            problems.append(f"{qid}: expected top URL/host is empty")
        acc_norm = {normalize_url(u) for u in acceptable}
        for u in expected:
            if normalize_url(u) not in acc_norm:
                problems.append(f"{qid}: expected top URL not in acceptable_urls: {u}")
        results = ((item.get("fixture") or {}).get("results")) or []
        if len(results) < 2:
            problems.append(f"{qid}: fixture needs at least 2 results")
            continue
        labels = []
        for r in results:
            if not r.get("url") or not r.get("title"):
                problems.append(f"{qid}: fixture result missing title/url")
                continue
            labels.append(normalize_url(r["url"]) in acc_norm)
        if not any(labels):
            problems.append(f"{qid}: no fixture result is labeled correct")
        if all(labels):
            problems.append(f"{qid}: no fixture result is a distractor")
    return problems


# ---------------------------------------------------------------------------
# Deterministic local mock server sourced from the dataset
# ---------------------------------------------------------------------------

class MockState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests = Counter()
        self.missing: list[str] = []

    def record(self, kind: str, q: str) -> None:
        with self.lock:
            self.requests[kind] += 1

    def record_missing(self, q: str) -> None:
        with self.lock:
            self.missing.append(q)


class CalibrationHandler(BaseHTTPRequestHandler):
    server_version = "triweb-calibration-mock/1.0"

    def log_message(self, fmt: str, *args) -> None:
        return

    @property
    def state(self) -> MockState:
        return self.server.state  # type: ignore[attr-defined]

    def fixtures_for(self, q: str) -> list[dict]:
        fidx = self.server.fixtures  # type: ignore[attr-defined]
        cq = clean_query(q)
        fx = fidx.get(cq)
        if fx is None:
            for k, v in fidx.items():
                if k.lower() == cq.lower():
                    fx = v
                    break
        if fx is None:
            self.state.record_missing(cq)
            return []
        return fx

    def _send(self, status: int, body: str | bytes,
              ctype: str = "text/html; charset=utf-8",
              extra_headers: list[tuple[str, str]] | None = None) -> None:
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra_headers or []):
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(data)
        except BrokenPipeError:
            pass

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        if path == "/healthz":
            self._send(200, "OK", "text/plain")
            return
        if path == "/vqd":
            self.state.record("vqd", (qs.get("q") or [""])[0])
            self._send(200, "<!doctype html><html><body><script>vqd=\"" + VQD +
                       "\";</script></body></html>",
                       extra_headers=[("Set-Cookie", "tw_session=ok; Path=/; HttpOnly")])
            return
        if path == "/lite" or path == "/lite/":
            self._handle_lite(qs)
            return
        if path == "/search":
            self._handle_searx(qs)
            return
        self._send(404, "not found", "text/plain")

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8", "replace")
        form = urllib.parse.parse_qs(raw)
        if parsed.path == "/html" or parsed.path == "/html/":
            self._handle_html(form)
            return
        self._send(404, "not found", "text/plain")

    def _handle_searx(self, qs: dict[str, list[str]]) -> None:
        q = (qs.get("q") or [""])[0]
        self.state.record("searxng", q)
        fx = self.fixtures_for(q)
        out = []
        for r in fx:
            engines = r.get("engines") or ["duckduckgo"]
            item = {
                "title": r["title"],
                "url": r["url"],
                "content": r.get("content", ""),
                "engine": engines[0],
                "engines": engines,
                "score": 1.0,
                "publishedDate": r.get("publishedDate"),
            }
            out.append(item)
        self._send(200, json.dumps({"query": q, "results": out}), "application/json")

    def _html_page(self, q: str) -> str:
        fx = self.fixtures_for(q)
        parts = ["<!doctype html><html><body>"]
        for i, r in enumerate(fx):
            url = r["url"]
            if i == 0:
                target = url + ("&" if "?" in url else "?") + "utm_source=mock&utm_medium=test"
                href = "//duckduckgo.com/l/?uddg=" + urllib.parse.quote_plus(target) + "&rut=abc123"
            else:
                href = url
            title = html.escape(r["title"], quote=True)
            if i == 0:
                title = "<b>" + title + "</b>"
            snippet = html.escape(r.get("content", ""), quote=True) + " &amp; more"
            parts.append(
                f'<div class="result"><h2 class="result__title">'
                f'<a rel="nofollow" class="result__a" href="{html.escape(href, quote=True)}">{title}</a>'
                f'</h2><a class="result__snippet" href="{html.escape(href, quote=True)}">{snippet}</a></div>'
            )
        parts.append("</body></html>")
        return "".join(parts)

    def _handle_html(self, form: dict[str, list[str]]) -> None:
        q = (form.get("q") or [""])[0]
        vqd = (form.get("vqd") or [""])[0]
        cookie = self.headers.get("Cookie", "")
        origin = self.headers.get("Origin", "")
        referer = self.headers.get("Referer", "")
        self.state.record("ddg_html", q)
        if vqd != VQD:
            self._send(400, "missing or invalid vqd", "text/plain")
            return
        if ("tw_session=ok" not in cookie or origin != "https://html.duckduckgo.com"
                or referer != "https://html.duckduckgo.com/"):
            self._send(403, "missing session cookie or inconsistent browser origin", "text/plain")
            return
        self._send(200, self._html_page(q))

    def _lite_page(self, q: str) -> str:
        fx = self.fixtures_for(q)
        parts = ["<!doctype html><html><body><table>"]
        for i, r in enumerate(fx):
            url = r["url"]
            href = ("//duckduckgo.com/l/?uddg=" + urllib.parse.quote_plus(url + "?utm_medium=mock")
                    + "&rut=xyz") if i == 0 else url
            title = html.escape(r["title"], quote=True)
            snip = html.escape(r.get("content", ""), quote=True)
            parts.append(
                f"<tr><td>{i + 1}.</td><td><a rel=\"nofollow\" href=\"{html.escape(href, quote=True)}\" "
                f"class='result-link'>{title}</a></td></tr>"
                f"<tr><td>&nbsp;</td><td class='result-snippet'>{snip}</td></tr>"
            )
        parts.append("</table></body></html>")
        return "".join(parts)

    def _handle_lite(self, qs: dict[str, list[str]]) -> None:
        q = (qs.get("q") or [""])[0]
        self.state.record("ddg_lite", q)
        self._send(200, self._lite_page(q))


def start_mock_server(fixture_map: dict[str, list[dict]]) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), CalibrationHandler)
    srv.fixtures = fixture_map  # type: ignore[attr-defined]
    srv.state = MockState()  # type: ignore[attr-defined]
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    t.start()
    return srv


def stop_mock_server(srv: ThreadingHTTPServer) -> None:
    srv.shutdown()
    srv.server_close()


# ---------------------------------------------------------------------------
# Running triweb and extracting per-result rows
# ---------------------------------------------------------------------------

def run_triweb(binary: str, query: str, config: str, base_url: str,
               top: int = 10, timeout: float = 15.0) -> dict:
    env = os.environ.copy()
    # Force every backend endpoint to the local mock. No live endpoints remain.
    env.update({
        "TRIWEB_DDG_VQD_URL": base_url + "/vqd",
        "TRIWEB_DDG_HTML_URL": base_url + "/html/",
        "TRIWEB_DDG_LITE_URL": base_url + "/lite/",
        "NO_PROXY": "127.0.0.1,localhost",
        "no_proxy": "127.0.0.1,localhost",
    })
    env.pop("TRIWEB_PROXY", None)
    backends = CONFIGS[config]["backends"]
    args = [
        binary, "query", "--query", query, "--top", str(top),
        "--backends", backends, "--searxng-url", base_url,
        "--retries", "0", "--mode", "balanced",
    ]
    proc = subprocess.run(args, env=env, capture_output=True, text=True, timeout=timeout)
    try:
        doc = json.loads(proc.stdout)
    except Exception:
        raise RuntimeError(
            f"triweb did not emit JSON for query={query!r} config={config}: "
            f"exit={proc.returncode} stderr={proc.stderr[:300]!r} stdout={proc.stdout[:300]!r}"
        )
    if proc.returncode != 0 or not doc.get("ok"):
        raise RuntimeError(
            f"triweb query failed for query={query!r} config={config}: "
            f"exit={proc.returncode} doc={json.dumps(doc)[:500]}"
        )
    return doc


def snapshot_binary(src: str) -> tuple[str, str]:
    """Copy the binary to a private temp dir under bench/ to avoid concurrent rebuild races."""
    last_err = None
    for _ in range(6):
        tmpdir = tempfile.mkdtemp(prefix=".triweb-snapshot-", dir=str(HERE))
        dst = os.path.join(tmpdir, "triweb")
        try:
            shutil.copy2(src, dst)
            os.chmod(dst, 0o700)
            p = subprocess.run([dst, "version"], capture_output=True, text=True, timeout=5)
            if p.returncode == 0:
                return tmpdir, dst
            last_err = f"snapshot version exit {p.returncode}: {p.stderr[:200]}"
        except OSError as exc:
            last_err = str(exc)
        shutil.rmtree(tmpdir, ignore_errors=True)
        time.sleep(0.4)
    raise SystemExit(f"could not snapshot triweb binary {src}: {last_err}")


def binary_info(binary: str) -> tuple[str, str]:
    p = subprocess.run([binary, "version"], capture_output=True, text=True, timeout=10)
    version = (p.stdout or p.stderr).strip()
    if p.returncode != 0:
        version = f"version command failed (exit {p.returncode}): {version}"
    path = Path(binary)
    digest = ""
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        digest = h.hexdigest()
    except OSError:
        pass
    return version, digest


def raw_confidence_of(result: dict) -> float:
    """Return the uncalibrated heuristic confidence.

    triweb 1.2 exposes it as confidence_raw while confidence is calibrated.
    Older binaries (used to fit the original table) only had confidence, which
    was the same raw heuristic score at that time.
    """
    if isinstance(result.get("confidence_raw"), (int, float)):
        return float(result["confidence_raw"])
    return float(result.get("confidence", 0.0))


def raw_label_of(raw: float) -> str:
    """Original label rule on raw heuristic confidence (before calibration)."""
    if raw >= 0.75:
        return "high"
    if raw >= 0.50:
        return "medium"
    return "low"


def extract_row(meta: dict, config: str, result: dict) -> dict:
    prov = result.get("provenance") or {}
    comp = result.get("components") or {}
    raw_conf = raw_confidence_of(result)
    return {
        "query_id": meta.get("id"),
        "query": meta.get("query"),
        "category": meta.get("category"),
        "difficulty": meta.get("difficulty"),
        "config": config,
        "rank": int(result.get("rank", 0)),
        "url": result.get("url"),
        "canonical_url": prov.get("canonical_url"),
        "host": prov.get("host"),
        "correct": bool(result_is_correct(result, meta)),
        "raw_confidence": raw_conf,
        "raw_label": raw_label_of(raw_conf),
        "score": float(result.get("score", 0.0)),
        "corroborated": bool(result.get("corroborated", False)),
        "family_count": int(prov.get("family_count", 0)),
        "backend_count": int(prov.get("backend_count", 0)),
        "engine_count": len(result.get("engines") or []),
        "source_families": list(result.get("source_families") or []),
        "evidence_count": len(prov.get("evidence") or []),
        "anchor_missing": bool(comp.get("anchor_missing", False)),
        "components": {
            "rank_signal": comp.get("rank_signal"),
            "coverage": comp.get("coverage"),
            "title_coverage": comp.get("title_coverage"),
            "corroboration": comp.get("corroboration"),
            "freshness": comp.get("freshness"),
            "freshness_known": comp.get("freshness_known"),
            "source_prior": comp.get("source_prior"),
            "anchor_missing": comp.get("anchor_missing"),
        },
    }


def collect_rows(binary: str, dataset: dict) -> tuple[list[dict], list[dict], dict]:
    fixture_map = {q["query"]: q["fixture"]["results"] for q in dataset["queries"]}
    srv = start_mock_server(fixture_map)
    port = srv.server_address[1]
    base_url = f"http://127.0.0.1:{port}"
    rows: list[dict] = []
    top_checks: list[dict] = []
    run_stats = {"queries": 0, "invocations": 0, "returned_results": 0, "empty_runs": 0}
    try:
        for item in dataset["queries"]:
            for config in CONFIGS:
                doc = run_triweb(binary, item["query"], config, base_url)
                run_stats["queries"] += 1
                run_stats["invocations"] += 1
                results = doc.get("results") or []
                run_stats["returned_results"] += len(results)
                if not results:
                    run_stats["empty_runs"] += 1
                # Guard against accidental live fallback: all backends must be local ones.
                used = (doc.get("triangulation") or {}).get("backends_used") or []
                expected_used = {
                    "searxng": {"searxng"},
                    "ddg_html": {"ddg_html"},
                    "all": {"searxng", "ddg_html", "ddg_lite"},
                }[config]
                if not expected_used.issubset(set(used)):
                    raise RuntimeError(
                        f"unexpected backends_used={used} for config={config} query={item['query']!r}"
                    )
                for result in results:
                    rows.append(extract_row(item, config, result))
                top_ok_expected = bool(results and result_is_expected_top(results[0], item))
                top_ok_correct = bool(results and result_is_correct(results[0], item))
                top_checks.append({
                    "query_id": item["id"], "config": config,
                    "top1_expected": top_ok_expected,
                    "top1_correct": top_ok_correct,
                    "returned": len(results),
                })
        state: MockState = srv.state  # type: ignore[attr-defined]
        requests = dict(state.requests)
        missing = list(state.missing)
    finally:
        stop_mock_server(srv)
    if missing:
        raise RuntimeError(f"mock server received queries missing from dataset: {sorted(set(missing))[:5]}")
    if run_stats["invocations"] == 0:
        raise RuntimeError("no triweb invocations were performed")
    server_summary = {
        "kind": "local deterministic HTTP mock bound to ephemeral loopback port",
        "requests_by_backend": requests,
        "missing_queries": 0,
        "live_internet_used": False,
    }
    return rows, top_checks, {"run_stats": run_stats, "server": server_summary}


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def round_opt(x, nd: int = 4):
    if x is None:
        return None
    return round(float(x), nd)


def calibration_metrics(rows: list[dict], probs: list[float], n_bins: int = 10) -> dict:
    n = len(rows)
    if n == 0:
        raise ValueError("no rows")
    ys = [1.0 if r["correct"] else 0.0 for r in rows]
    ps = [clamp(float(p)) for p in probs]
    brier = sum((p - y) ** 2 for p, y in zip(ps, ys)) / n
    eps = 1e-6
    log_loss = sum(-(y * math.log(max(eps, min(1 - eps, p))) +
                     (1 - y) * math.log(max(eps, min(1 - eps, 1 - p))))
                   for p, y in zip(ps, ys)) / n
    bins = []
    ece = 0.0
    mce = 0.0
    for i in range(n_bins):
        lo = i / n_bins
        hi = (i + 1) / n_bins
        if i == n_bins - 1:
            idx = [k for k, p in enumerate(ps) if lo <= p <= hi]
        else:
            idx = [k for k, p in enumerate(ps) if lo <= p < hi]
        cnt = len(idx)
        if cnt:
            mp = sum(ps[k] for k in idx) / cnt
            my = sum(ys[k] for k in idx) / cnt
            gap = abs(mp - my)
            ece += (cnt / n) * gap
            mce = max(mce, gap)
            bins.append({
                "range": [round(lo, 2), round(hi, 2)],
                "count": cnt,
                "mean_prediction": round_opt(mp),
                "empirical_accuracy": round_opt(my),
                "abs_gap": round_opt(gap),
            })
        else:
            bins.append({
                "range": [round(lo, 2), round(hi, 2)],
                "count": 0,
                "mean_prediction": None,
                "empirical_accuracy": None,
                "abs_gap": None,
            })
    base_rate = sum(ys) / n
    base_brier = sum((base_rate - y) ** 2 for y in ys) / n
    acc_at_half = sum(1 for p, y in zip(ps, ys) if (p >= 0.5) == (y >= 0.5)) / n
    return {
        "count": n,
        "positives": int(sum(ys)),
        "base_rate": round_opt(base_rate),
        "mean_prediction": round_opt(sum(ps) / n),
        "brier": round(float(brier), 5),
        "brier_baseline_base_rate": round(float(base_brier), 5),
        "ece": round(float(ece), 5),
        "ece_bins": n_bins,
        "ece_populated_bins": sum(1 for b in bins if b["count"] > 0),
        "mce": round(float(mce), 5),
        "log_loss": round(float(log_loss), 5),
        "accuracy_at_0.5": round(float(acc_at_half), 5),
        "bins": bins,
    }


def label_metrics(rows: list[dict], labels: list[str],
                  calibrated_probs: list[float] | None = None) -> dict:
    n = len(rows)
    out = {}
    for lab in ("low", "medium", "high"):
        idx = [i for i, x in enumerate(labels) if x == lab]
        cnt = len(idx)
        correct = sum(1 for i in idx if rows[i]["correct"])
        out[lab] = {
            "count": cnt,
            "coverage": round_opt(cnt / n if n else 0.0),
            "correct": correct,
            "precision": round_opt(correct / cnt) if cnt else None,
            "mean_raw_confidence": round_opt(
                sum(rows[i]["raw_confidence"] for i in idx) / cnt) if cnt else None,
            "mean_calibrated_probability": round_opt(
                sum(calibrated_probs[i] for i in idx) / cnt) if (cnt and calibrated_probs) else None,
        }
    out["overall"] = {
        "count": n,
        "correct": sum(1 for r in rows if r["correct"]),
        "accuracy": round_opt(sum(1 for r in rows if r["correct"]) / n if n else 0.0),
    }
    return out


def percentile(xs: list[float], q: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    idx = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return s[idx]


def group_diagnostics(rows: list[dict], key: str, probs: list[float]) -> dict:
    groups: dict[str, list[int]] = defaultdict(list)
    for i, r in enumerate(rows):
        v = r.get(key)
        if isinstance(v, bool):
            k = "true" if v else "false"
        elif isinstance(v, list):
            k = ",".join(str(x) for x in v)
        else:
            k = str(v)
        groups[k].append(i)
    out = {}
    for k in sorted(groups, key=lambda s: (len(s), s)):
        idx = groups[k]
        cnt = len(idx)
        out[k] = {
            "count": cnt,
            "correct": sum(1 for i in idx if rows[i]["correct"]),
            "accuracy": round_opt(sum(1 for i in idx if rows[i]["correct"]) / cnt),
            "mean_raw_confidence": round_opt(sum(rows[i]["raw_confidence"] for i in idx) / cnt),
            "mean_calibrated_probability": round_opt(sum(probs[i] for i in idx) / cnt),
        }
    return out


# ---------------------------------------------------------------------------
# Isotonic regression (PAVA), compact lookup table, Platt scaling
# ---------------------------------------------------------------------------

def _pava_merge(blocks: list[dict]) -> list[dict]:
    """Merge adjacent blocks while they violate nondecreasing mean."""
    out: list[dict] = []
    for b in blocks:
        out.append(dict(b))
        while len(out) >= 2:
            prev = out[-2]
            cur = out[-1]
            if prev["sum_y"] / prev["n"] <= cur["sum_y"] / cur["n"] + 1e-15:
                break
            out.pop()
            out.pop()
            out.append({
                "xmin": prev["xmin"],
                "xmax": cur["xmax"],
                "sum_y": prev["sum_y"] + cur["sum_y"],
                "n": prev["n"] + cur["n"],
            })
    return out


def fit_isotonic(rows: list[dict], alpha: float = ISOTONIC_ALPHA,
                 beta: float = ISOTONIC_BETA) -> dict:
    """Smoothed PAVA monotone mapping raw_confidence -> probability of correct.

    Steps:
      1. Pool adjacent violators on raw binary outcomes sorted by raw confidence.
      2. Apply a Beta(alpha, beta) posterior mean to each pooled block.
      3. Re-pool smoothed blocks with weights (n + alpha + beta) to guarantee
         monotonicity. This avoids 0/1 estimates on small blocks.
    """
    pts = sorted(((float(r["raw_confidence"]), 1.0 if r["correct"] else 0.0) for r in rows),
                 key=lambda t: t[0])
    if not pts:
        raise ValueError("fit_isotonic requires at least one row")
    # Aggregate identical raw confidence values (valid, weighted isotonic).
    agg: dict[float, list[float]] = {}
    for x, y in pts:
        key = round(x, 6)
        entry = agg.setdefault(key, [0.0, 0.0])
        entry[0] += y
        entry[1] += 1.0
    blocks = [{"xmin": x, "xmax": x, "sum_y": v[0], "n": v[1]}
              for x, v in sorted(agg.items())]
    blocks = _pava_merge(blocks)
    smoothed = [{"xmin": b["xmin"], "xmax": b["xmax"],
                 "sum_y": b["sum_y"] + alpha, "n": b["n"] + alpha + beta}
                for b in blocks]
    smoothed = _pava_merge(smoothed)
    out_blocks = []
    for b in smoothed:
        out_blocks.append({
            "xmin": b["xmin"],
            "xmax": b["xmax"],
            "p": clamp(b["sum_y"] / b["n"]),
        })
    return {
        "method": "smoothed_isotonic_pava",
        "prior": {"alpha": alpha, "beta": beta, "pseudo_observations_per_block": alpha + beta},
        "n": len(pts),
        "blocks": out_blocks,
    }


def predict_isotonic(model: dict, x: float) -> float:
    x = clamp(float(x))
    blocks = model["blocks"]
    if x <= blocks[0]["xmin"]:
        return blocks[0]["p"]
    if x >= blocks[-1]["xmax"]:
        return blocks[-1]["p"]
    for i, b in enumerate(blocks):
        if b["xmin"] <= x <= b["xmax"]:
            return b["p"]
        if i + 1 < len(blocks) and b["xmax"] < x < blocks[i + 1]["xmin"]:
            x0, y0 = b["xmax"], b["p"]
            x1, y1 = blocks[i + 1]["xmin"], blocks[i + 1]["p"]
            if x1 <= x0:
                return y1
            t = (x - x0) / (x1 - x0)
            return clamp(y0 + t * (y1 - y0))
    return blocks[-1]["p"]


def make_lookup_table(model: dict, knot_x: list[float] | None = None,
                      max_knots: int = 9) -> dict:
    """Compact monotone piecewise-linear table (<=9 knots by default).

    With no fixed grid, candidate x values are the isotonic block boundaries
    plus 0 and 1; interior points are greedily removed while their piecewise
    linear reconstruction error is smallest.
    """
    if knot_x:
        xs = [round(float(x), 4) for x in knot_x]
        ys = [predict_isotonic(model, x) for x in xs]
    else:
        blocks = model["blocks"]
        cand = {0.0, 1.0}
        for b in blocks:
            cand.add(round(b["xmin"], 6))
            cand.add(round(b["xmax"], 6))
        pts = [(x, predict_isotonic(model, x)) for x in sorted(cand)]
        while len(pts) > max_knots:
            best_i = 1
            best_err = None
            for i in range(1, len(pts) - 1):
                x0, y0 = pts[i - 1]
                x1, y1 = pts[i + 1]
                xi, yi = pts[i]
                interp = y0 + (y1 - y0) * ((xi - x0) / (x1 - x0) if x1 > x0 else 0.0)
                err = abs(yi - interp)
                if best_err is None or err < best_err - 1e-15:
                    best_err = err
                    best_i = i
            pts.pop(best_i)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
    # Rounded x/y values must remain strictly ordered and monotone for embedding.
    clean: list[tuple[float, float]] = []
    for x, y in zip(xs, ys):
        xr = round(x, 4)
        yr = clamp(y, 0.0, 1.0)
        if clean and xr <= clean[-1][0]:
            continue
        if clean:
            yr = max(yr, clean[-1][1])
        clean.append((xr, round(yr, 4)))
    # Ensure endpoints 0 and 1 exist so raw-confidence lookup is defined everywhere.
    if not clean or clean[0][0] > 0.0:
        first_y = clean[0][1] if clean else predict_isotonic(model, 0.0)
        clean.insert(0, (0.0, round(first_y, 4)))
    if clean[-1][0] < 1.0:
        clean.append((1.0, clean[-1][1]))
    # If rounding created too many points, keep endpoints and thin evenly.
    if len(clean) > max_knots:
        idxs = [round(i * (len(clean) - 1) / (max_knots - 1)) for i in range(max_knots)]
        idxs = sorted(set(idxs))
        clean = [clean[i] for i in idxs]
    return {
        "method": "piecewise_linear",
        "knots": [{"raw": x, "calibrated": y} for x, y in clean],
    }


def lookup_arrays(table: dict) -> tuple[list[float], list[float]]:
    return ([float(k["raw"]) for k in table["knots"]],
            [float(k["calibrated"]) for k in table["knots"]])


def predict_lookup(table: dict, x: float) -> float:
    xs, ys = lookup_arrays(table)
    x = clamp(float(x))
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    for i in range(len(xs) - 1):
        if xs[i] <= x <= xs[i + 1]:
            dx = xs[i + 1] - xs[i]
            if dx <= 0:
                return ys[i + 1]
            t = (x - xs[i]) / dx
            return clamp(ys[i] + t * (ys[i + 1] - ys[i]))
    return ys[-1]


def invert_lookup(table: dict, p: float) -> float | None:
    """Smallest raw confidence whose lookup value is >= p (None if unreachable)."""
    xs, ys = lookup_arrays(table)
    if p <= ys[0]:
        return 0.0
    if p > ys[-1] + 1e-12:
        return None
    for i in range(len(xs) - 1):
        y0, y1 = ys[i], ys[i + 1]
        if y0 <= p <= y1:
            if abs(y1 - y0) < 1e-12:
                if y0 >= p:
                    return round(xs[i], 4)
                continue
            t = (p - y0) / (y1 - y0)
            return round(xs[i] + t * (xs[i + 1] - xs[i]), 4)
    return round(xs[-1], 4)


def _sigmoid(z: float) -> float:
    if z >= 0:
        ez = math.exp(-min(z, 700.0))
        return 1.0 / (1.0 + ez)
    ez = math.exp(max(z, -700.0))
    return ez / (1.0 + ez)


def fit_platt(rows: list[dict], l2: float = 1e-3) -> dict:
    """Logistic calibration p = sigmoid(a * raw + b) by Newton/IRLS."""
    xs = [float(r["raw_confidence"]) for r in rows]
    ys = [1.0 if r["correct"] else 0.0 for r in rows]
    if not xs:
        raise ValueError("fit_platt requires at least one row")
    mean_y = sum(ys) / len(ys)
    base = clamp(mean_y, 1e-4, 1 - 1e-4)
    a = 0.0
    b = math.log(base / (1 - base))

    def loss(a0: float, b0: float) -> float:
        total = 0.5 * l2 * a0 * a0
        for x, y in zip(xs, ys):
            p = clamp(_sigmoid(a0 * x + b0), 1e-12, 1 - 1e-12)
            total += -(y * math.log(p) + (1 - y) * math.log(1 - p))
        return total

    old_loss = loss(a, b)
    for _ in range(100):
        ga = gb = haa = hab = hbb = 0.0
        for x, y in zip(xs, ys):
            p = _sigmoid(a * x + b)
            w = max(p * (1 - p), 1e-9)
            ga += (p - y) * x
            gb += (p - y)
            haa += w * x * x
            hab += w * x
            hbb += w
        ga += l2 * a
        haa += l2
        det = haa * hbb - hab * hab
        if abs(det) < 1e-12:
            break
        da = (hbb * ga - hab * gb) / det
        db = (-hab * ga + haa * gb) / det
        if max(abs(da), abs(db)) < 1e-10:
            break
        step = 1.0
        accepted = False
        for _ls in range(30):
            na = a - step * da
            nb = b - step * db
            nl = loss(na, nb)
            if nl <= old_loss + 1e-12:
                a, b = na, nb
                old_loss = nl
                accepted = True
                break
            step *= 0.5
        if not accepted:
            break
        if step * max(abs(da), abs(db)) < 1e-8:
            break

    if a < 0:
        a = 0.0
        b = math.log(base / (1 - base))
    return {"method": "platt_scaling", "a": round(a, 6), "b": round(b, 6),
            "l2_on_slope": l2}


def predict_platt(model: dict, x: float) -> float:
    return clamp(_sigmoid(float(model["a"]) * float(x) + float(model["b"])))


def calibrate_label(probability: float, medium: float = PROB_MEDIUM,
                    high: float = PROB_HIGH) -> str:
    if probability >= high:
        return "high"
    if probability >= medium:
        return "medium"
    return "low"


# ---------------------------------------------------------------------------
# Cross-validation
# ---------------------------------------------------------------------------

def cross_validate(rows: list[dict], folds: int = 5) -> dict:
    qids = sorted({r["query_id"] for r in rows})
    rng = random.Random(SEED)
    rng.shuffle(qids)
    if len(qids) < folds:
        raise ValueError("not enough query groups for cross-validation")
    fold_of = {qid: i % folds for i, qid in enumerate(qids)}
    n = len(rows)
    oof = {
        "isotonic_full": [None] * n,
        "lookup_table": [None] * n,
        "platt": [None] * n,
    }
    fold_info = []
    for k in range(folds):
        train = [r for r in rows if fold_of[r["query_id"]] != k]
        test_idx = [i for i, r in enumerate(rows) if fold_of[r["query_id"]] == k]
        if not train or not test_idx:
            raise RuntimeError("empty CV fold")
        iso = fit_isotonic(train)
        table = make_lookup_table(iso)
        platt = fit_platt(train)
        for i in test_idx:
            x = rows[i]["raw_confidence"]
            oof["isotonic_full"][i] = predict_isotonic(iso, x)
            oof["lookup_table"][i] = predict_lookup(table, x)
            oof["platt"][i] = predict_platt(platt, x)
        fold_info.append({
            "fold": k,
            "train_rows": len(train),
            "test_rows": len(test_idx),
            "test_queries": len({rows[i]["query_id"] for i in test_idx}),
        })
    raw_probs = [r["raw_confidence"] for r in rows]
    metrics = {
        "scheme": f"{folds}-fold grouped by query_id (seed {SEED}); folds shuffle whole queries so configs of the same query never split across train/test",
        "folds": fold_info,
        "raw": calibration_metrics(rows, raw_probs),
        "isotonic_full": calibration_metrics(rows, oof["isotonic_full"]),
        "lookup_table": calibration_metrics(rows, oof["lookup_table"]),
        "platt": calibration_metrics(rows, oof["platt"]),
    }
    return {"metrics": metrics, "oof_probs": oof, "raw_probs": raw_probs}


# ---------------------------------------------------------------------------
# Self-test
# ---------------------------------------------------------------------------

def self_test() -> int:
    # PAVA pooling behavior.
    blocks = [{"xmin": 0.2, "xmax": 0.2, "sum_y": 0.0, "n": 1.0},
              {"xmin": 0.4, "xmax": 0.4, "sum_y": 1.0, "n": 1.0},
              {"xmin": 0.6, "xmax": 0.6, "sum_y": 0.0, "n": 1.0}]
    merged = _pava_merge(blocks)
    assert len(merged) == 2 and abs(merged[1]["sum_y"] / merged[1]["n"] - 0.5) < 1e-12

    # Synthetic rows: correctness should increase with raw confidence.
    rows = []
    for i in range(100):
        x = i / 100.0
        rows.append({"query_id": f"q{i % 20}", "raw_confidence": x,
                     "correct": (i % 10) < (2 + 7 * x)})
    model = fit_isotonic(rows)
    preds = [predict_isotonic(model, i / 20.0) for i in range(21)]
    assert all(preds[i] <= preds[i + 1] + 1e-12 for i in range(20)), "isotonic predictions not monotone"
    assert all(0.0 < p < 1.0 for p in preds), "Laplace smoothing should avoid exact 0/1"
    table = make_lookup_table(model)
    ys = [k["calibrated"] for k in table["knots"]]
    assert 2 <= len(ys) <= 9 and all(ys[i] <= ys[i + 1] for i in range(len(ys) - 1))
    xs, _ = lookup_arrays(table)
    mid = len(xs) // 2
    assert abs(predict_lookup(table, xs[mid]) - ys[mid]) < 1e-9
    assert predict_lookup(table, -1.0) == ys[0] and predict_lookup(table, 2.0) == ys[-1]
    raw_mid = invert_lookup(table, 0.5)
    assert raw_mid is None or 0.0 <= raw_mid <= 1.0

    # Metric sanity: perfect and inverted predictions.
    perfect = calibration_metrics(rows, [1.0 if r["correct"] else 0.0 for r in rows])
    assert perfect["brier"] == 0.0 and perfect["ece"] == 0.0
    const = calibration_metrics(rows, [sum(1 for r in rows if r["correct"]) / len(rows)] * len(rows))
    assert const["brier"] > 0.0 and const["ece"] >= 0.0

    # Platt fit matches a synthetic monotone logistic relationship.
    prows = []
    for i in range(200):
        x = i / 200.0
        y = random.Random(i).random() < _sigmoid(4.0 * x - 1.5)
        prows.append({"raw_confidence": x, "correct": bool(y)})
    platt = fit_platt(prows)
    assert platt["a"] > 0.0
    platt_probs = [predict_platt(platt, i / 20.0) for i in range(21)]
    assert all(platt_probs[i] <= platt_probs[i + 1] + 1e-9 for i in range(20))

    # Dataset validation and URL matcher.
    ds = json.loads(DEFAULT_DATASET.read_text(encoding="utf-8"))
    probs = validate_dataset(ds)
    assert not probs, probs[:3]
    sample = ds["queries"][0]
    assert result_matches_urls({"url": sample["expected_top_urls"][0]}, sample["acceptable_urls"])
    assert not result_matches_urls({"url": "https://unrelated.invalid/nope"}, sample["acceptable_urls"])
    print(f"self-test PASS: {len(ds['queries'])} queries, {ds['result_count']} fixture results, "
          f"{len(LOOKUP_KNOT_X)} lookup knots")
    return 0


# ---------------------------------------------------------------------------
# Main analysis / report
# ---------------------------------------------------------------------------

def build_feature_diagnostics(rows: list[dict], calibrated_probs: list[float]) -> dict:
    raw = [r["raw_confidence"] for r in rows]
    diag = {
        "raw_confidence_quantiles": {
            "min": round(min(raw), 4),
            "p25": round(percentile(raw, 0.25), 4),
            "median": round(percentile(raw, 0.5), 4),
            "p75": round(percentile(raw, 0.75), 4),
            "max": round(max(raw), 4),
        },
        "by_config": group_diagnostics(rows, "config", calibrated_probs),
        "by_craw_label": group_diagnostics(rows, "raw_label", calibrated_probs),
        "by_corroborated": group_diagnostics(rows, "corroborated", calibrated_probs),
        "by_anchor_missing": group_diagnostics(rows, "anchor_missing", calibrated_probs),
        "by_family_count": group_diagnostics(rows, "family_count", calibrated_probs),
        "by_backend_count": group_diagnostics(rows, "backend_count", calibrated_probs),
        "by_difficulty": group_diagnostics(rows, "difficulty", calibrated_probs),
        "by_category": group_diagnostics(rows, "category", calibrated_probs),
    }
    return diag


def markdown_summary(result: dict) -> str:
    m = result["metrics"]
    ds = result["dataset"]
    in_m = m["in_sample"]
    cv = m["cross_validation"]
    rec = result["recommended"]
    th = rec["thresholds"]
    lines = []
    lines.append("## triweb confidence calibration summary")
    lines.append("")
    lines.append(f"- Dataset: **{ds['query_count']} queries**, {ds['fixture_result_count']} fixture results, "
                 f"{ds['labeled_examples']} labeled returned results across {ds['query_config_runs']} query/config runs.")
    lines.append(f"- Binary: `{result['binary_version'].splitlines()[0]}`")
    lines.append(f"- Raw confidence: Brier **{in_m['raw']['brier']}**, ECE **{in_m['raw']['ece']}** "
                 f"(mean pred {in_m['raw']['mean_prediction']} vs base rate {in_m['raw']['base_rate']}).")
    lines.append(f"- Lookup table (in-sample): Brier **{in_m['lookup_table']['brier']}**, "
                 f"ECE **{in_m['lookup_table']['ece']}**. "
                 f"Out-of-fold: Brier **{cv['lookup_table']['brier']}**, ECE **{cv['lookup_table']['ece']}** "
                 f"(raw OOF Brier **{cv['raw']['brier']}**, ECE **{cv['raw']['ece']}**).")
    lines.append(f"- Platt OOF: Brier **{cv['platt']['brier']}**, ECE **{cv['platt']['ece']}**; "
                 f"full isotonic OOF: Brier **{cv['isotonic_full']['brier']}**, ECE **{cv['isotonic_full']['ece']}**.")
    lines.append("")
    lines.append("### Current label accuracy (raw confidence_label)")
    lines.append("")
    lines.append("| label | count | coverage | precision | mean raw |")
    lines.append("|---|---:|---:|---:|---:|")
    raw_labels = result["label_metrics"]["raw_labels"]
    for lab in ("low", "medium", "high"):
        row = raw_labels[lab]
        lines.append(f"| {lab} | {row['count']} | {row['coverage']} | {row['precision']} | "
                     f"{row['mean_raw_confidence']} |")
    lines.append("")
    lines.append("### Recommended label thresholds")
    lines.append("")
    lines.append(f"- Calibrated probability: medium >= **{th['calibrated_probability']['medium']}**, "
                 f"high >= **{th['calibrated_probability']['high']}** "
                 f"(low < {th['calibrated_probability']['medium']}).")
    lines.append(f"- Raw-confidence equivalents via lookup table: medium >= **{th['raw_equivalent']['medium']}**, "
                 f"high >= **{th['raw_equivalent']['high']}**.")
    rec_labels = result["label_metrics"]["recommended_labels"]
    lines.append("")
    lines.append("| calibrated label | count | coverage | precision | mean calibrated |")
    lines.append("|---|---:|---:|---:|---:|")
    for lab in ("low", "medium", "high"):
        row = rec_labels[lab]
        lines.append(f"| {lab} | {row['count']} | {row['coverage']} | {row['precision']} | "
                     f"{row['mean_calibrated_probability']} |")
    lines.append("")
    lines.append("### Recommended lookup table (raw -> calibrated probability)")
    lines.append("")
    lines.append("| raw confidence | calibrated probability |")
    lines.append("|---:|---:|")
    for knot in rec["lookup_table"]["knots"]:
        lines.append(f"| {knot['raw']:.4f} | {knot['calibrated']:.4f} |")
    lines.append("")
    lines.append(f"Reproduce: `{result['reproducibility_command']}`")
    return "\n".join(lines)


def run_calibration(args: argparse.Namespace) -> int:
    dataset_path = Path(args.dataset)
    ds = json.loads(dataset_path.read_text(encoding="utf-8"))
    problems = validate_dataset(ds)
    if problems:
        raise SystemExit("dataset validation failed:\n  " + "\n  ".join(problems[:20]))
    binary = os.environ.get("TRIWEB", str(ROOT / "triweb"))
    if not os.path.exists(binary):
        raise SystemExit(f"triweb binary not found: {binary} (set TRIWEB or run make build)")

    snap_dir, snap_bin = snapshot_binary(binary)
    try:
        version, sha256 = binary_info(snap_bin)
        log(f"collecting rows from {len(ds['queries'])} queries x {len(CONFIGS)} configs...")
        t0 = time.time()
        rows, top_checks, run_meta = collect_rows(snap_bin, ds)
        collect_seconds = time.time() - t0
        log(f"collected {len(rows)} labeled results in {collect_seconds:.2f}s")
    finally:
        shutil.rmtree(snap_dir, ignore_errors=True)

    # Fit full-data calibration.
    iso = fit_isotonic(rows)
    table = make_lookup_table(iso)
    platt = fit_platt(rows)

    raw_probs = [r["raw_confidence"] for r in rows]
    iso_probs = [predict_isotonic(iso, x) for x in raw_probs]
    table_probs = [predict_lookup(table, x) for x in raw_probs]
    platt_probs = [predict_platt(platt, x) for x in raw_probs]

    in_sample = {
        "raw": calibration_metrics(rows, raw_probs),
        "isotonic_full": calibration_metrics(rows, iso_probs),
        "lookup_table": calibration_metrics(rows, table_probs),
        "platt": calibration_metrics(rows, platt_probs),
    }
    cv_bundle = cross_validate(rows, folds=5)
    cv_metrics = cv_bundle["metrics"]
    oof = cv_bundle["oof_probs"]

    # Labels: current raw binary labels vs recommended calibrated labels.
    raw_labels = [r["raw_label"] for r in rows]
    rec_labels = [calibrate_label(p) for p in table_probs]
    raw_label_metrics = label_metrics(rows, raw_labels)
    rec_label_metrics = label_metrics(rows, rec_labels, table_probs)
    # OOF calibrated labels use out-of-fold lookup probabilities.
    rec_labels_oof = [calibrate_label(p) for p in oof["lookup_table"]]
    rec_label_metrics_oof = label_metrics(rows, rec_labels_oof, oof["lookup_table"])

    # Thresholds: probability cutoffs plus raw equivalents through the table.
    raw_eq_medium = invert_lookup(table, PROB_MEDIUM)
    raw_eq_high = invert_lookup(table, PROB_HIGH)
    # Evaluate raw-equivalent cutoffs directly on raw confidence.
    raw_equiv_labels = []
    for r in rows:
        x = r["raw_confidence"]
        if raw_eq_high is not None and x >= raw_eq_high:
            raw_equiv_labels.append("high")
        elif raw_eq_medium is not None and x >= raw_eq_medium:
            raw_equiv_labels.append("medium")
        else:
            raw_equiv_labels.append("low")
    raw_equiv_metrics = label_metrics(rows, raw_equiv_labels, table_probs)

    # Dataset / run summaries.
    top_by_config = {}
    for config in CONFIGS:
        checks = [c for c in top_checks if c["config"] == config]
        top_by_config[config] = {
            "queries": len(checks),
            "top1_expected": sum(1 for c in checks if c["top1_expected"]),
            "top1_expected_accuracy": round_opt(
                sum(1 for c in checks if c["top1_expected"]) / len(checks) if checks else 0.0),
            "top1_acceptable": sum(1 for c in checks if c["top1_correct"]),
            "top1_acceptable_accuracy": round_opt(
                sum(1 for c in checks if c["top1_correct"]) / len(checks) if checks else 0.0),
            "mean_returned_results": round_opt(
                sum(c["returned"] for c in checks) / len(checks) if checks else 0.0),
        }
    fixture_correct = 0
    fixture_total = 0
    for item in ds["queries"]:
        for r in item["fixture"]["results"]:
            fixture_total += 1
            if normalize_url(r["url"]) in {normalize_url(u) for u in item["acceptable_urls"]}:
                fixture_correct += 1
    dataset_summary = {
        "schema": ds.get("schema"),
        "license": ds.get("license"),
        "provenance": ds.get("provenance"),
        "query_count": len(ds["queries"]),
        "fixture_result_count": ds.get("result_count", fixture_total),
        "fixture_labeled_correct": fixture_correct,
        "fixture_labeled_distractors": fixture_total - fixture_correct,
        "labeled_examples": len(rows),
        "query_config_runs": run_meta["run_stats"]["queries"],
        "configs": {k: CONFIGS[k]["backends"] for k in CONFIGS},
        "labeled_examples_by_config": dict(Counter(r["config"] for r in rows)),
        "categories": dict(sorted(Counter(q["category"] for q in ds["queries"]).items())),
        "difficulties": dict(sorted(Counter(q["difficulty"] for q in ds["queries"]).items())),
        "observed_correct": sum(1 for r in rows if r["correct"]),
        "observed_base_rate": round_opt(
            sum(1 for r in rows if r["correct"]) / len(rows)),
        "run_stats": run_meta["run_stats"],
        "mock_server": run_meta["server"],
        "collect_seconds": round(collect_seconds, 2),
        "top1_by_config": top_by_config,
    }

    metrics = {
        "in_sample": in_sample,
        "cross_validation": cv_metrics,
    }

    diagnostics = build_feature_diagnostics(rows, table_probs)
    # Extra evidence-conditioned diagnostics visible in the report.
    diagnostics["high_raw_label_errors"] = sum(
        1 for r in rows if r["raw_label"] == "high" and not r["correct"])
    diagnostics["high_raw_label_count"] = sum(1 for r in rows if r["raw_label"] == "high")
    diagnostics["low_or_medium_correct"] = sum(
        1 for r in rows if r["raw_label"] != "high" and r["correct"])

    result = {
        "schema": SCHEMA,
        "license": "MIT",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "binary_version": version,
        "binary_sha256": sha256,
        "reproducibility_command": (
            "python3 bench/calibrate.py --dataset bench/calibration_dataset.json "
            "--json-out bench/calibration.json"
        ),
        "dataset": dataset_summary,
        "method": {
            "label_rule": "result is correct iff canonical URL matches acceptable_urls or host matches acceptable_hosts",
            "raw_signal": "triweb.result.v1 results[].confidence_raw (uncalibrated heuristic score; falls back to results[].confidence on pre-1.2 binaries, where confidence was raw)",
            "isotonic": "PAVA on sorted raw confidence with Beta(1,1) Laplace smoothing per pooled block, then weighted re-pooling for monotonicity",
            "lookup_table": "up to 9 knots (data-driven isotonic block boundaries plus 0/1, simplified), piecewise-linear interpolation, rounded to 4 decimals",
            "platt": "logistic p=sigmoid(a*raw+b) fitted by regularized Newton/IRLS (l2=1e-3 on slope)",
            "cross_validation": cv_metrics["scheme"],
            "thresholds_policy": "recommended labels use calibrated probability: low < 0.50 <= medium < 0.75 <= high; raw cutoffs are lookup-table inverses",
        },
        "calibration": {
            "isotonic_blocks": iso["blocks"],
            "prior": iso["prior"],
            "lookup_table": table,
            "platt_scaling": platt,
        },
        "metrics": metrics,
        "label_metrics": {
            "raw_labels": raw_label_metrics,
            "recommended_labels": rec_label_metrics,
            "recommended_labels_oof": rec_label_metrics_oof,
            "raw_equivalent_labels": raw_equiv_metrics,
        },
        "recommended": {
            "lookup_table": table,
            "thresholds": {
                "calibrated_probability": {"medium": PROB_MEDIUM, "high": PROB_HIGH},
                "raw_equivalent": {
                    "medium": raw_eq_medium,
                    "high": raw_eq_high,
                },
            },
            "current_raw_label_thresholds": {"medium": 0.50, "high": 0.75},
            "label_rule": "label = high if calibrated >= 0.75; medium if calibrated >= 0.50; else low",
        },
        "diagnostics": diagnostics,
    }

    json_out = Path(args.json_out)
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(markdown_summary(result))
    log(f"wrote {json_out} ({json_out.stat().st_size} bytes)")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Calibrate triweb confidence against a deterministic local known-answer dataset.")
    ap.add_argument("--dataset", default=str(DEFAULT_DATASET),
                    help="dataset JSON path (default: bench/calibration_dataset.json)")
    ap.add_argument("--json-out", default=str(DEFAULT_JSON_OUT),
                    help="output JSON path (default: bench/calibration.json)")
    ap.add_argument("--self-test", action="store_true",
                    help="run internal unit checks and exit without invoking triweb")
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    return run_calibration(args)


if __name__ == "__main__":
    raise SystemExit(main())
