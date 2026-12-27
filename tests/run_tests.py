#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Deterministic integration/correctness suite for triweb.

Runs the compiled Goose binary against tests/mock_server.py.  The suite covers:
- 12 queries with known expected top results (including non-ASCII queries)
- empty results, malformed bodies, timeout, HTTP 202, 403, 429, 500
- hard wall-clock cap, retries with header-profile rotation
- DDG HTML vqd flow, DDG Lite warmup+POST flow, redirect/tracking canonicalisation
- cascade order SearXNG -> DDG HTML -> DDG Lite -> Mwmbl -> Wikipedia
- Mwmbl/Wikipedia parsing, errors, families and all-backends evidence
- persistent health cooldown (skip/expiry/TRIWEB_HEALTH=0) and stale-file clearing
- challenge/block classification with parsed-results-win and challenge-aware extraction
- extraction headers/article preference, persistent cache, JSONL, CLI validation
- triangulation across source families and backends, domain filter, diversity caps
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import mock_server  # noqa: E402

BIN = os.environ.get("TRIWEB", str(ROOT / "triweb"))
TMP_HOME = tempfile.mkdtemp(prefix="triweb-test-home-")
BASE_ENV = {
    "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    "HOME": TMP_HOME,
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    # Keep the default suite independent of any system-installed helper or
    # libcurl-impersonate; v1.5 tests opt in explicitly below.
    "TRIWEB_IMPERSONATE": "0",
    "TRIWEB_CAPTCHA_HELPER": "/nonexistent/triweb_captcha.py",
}


def run(args: list[str], extra_env: dict[str, str] | None = None, timeout: float = 10.0):
    env = dict(BASE_ENV)
    env.pop("SEARXNG_URL", None)
    if extra_env:
        env.update(extra_env)
    t0 = time.monotonic()
    p = subprocess.run([BIN, *args], env=env, capture_output=True, text=True, timeout=timeout)
    wall = time.monotonic() - t0
    try:
        doc = json.loads(p.stdout)
    except Exception as exc:  # pragma: no cover - diagnostic path
        raise AssertionError(f"stdout was not JSON (exit {p.returncode}): {exc}\nstdout={p.stdout[:1000]!r}\nstderr={p.stderr[:500]!r}")
    return p.returncode, doc, wall, p.stdout, p.stderr


def run_raw(args: list[str], extra_env: dict[str, str] | None = None, timeout: float = 10.0):
    env = dict(BASE_ENV)
    env.pop("SEARXNG_URL", None)
    if extra_env:
        env.update(extra_env)
    t0 = time.monotonic()
    p = subprocess.run([BIN, *args], env=env, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr, time.monotonic() - t0


def ok_doc(args: list[str], extra_env: dict[str, str] | None = None, timeout: float = 10.0):
    rc, doc, wall, _out, err = run(args, extra_env, timeout)
    assert rc == 0, f"expected exit 0, got {rc}: {doc}"
    assert doc.get("ok") is True, f"expected ok=true: {doc}"
    assert doc.get("schema") == "triweb.result.v1"
    assert isinstance(doc.get("results"), list)
    return doc, wall


def err_doc(args: list[str], code: str, extra_env: dict[str, str] | None = None, timeout: float = 10.0):
    rc, doc, wall, _out, err = run(args, extra_env, timeout)
    assert rc == 2, f"expected exit 2, got {rc}: {doc}"
    assert doc.get("ok") is False, f"expected ok=false: {doc}"
    assert doc.get("schema") == "triweb.result.v1"
    assert doc.get("results") == []
    assert doc.get("error", {}).get("code") == code, f"expected {code}, got {doc.get('error')}"
    return doc, wall


def graph_doc(args: list[str], extra_env: dict[str, str] | None = None, timeout: float = 10.0):
    rc, doc, wall, _out, err = run(args, extra_env, timeout)
    assert rc == 0, f"expected exit 0, got {rc}: {doc}"
    assert doc.get("ok") is True, f"expected ok=true: {doc}"
    assert doc.get("schema") == "triweb.graph.v1", doc
    return doc, wall


def graph_err_doc(args: list[str], code: str = "USAGE", extra_env: dict[str, str] | None = None, timeout: float = 10.0):
    rc, doc, wall, _out, err = run(args, extra_env, timeout)
    assert rc == 2, f"expected exit 2, got {rc}: {doc}"
    assert doc.get("ok") is False, f"expected ok=false: {doc}"
    assert doc.get("schema") == "triweb.graph.v1", doc
    assert doc.get("paths") == [], doc
    assert doc.get("error", {}).get("code") == code, f"expected {code}, got {doc.get('error')}"
    return doc, wall


def assert_result_contract(doc, cap: int | None = None):
    rs = doc["results"]
    if cap is not None:
        assert len(rs) <= cap, f"returned {len(rs)} > cap {cap}"
    seen_ranks = []
    for i, r in enumerate(rs):
        seen_ranks.append(r["rank"])
        assert r["rank"] == i + 1
        for k in ("title", "url", "snippet", "engine", "score", "confidence", "coverage", "grounding", "missing_terms"):
            assert k in r, f"missing {k}: {r}"
        assert isinstance(r["url"], str) and r["url"].startswith("http"), r["url"]
        assert 0.0 <= r["score"] <= 1.0, r["score"]
        assert 0.0 <= r["confidence"] <= 1.0, r["confidence"]
        assert "confidence_raw" in r and 0.0 <= r["confidence_raw"] <= 1.0, r.get("confidence_raw")
        assert r["confidence"] <= r["confidence_raw"] + 1e-4, (r["confidence"], r["confidence_raw"])
        assert r["components"]["confidence_raw"] == r["confidence_raw"], (r["components"], r["confidence_raw"])
        assert isinstance(r["corroborated"], bool)
        assert r["confidence_label"] in ("high", "medium", "low")
        pv = r["provenance"]
        assert pv["host"] and pv["publisher"] and pv["evidence"], pv
        assert pv["canonical_url"].startswith("https://")
        for ev in pv["evidence"]:
            assert ev["backend"] in ("searxng", "ddg_html", "ddg_lite", "youtube", "mwmbl", "wikipedia")
            assert ev["engine"] and ev["family"] and ev["rank"] >= 1
        comp = r["components"]
        for k in ("rank_signal", "coverage", "title_coverage", "corroboration", "freshness", "source_prior"):
            assert isinstance(comp[k], (int, float)), comp
        assert doc["query"]["analyzed_terms"] and doc["triangulation"]["returned"] == len(rs)
        assert isinstance(doc["hops"], list) and isinstance(doc["stats"]["elapsed_ms"], (int, float))
    # Score ordering should be non-increasing after diversity selection.
    for a, b in zip(rs, rs[1:]):
        assert a["score"] >= b["score"] - 1e-9, (a["score"], b["score"])
    return len(rs)


def main() -> int:
    srv = mock_server.start_server(0)
    port = srv.server_address[1]
    sx = f"http://127.0.0.1:{port}"
    ddg_env = {
        "TRIWEB_DDG_VQD_URL": f"{sx}/vqd",
        "TRIWEB_DDG_HTML_URL": f"{sx}/html/",
        "TRIWEB_DDG_LITE_URL": f"{sx}/lite/",
        "TRIWEB_MWMBL_URL": f"{sx}/mwmbl",
        "TRIWEB_WIKIPEDIA_URL": f"{sx}/wikipedia",
    }
    yt_env = {"TRIWEB_YOUTUBE_URL": f"{sx}/youtube"}
    passed = 0
    failed = 0
    failures: list[str] = []

    def test(name):
        def deco(fn):
            nonlocal passed, failed
            try:
                fn()
                passed += 1
                print(f"PASS {name}")
            except Exception as exc:
                failed += 1
                failures.append(f"{name}: {exc}")
                print(f"FAIL {name}: {exc}")
            return fn
        return deco

    @test("12 known-answer queries (title/url top result, JSON contract, cap)")
    def _():
        names = list(mock_server.FIXTURES.keys())
        assert len(names) >= 12, names
        for q in names:
            fx = mock_server.FIXTURES[q]
            doc, wall = ok_doc(["query", q, "--backends", "searxng", "--searxng-url", sx, "--top", "3", "--retries", "0"])
            assert_result_contract(doc, 3)
            top = doc["results"][0]
            assert top["url"] == fx["top"], (q, top["url"], fx["top"])
            assert top["title"] == fx["top_title"], (q, top["title"], fx["top_title"])
            assert doc["query"]["text"] == q
            assert doc["hops"][0]["outcome"] == "ok"
            if q == "東京 天気":
                assert doc["query"]["analyzed_terms"] == ["東京", "天気"], doc["query"]["analyzed_terms"]
            if q == "café résumé guide":
                assert "café" in doc["query"]["analyzed_terms"]
            # Cap: default must be <=10 and explicit --top 2 must return at most 2.
            d2, _ = ok_doc(["query", q, "--backends", "searxng", "--searxng-url", sx, "--top", "2", "--retries", "0"])
            assert len(d2["results"]) <= 2
        d, _ = ok_doc(["query", "goose programming language aardappel", "--backends", "searxng", "--searxng-url", sx, "--retries", "0"])
        assert len(d["results"]) <= 8 and d["query"]["top"] == 8

    @test("empty results => NO_RESULTS")
    def _():
        doc, _ = err_doc(["query", "__empty__", "--backends", "searxng", "--searxng-url", sx, "--retries", "0"], "NO_RESULTS")
        assert doc["hops"][0]["error"] == "NO_RESULTS" and doc["hops"][0]["status"] == 200

    @test("malformed body => BACKEND_UNAVAILABLE")
    def _():
        doc, _ = err_doc(["query", "__malformed__", "--backends", "searxng", "--searxng-url", sx, "--retries", "0"], "BACKEND_UNAVAILABLE")
        assert doc["hops"][0]["status"] == 200

    @test("HTTP 202 human verification => CAPTCHA")
    def _():
        doc, _ = err_doc(["query", "__202__", "--backends", "searxng", "--searxng-url", sx, "--retries", "0"], "CAPTCHA")
        assert doc["hops"][0]["status"] == 202

    @test("HTTP 403 => BLOCKED")
    def _():
        doc, _ = err_doc(["query", "__403__", "--backends", "searxng", "--searxng-url", sx, "--retries", "0"], "BLOCKED")
        assert doc["hops"][0]["status"] == 403

    @test("HTTP 429 => RATE_LIMITED")
    def _():
        doc, _ = err_doc(["query", "__429__", "--backends", "searxng", "--searxng-url", sx, "--retries", "0"], "RATE_LIMITED")
        assert doc["hops"][0]["status"] == 429

    @test("HTTP 500 => BACKEND_UNAVAILABLE")
    def _():
        doc, _ = err_doc(["query", "__500__", "--backends", "searxng", "--searxng-url", sx, "--retries", "0"], "BACKEND_UNAVAILABLE")
        assert doc["hops"][0]["status"] == 500

    @test("request timeout => TIMEOUT quickly")
    def _():
        doc, wall = err_doc(["query", "__slow__", "--backends", "searxng", "--searxng-url", sx,
                             "--retries", "0", "--max-time", "400"], "TIMEOUT", timeout=6)
        assert wall < 1.5, f"wall {wall} should be near 400ms budget"
        assert doc["stats"]["elapsed_ms"] < 1000, doc["stats"]
        assert doc["hops"][0]["error"] == "TIMEOUT"

    @test("hard wall cap <= 5s across slow backend chain")
    def _():
        doc, wall = err_doc(["query", "__slow__", "--backends", "searxng,ddg_html", "--searxng-url", sx,
                             "--retries", "2", "--max-time", "5000"], "TIMEOUT", ddg_env, timeout=7)
        assert wall <= 5.02, f"process wall {wall:.3f}s exceeded hard cap"
        assert doc["stats"]["elapsed_ms"] <= 5000.0, doc["stats"]
        assert len(doc["hops"]) >= 2, doc["hops"]
        assert doc["hops"][0]["error"] == "TIMEOUT"

    @test("missing SearXNG configuration => BACKEND_UNAVAILABLE (skipped hop)")
    def _():
        doc, _ = err_doc(["query", "hello", "--backends", "searxng", "--retries", "3"], "BACKEND_UNAVAILABLE")
        assert len(doc["hops"]) == 1 and doc["hops"][0]["outcome"] == "skipped"

    @test("DDG HTML vqd flow + redirect/entity/tracking cleanup")
    def _():
        doc, _ = ok_doc(["query", "goose programming language aardappel", "--backends", "ddg_html", "--retries", "0", "--top", "3"], ddg_env)
        assert_result_contract(doc, 3)
        top = doc["results"][0]
        assert top["url"] == "https://github.com/aardappel/goose", top["url"]
        assert top["title"] == "aardappel/goose: The Goose Programming Language - GitHub", top["title"]
        assert "&" in top["snippet"] and "utm_" not in top["url"]
        stages = [(h["stage"], h["status"], h["outcome"]) for h in doc["hops"]]
        assert stages == [("vqd", 200, "ok"), ("html", 200, "ok")], stages
        assert doc["triangulation"]["backends_used"] == ["ddg_html"]
        html_reqs = [r for r in srv.state.requests if r.get("backend") == "ddg_html"]
        assert html_reqs and "tw_session=ok" in html_reqs[-1]["cookie"], html_reqs[-1] if html_reqs else None
        assert html_reqs[-1]["origin"] == "https://html.duckduckgo.com"
        assert html_reqs[-1]["referer"] == "https://html.duckduckgo.com/"

    @test("DDG Lite flow + redirect/tracking cleanup")
    def _():
        doc, _ = ok_doc(["query", "goose programming language aardappel", "--backends", "ddg_lite", "--retries", "0", "--top", "3"], ddg_env)
        assert_result_contract(doc, 3)
        assert doc["results"][0]["url"] == "https://github.com/aardappel/goose", doc["results"][0]["url"]
        stages = [(h["stage"], h["status"], h["outcome"]) for h in doc["hops"]]
        assert stages == [("warmup", 200, "ok"), ("lite", 200, "ok")], stages
        assert doc["triangulation"]["backends_used"] == ["ddg_lite"]
        lite_reqs = [r for r in srv.state.requests if r.get("backend") == "ddg_lite"]
        assert lite_reqs and lite_reqs[-1]["method"] == "POST", lite_reqs[-1] if lite_reqs else None
        assert "tw_lite=ok" in lite_reqs[-1]["cookie"], lite_reqs[-1]
        assert lite_reqs[-1]["origin"] == "https://lite.duckduckgo.com"
        assert lite_reqs[-1]["referer"] == "https://lite.duckduckgo.com/lite/"
        warm = [r for r in srv.state.requests if r.get("backend") == "ddg_lite_warmup"]
        assert warm and warm[-1]["method"] == "GET", warm[-1] if warm else None

    @test("DDG HTML 202, 200 CAPTCHA, empty, malformed, vqd CAPTCHA")
    def _():
        base = ["query", "--backends", "ddg_html", "--retries", "0"]
        doc, _ = err_doc(["query", "goose programming language aardappel __202__", "--backends", "ddg_html", "--retries", "0", "--top", "1"], "CAPTCHA", ddg_env)
        assert any(h["stage"] == "html" and h["status"] == 202 and h["error"] == "CAPTCHA" for h in doc["hops"])
        err_doc(["query", "goose programming language aardappel __captcha200__", "--backends", "ddg_html", "--retries", "0"], "CAPTCHA", ddg_env)
        err_doc(["query", "__empty__", "--backends", "ddg_html", "--retries", "0"], "NO_RESULTS", ddg_env)
        err_doc(["query", "__malformed__", "--backends", "ddg_html", "--retries", "0"], "BACKEND_UNAVAILABLE", ddg_env)
        err_doc(["query", "goose programming language aardappel __vqd_fail__", "--backends", "ddg_html", "--retries", "0"], "CAPTCHA", ddg_env)
        doc, _ = err_doc(["query", "goose programming language aardappel __blocked200__", "--backends", "ddg_html", "--retries", "0"], "BLOCKED", ddg_env)
        assert any(h["stage"] == "html" and h["error"] == "BLOCKED" for h in doc["hops"])
        err_doc(["query", "__lite_fail__", "--backends", "ddg_lite", "--retries", "0"], "CAPTCHA", ddg_env)
        err_doc(["query", "goose programming language aardappel __blocked200__", "--backends", "ddg_lite", "--retries", "0"], "BLOCKED", ddg_env)
        err_doc(["query", "__empty__", "--backends", "ddg_lite", "--retries", "0"], "NO_RESULTS", ddg_env)
        err_doc(["query", "__malformed__", "--backends", "ddg_lite", "--retries", "0"], "BACKEND_UNAVAILABLE", ddg_env)
        for be in ("ddg_html", "ddg_lite"):
            err_doc(["query", "goose programming language aardappel __cf200__", "--backends", be, "--retries", "0"], "CAPTCHA", ddg_env)
            err_doc(["query", "goose programming language aardappel __headerchallenge__", "--backends", be, "--retries", "0"], "CAPTCHA", ddg_env)
            doc, _ = ok_doc(["query", "goose programming language aardappel __captcha_content__", "--backends", be,
                             "--retries", "0", "--top", "1"], ddg_env)
            assert doc["results"][0]["url"] == "https://github.com/aardappel/goose", (be, doc["results"][0])

    @test("cascade: no SearXNG -> DDG HTML")
    def _():
        cdir = tempfile.mkdtemp(prefix="triweb-cascade-test-", dir=TMP_HOME)
        doc, _ = ok_doc(["query", "goose programming language aardappel", "--backends", "auto", "--retries", "0", "--top", "2",
                         "--cache-dir", cdir, "--cache-ttl", "0"], ddg_env)
        assert doc["results"][0]["url"] == "https://github.com/aardappel/goose"
        hops = [(h["backend"], h["outcome"]) for h in doc["hops"]]
        assert hops[0] == ("searxng", "skipped"), hops
        assert ("ddg_html", "ok") in hops and not any(b == "ddg_lite" for b, _ in hops), hops
        assert doc["triangulation"]["backends_used"] == ["ddg_html"]

    @test("cascade: SearXNG 429 -> DDG HTML succeeds")
    def _():
        cdir = tempfile.mkdtemp(prefix="triweb-cascade-test-", dir=TMP_HOME)
        doc, _ = ok_doc(["query", "goose programming language aardappel __searx_fail__", "--backends", "auto",
                         "--searxng-url", sx, "--retries", "0", "--top", "2",
                         "--cache-dir", cdir, "--cache-ttl", "0"], ddg_env)
        assert doc["results"][0]["url"] == "https://github.com/aardappel/goose"
        assert doc["hops"][0]["backend"] == "searxng" and doc["hops"][0]["error"] == "RATE_LIMITED"
        assert any(h["backend"] == "ddg_html" and h["outcome"] == "ok" for h in doc["hops"])
        assert doc["triangulation"]["backends_used"] == ["ddg_html"]
        assert doc["triangulation"]["backends_failed"] == ["searxng"]

    @test("cascade: SearXNG 429 -> DDG HTML 202 -> DDG Lite succeeds")
    def _():
        cdir = tempfile.mkdtemp(prefix="triweb-cascade-test-", dir=TMP_HOME)
        doc, _ = ok_doc(["query", "goose programming language aardappel __searx_fail__ __html_fail__", "--backends", "auto",
                         "--searxng-url", sx, "--retries", "0", "--top", "2",
                         "--cache-dir", cdir, "--cache-ttl", "0"], ddg_env)
        assert doc["results"][0]["url"] == "https://github.com/aardappel/goose"
        assert doc["triangulation"]["backends_used"] == ["ddg_lite"]
        errs = [h for h in doc["hops"] if h["outcome"] == "error"]
        assert len(errs) >= 2 and any(h["error"] == "CAPTCHA" for h in errs)

    @test("cascade exhausted => typed aggregate error (CAPTCHA priority)")
    def _():
        cdir = tempfile.mkdtemp(prefix="triweb-cascade-test-", dir=TMP_HOME)
        doc, _ = err_doc(["query", "goose programming language aardappel __searx_fail__ __html_fail__ __lite_fail__ __mwmbl_fail__ __wiki_fail__",
                          "--backends", "auto", "--searxng-url", sx, "--retries", "0",
                          "--cache-dir", cdir, "--cache-ttl", "0"], "CAPTCHA", ddg_env)
        backends = {h["backend"] for h in doc["hops"]}
        assert {"searxng", "ddg_html", "ddg_lite", "mwmbl", "wikipedia"} <= backends, doc["hops"]

    @test("cascade falls back to Mwmbl then Wikipedia keyless backends")
    def _():
        cdir = tempfile.mkdtemp(prefix="triweb-cascade-test-", dir=TMP_HOME)
        q1 = "goose programming language aardappel __searx_fail__ __html_fail__ __lite_fail__ __mwmbl_ok__ __wiki_ok__"
        doc, _ = ok_doc(["query", q1, "--backends", "auto", "--searxng-url", sx, "--retries", "0",
                         "--top", "2", "--cache-dir", cdir, "--cache-ttl", "0"], ddg_env)
        assert doc["triangulation"]["backends_used"] == ["mwmbl"], doc["triangulation"]
        assert doc["triangulation"]["backends_failed"] == ["searxng", "ddg_html", "ddg_lite"], doc["triangulation"]
        assert doc["results"][0]["backends"] == ["mwmbl"]
        assert doc["results"][0]["source_families"] == ["smallweb"]
        assert any(h["backend"] == "mwmbl" and h["stage"] == "mwmbl" and h["outcome"] == "ok" for h in doc["hops"])
        assert not any(h["backend"] == "wikipedia" for h in doc["hops"])
        q2 = "goose programming language aardappel __searx_fail__ __html_fail__ __lite_fail__ __mwmbl_fail__ __wiki_ok__"
        cdir2 = tempfile.mkdtemp(prefix="triweb-cascade-test-", dir=TMP_HOME)
        doc2, _ = ok_doc(["query", q2, "--backends", "auto", "--searxng-url", sx, "--retries", "0",
                          "--top", "2", "--cache-dir", cdir2, "--cache-ttl", "0"], ddg_env)
        assert doc2["triangulation"]["backends_used"] == ["wikipedia"], doc2["triangulation"]
        assert doc2["triangulation"]["backends_failed"] == ["searxng", "ddg_html", "ddg_lite", "mwmbl"], doc2["triangulation"]
        assert doc2["results"][0]["source_families"] == ["wikimedia"]
        assert any(h["backend"] == "wikipedia" and h["stage"] == "wikipedia" and h["outcome"] == "ok" for h in doc2["hops"])

    @test("persistent backend health: cooldown skip, expiry and TRIWEB_HEALTH=0")
    def _():
        cdir = tempfile.mkdtemp(prefix="triweb-health-test-", dir=TMP_HOME)
        doc, _ = ok_doc(["query", "goose programming language aardappel __searx_fail__", "--backends", "auto",
                         "--searxng-url", sx, "--retries", "0", "--top", "1",
                         "--cache-dir", cdir, "--cache-ttl", "0"], ddg_env)
        assert any(h["backend"] == "searxng" and h["error"] == "RATE_LIMITED" for h in doc["hops"])
        hfile = Path(cdir) / "health_searxng.txt"
        assert hfile.exists(), list(Path(cdir).iterdir())
        before = len(srv.state.requests)
        doc2, _ = ok_doc(["query", "python official documentation", "--backends", "auto",
                          "--searxng-url", sx, "--retries", "0", "--top", "1",
                          "--cache-dir", cdir, "--cache-ttl", "0"], ddg_env)
        se_hops = [h for h in doc2["hops"] if h["backend"] == "searxng"]
        assert len(se_hops) == 1 and se_hops[0]["stage"] == "health" and se_hops[0]["outcome"] == "skipped", se_hops
        assert se_hops[0]["error"] == "RATE_LIMITED" and "cooling down" in se_hops[0]["message"], se_hops
        assert not any(r.get("backend") == "searxng" for r in srv.state.requests[before:]), "cooling-down backend must not be called"
        env_off = dict(ddg_env)
        env_off["TRIWEB_HEALTH"] = "0"
        doc3, _ = ok_doc(["query", "python official documentation", "--backends", "auto",
                          "--searxng-url", sx, "--retries", "0", "--top", "1",
                          "--cache-dir", cdir, "--cache-ttl", "0"], env_off)
        se3 = [h for h in doc3["hops"] if h["backend"] == "searxng"]
        assert se3 and se3[0]["outcome"] == "ok" and se3[0]["stage"] == "json", se3
        hfile.write_text("1", encoding="utf-8")
        doc4, _ = ok_doc(["query", "rust ownership borrow checker", "--backends", "auto",
                          "--searxng-url", sx, "--retries", "0", "--top", "1",
                          "--cache-dir", cdir, "--cache-ttl", "0"], ddg_env)
        assert doc4["triangulation"]["backends_used"] == ["searxng"], doc4["triangulation"]
        assert not hfile.exists(), "successful backend must clear health cooldown"

    @test("Mwmbl keyless JSON backend parses results and maps errors")
    def _():
        doc, _ = ok_doc(["query", "goose programming language aardappel __mwmbl_ok__", "--backends", "mwmbl",
                         "--retries", "0", "--top", "3", "--cache-ttl", "0"], ddg_env)
        assert_result_contract(doc, 3)
        assert doc["results"][0]["url"] == "https://github.com/aardappel/goose", doc["results"][0]
        assert doc["results"][0]["backends"] == ["mwmbl"]
        assert doc["results"][0]["source_families"] == ["smallweb"]
        hop = doc["hops"][0]
        assert hop["backend"] == "mwmbl" and hop["stage"] == "mwmbl" and hop["status"] == 200 and hop["outcome"] == "ok", hop
        assert doc["triangulation"]["backends_used"] == ["mwmbl"]
        reqs = [r for r in srv.state.requests if r.get("backend") == "mwmbl"]
        assert reqs and "Mozilla/5.0" in reqs[-1]["ua"] and "application/json" in reqs[-1]["accept"], reqs[-1]
        err_doc(["query", "goose programming language aardappel __mwmbl_fail__", "--backends", "mwmbl",
                 "--retries", "0", "--cache-ttl", "0"], "BLOCKED", ddg_env)
        err_doc(["query", "goose programming language aardappel __mwmbl_captcha__", "--backends", "mwmbl",
                 "--retries", "0", "--cache-ttl", "0"], "CAPTCHA", ddg_env)
        err_doc(["query", "goose programming language aardappel __mwmbl_empty__", "--backends", "mwmbl",
                 "--retries", "0", "--cache-ttl", "0"], "NO_RESULTS", ddg_env)
        err_doc(["query", "goose programming language aardappel __mwmbl_bad__", "--backends", "mwmbl",
                 "--retries", "0", "--cache-ttl", "0"], "BACKEND_UNAVAILABLE", ddg_env)

    @test("Wikipedia MediaWiki API backend parses results and maps errors")
    def _():
        doc, _ = ok_doc(["query", "goose programming language aardappel __wiki_ok__", "--backends", "wikipedia",
                         "--retries", "0", "--top", "3", "--cache-ttl", "0"], ddg_env)
        assert_result_contract(doc, 3)
        top = doc["results"][0]
        assert top["title"] == "aardappel/goose: The Goose Programming Language - GitHub", top
        assert top["url"].startswith("https://en.wikipedia.org/wiki/"), top["url"]
        assert top["backends"] == ["wikipedia"] and top["source_families"] == ["wikimedia"], top
        hop = doc["hops"][0]
        assert hop["backend"] == "wikipedia" and hop["stage"] == "wikipedia" and hop["status"] == 200 and hop["outcome"] == "ok", hop
        assert doc["triangulation"]["backends_used"] == ["wikipedia"]
        reqs = [r for r in srv.state.requests if r.get("backend") == "wikipedia"]
        assert reqs and "Mozilla/5.0" in reqs[-1]["ua"] and "application/json" in reqs[-1]["accept"], reqs[-1]
        err_doc(["query", "goose programming language aardappel __wiki_fail__", "--backends", "wikipedia",
                 "--retries", "0", "--cache-ttl", "0"], "BLOCKED", ddg_env)
        err_doc(["query", "goose programming language aardappel __wiki_captcha__", "--backends", "wikipedia",
                 "--retries", "0", "--cache-ttl", "0"], "CAPTCHA", ddg_env)
        err_doc(["query", "goose programming language aardappel __wiki_empty__", "--backends", "wikipedia",
                 "--retries", "0", "--cache-ttl", "0"], "NO_RESULTS", ddg_env)
        err_doc(["query", "goose programming language aardappel __wiki_bad__", "--backends", "wikipedia",
                 "--retries", "0", "--cache-ttl", "0"], "BACKEND_UNAVAILABLE", ddg_env)

    @test("retry with header-profile rotation on DDG HTML 202 then 200")
    def _():
        before = len(srv.state.html_uas)
        doc, _ = ok_doc(["query", "goose programming language aardappel __rotate__", "--backends", "ddg_html",
                         "--retries", "1", "--top", "1"], ddg_env)
        assert doc["results"][0]["url"] == "https://github.com/aardappel/goose"
        uas = srv.state.html_uas[before:]
        assert len(uas) >= 2 and len(set(uas)) >= 2, uas
        html_hops = [h for h in doc["hops"] if h["stage"] == "html"]
        assert html_hops[0]["status"] == 202 and html_hops[0]["error"] == "CAPTCHA"
        assert html_hops[-1]["status"] == 200 and html_hops[-1]["outcome"] == "ok"
        assert html_hops[0]["attempt"] == 1 and html_hops[-1]["attempt"] == 2

    @test("retry on SearXNG 429 once then success")
    def _():
        doc, _ = ok_doc(["query", "goose programming language aardappel __429_once__", "--backends", "searxng",
                         "--searxng-url", sx, "--retries", "1", "--top", "1"])
        assert doc["results"][0]["url"] == "https://github.com/aardappel/goose"
        se = [h for h in doc["hops"] if h["backend"] == "searxng"]
        assert [h["status"] for h in se] == [429, 200], se
        assert [h["attempt"] for h in se] == [1, 2], se

    @test("triangulation across all backends merges families/backends for same canonical URL")
    def _():
        env = dict(ddg_env)
        doc, _ = ok_doc(["query", "goose programming language aardappel", "--backends", "all",
                         "--searxng-url", sx, "--retries", "0", "--top", "4"], env)
        assert_result_contract(doc, 4)
        top = doc["results"][0]
        assert top["url"] == "https://github.com/aardappel/goose", top["url"]
        assert set(top["backends"]) == {"searxng", "ddg_html", "ddg_lite"}, top["backends"]
        assert set(top["source_families"]) == {"duckduckgo", "google"}, top["source_families"]
        assert top["corroborated"] is True
        assert top["provenance"]["backend_count"] == 3 and top["provenance"]["family_count"] == 2
        assert top["confidence"] > 0.75, top["confidence"]
        tri = doc["triangulation"]
        assert set(tri["backends_used"]) == {"searxng", "ddg_html", "ddg_lite"}
        assert tri["multi_backend_results"] >= 1 and tri["corroborated_results"] >= 1
        assert tri["cluster_count"] < tri["candidate_evidence"]

    @test("all backends include Mwmbl and Wikipedia evidence")
    def _():
        doc, _ = ok_doc(["query", "goose programming language aardappel __mwmbl_ok__ __wiki_ok__",
                         "--backends", "all", "--searxng-url", sx, "--retries", "0", "--top", "8",
                         "--cache-ttl", "0"], ddg_env)
        assert_result_contract(doc, 8)
        tri = doc["triangulation"]
        assert set(tri["backends_used"]) == {"searxng", "ddg_html", "ddg_lite", "mwmbl", "wikipedia"}, tri
        assert tri["backends_failed"] == [], tri
        top = doc["results"][0]
        assert top["url"] == "https://github.com/aardappel/goose", top
        assert set(top["backends"]) == {"searxng", "ddg_html", "ddg_lite", "mwmbl"}, top["backends"]
        assert "smallweb" in top["source_families"], top["source_families"]
        assert any("wikipedia" in r["backends"] and "wikimedia" in r["source_families"] for r in doc["results"]), doc["results"]

    @test("domain filter respects subdomain boundary")
    def _():
        doc, _ = ok_doc(["query", "python official documentation", "--backends", "searxng", "--searxng-url", sx,
                         "--domain", "python.org", "--top", "10", "--retries", "0"])
        hosts = [r["provenance"]["host"] for r in doc["results"]]
        assert "docs.python.org" in hosts and "python.org" in hosts and "evilpython.org" not in hosts, hosts
        assert not any(h.endswith("evilpython.org") for h in hosts), hosts
        doc2, _ = ok_doc(["query", "python official documentation", "--backends", "searxng", "--searxng-url", sx,
                          "--domain", "docs.python.org", "--top", "10", "--retries", "0"])
        assert [r["provenance"]["host"] for r in doc2["results"]] == ["docs.python.org"]
        # Explicit single-domain searches bypass the 2-per-host diversity cap.
        doc3, _ = ok_doc(["query", "diversity test", "--backends", "searxng", "--searxng-url", sx,
                          "--domain", "one.example.com", "--top", "5", "--retries", "0", "--cache-ttl", "0"])
        assert [r["provenance"]["host"] for r in doc3["results"]] == ["one.example.com"] * 3, doc3["results"]
        assert doc3["triangulation"]["diversity_skipped"] == 0

    @test("publisher diversity cap (at most 2 per host)")
    def _():
        doc, _ = ok_doc(["query", "diversity test", "--backends", "searxng", "--searxng-url", sx, "--top", "5", "--retries", "0"])
        hosts = [r["provenance"]["host"] for r in doc["results"]]
        assert hosts.count("one.example.com") <= 2, hosts
        assert len(hosts) == len(set(hosts)) or hosts.count("one.example.com") <= 2
        assert doc["triangulation"]["diversity_skipped"] >= 1, doc["triangulation"]
        assert len(doc["results"]) == 4, doc["results"]

    @test("JSONL contract and --format alias")
    def _():
        for flag in (["--jsonl"], ["--format", "jsonl"]):
            rc, out, err, wall = run_raw(["query", "goose programming language aardappel", "--backends", "searxng",
                                          "--searxng-url", sx, "--top", "2", "--retries", "0", *flag])
            assert rc == 0, err
            lines = [json.loads(x) for x in out.strip().splitlines()]
            assert lines[0]["type"] == "meta" and lines[0]["ok"] is True and len(lines) == 3, lines
            assert lines[1]["type"] == "result" and lines[2]["type"] == "result"
            assert lines[1]["rank"] == 1 and lines[2]["rank"] == 2
            for r in lines[1:]:
                for k in ("title", "url", "snippet", "engine", "score", "confidence", "provenance"):
                    assert k in r
        rc, out, err, wall = run_raw(["query", "__empty__", "--format", "jsonl", "--backends", "searxng", "--searxng-url", sx, "--retries", "0"])
        assert rc == 2
        lines = [json.loads(x) for x in out.strip().splitlines()]
        assert len(lines) == 1 and lines[0]["type"] == "meta" and lines[0]["error"]["code"] == "NO_RESULTS"

    @test("freshness/mode options and score reweighting")
    def _():
        d1, _ = ok_doc(["query", "goose programming language aardappel", "--backends", "searxng", "--searxng-url", sx,
                        "--top", "2", "--freshness", "week", "--mode", "balanced", "--retries", "0"])
        assert d1["query"]["freshness"] == "week" and d1["query"]["mode"] == "balanced"
        assert "time_range=week" in d1["hops"][0]["url"], d1["hops"][0]["url"]
        d2, _ = ok_doc(["query", "goose programming language aardappel", "--backends", "searxng", "--searxng-url", sx,
                        "--top", "2", "--freshness", "week", "--mode", "recent", "--retries", "0"])
        assert d2["query"]["mode"] == "recent"
        assert d1["results"][0]["score"] != d2["results"][0]["score"]
        d3, _ = ok_doc(["query", "goose programming language aardappel", "--backends", "searxng", "--searxng-url", sx,
                        "--top", "2", "--mode", "primary", "--retries", "0"])
        assert d3["query"]["mode"] == "primary" and "score" in d3["results"][0]

    @test("CLI validation returns typed USAGE JSON and exit 2")
    def _():
        for args in ([], ["query"], ["query", "x", "--top", "0"], ["query", "x", "--top", "99"],
                     ["query", "x", "--freshness", "century"], ["query", "x", "--mode", "wild"],
                     ["query", "x", "--backends", "nope"], ["query", "x", "--max-time", "6000"],
                     ["query", "x", "--retries", "9"], ["query", "x", "--extract", "26"], ["query", "x", "--cache-ttl", "99999"],
                     ["query", "x", "--unknown"], ["bogus", "x"]):
            rc, doc, wall, out, err = run(args)
            assert rc == 2 and doc["ok"] is False and doc["error"]["code"] == "USAGE", (args, rc, doc)
        rc, doc, wall, out, err = run(["query", "x", "--domain", "bad host!"])
        assert rc == 2 and doc["error"]["code"] == "USAGE"

    @test("TRIWEB_PROXY is honoured by the transport shim")
    def _():
        rc, doc, wall, out, err = run(["query", "goose programming language aardappel", "--backends", "searxng",
                                        "--searxng-url", sx, "--retries", "0", "--max-time", "1500"],
                                       {"TRIWEB_PROXY": "http://127.0.0.1:1"}, timeout=8)
        assert rc == 2 and doc["error"]["code"] == "BACKEND_UNAVAILABLE", doc
        assert wall < 2.0, f"proxy failure should be quick, took {wall:.2f}s"
        assert doc["hops"][0]["error"] == "BACKEND_UNAVAILABLE"

    @test("full-page extraction (--extract): text, truncation, failure, hops")
    def _():
        doc, _ = ok_doc(["query", "page extraction test", "--backends", "searxng", "--searxng-url", sx,
                         "--top", "3", "--retries", "0", "--extract", "2", "--cache-ttl", "0"])
        by_url = {r["url"]: r for r in doc["results"]}
        page = by_url[f"{sx}/page"]["page"]
        assert page["ok"] is True and page["status"] == 200, page
        assert "Goose page extraction works" in page["text"], page["text"]
        assert "Real content & entities for readers." in page["text"], page["text"]
        assert "script-side" not in page["text"] and "hidden" not in page["text"], page["text"]
        assert page["words"] >= 6 and page["truncated"] is False and page["cached"] is False, page
        page_reqs = [r for r in srv.state.requests if r.get("backend") == "page"]
        assert page_reqs and "Mozilla/5.0" in page_reqs[-1]["ua"] and "triweb/" not in page_reqs[-1]["ua"], page_reqs[-1]
        assert page_reqs[-1]["accept_language"].startswith("en-US"), page_reqs[-1]
        missing_url = sx.replace("://127.0.0.1", "://localhost") + "/missing"
        bad = by_url[missing_url]["page"]
        assert bad["ok"] is False and bad["status"] == 404 and bad["error"].startswith("BACKEND_UNAVAILABLE"), bad
        assert doc["stats"]["extract_requested"] == 2
        assert doc["stats"]["pages_ok"] == 1 and doc["stats"]["pages_failed"] == 1, doc["stats"]
        assert any(h["stage"] == "extract" and h["outcome"] == "ok" for h in doc["hops"]), doc["hops"]
        assert any(h["stage"] == "extract" and h["outcome"] == "error" for h in doc["hops"]), doc["hops"]
        d1, _ = ok_doc(["query", "page extraction test", "--backends", "searxng", "--searxng-url", sx,
                        "--top", "3", "--retries", "0", "--extract", "1", "--cache-ttl", "0"])
        pages = [r for r in d1["results"] if "page" in r]
        assert len(pages) == 1 and pages[0]["page"]["ok"] is True, pages
        assert d1["stats"]["extract_requested"] == 1 and d1["stats"]["pages_ok"] == 1
        dl, _ = ok_doc(["query", "long page extraction test", "--backends", "searxng", "--searxng-url", sx,
                        "--top", "1", "--retries", "0", "--extract", "1", "--cache-ttl", "0"])
        lp = dl["results"][0]["page"]
        assert lp["ok"] is True and lp["truncated"] is True, lp
        assert "LongStart" in lp["text"] and "LongEnd" not in lp["text"], lp["text"][:80]
        assert len(lp["text"].encode("utf-8")) <= 2000 and lp["words"] > 100, lp["words"]

    @test("extraction rejects Cloudflare challenge pages with CAPTCHA")
    def _():
        doc, _ = ok_doc(["query", "challenge page extraction test", "--backends", "searxng", "--searxng-url", sx,
                         "--top", "1", "--retries", "0", "--extract", "1", "--cache-ttl", "0"])
        page = doc["results"][0]["page"]
        assert page["ok"] is False and page["status"] == 200, page
        assert page["error"].startswith("CAPTCHA"), page
        assert "Just a moment" not in page["text"] and "Checking your browser" not in page["text"], page["text"]
        assert doc["stats"]["pages_failed"] == 1 and doc["stats"]["pages_ok"] == 0, doc["stats"]
        assert any(h["stage"] == "extract" and h["outcome"] == "error" and h["error"] == "CAPTCHA" for h in doc["hops"]), doc["hops"]

    @test("persistent search cache (hit, no-cache, refresh-cache, expiry)")
    def _():
        cdir = tempfile.mkdtemp(prefix="triweb-cache-test-", dir=TMP_HOME)
        args = ["query", "cache probe goose", "--backends", "searxng", "--searxng-url", sx,
                "--top", "2", "--retries", "0", "--cache-dir", cdir, "--cache-ttl", "300"]
        before = len(srv.state.requests)
        d1, _ = ok_doc(args)
        after_first = len(srv.state.requests)
        assert d1["stats"]["cached"] is False and after_first > before, (d1["stats"], before, after_first)
        d2, _ = ok_doc(args)
        assert d2["stats"]["cached"] is True, d2["stats"]
        assert len(srv.state.requests) == after_first, "cache hit must not call the backend"
        assert [r["url"] for r in d1["results"]] == [r["url"] for r in d2["results"]]
        assert [r["confidence"] for r in d1["results"]] == [r["confidence"] for r in d2["results"]]
        d3, _ = ok_doc(args + ["--no-cache"])
        assert d3["stats"]["cached"] is False and len(srv.state.requests) > after_first
        n3 = len(srv.state.requests)
        d4, _ = ok_doc(args + ["--refresh-cache"])
        assert d4["stats"]["cached"] is False and len(srv.state.requests) > n3
        # TTL=0 disables both read and write.
        cdir2 = tempfile.mkdtemp(prefix="triweb-cache-test-", dir=TMP_HOME)
        args0 = ["query", "cache disabled probe", "--backends", "searxng", "--searxng-url", sx,
                 "--top", "1", "--retries", "0", "--cache-dir", cdir2, "--cache-ttl", "0"]
        ok_doc(args0)
        ok_doc(args0)
        assert os.listdir(cdir2) == [], os.listdir(cdir2)
        # Cache replay with --extract must flip stats.cached, not result.page.cached.
        cdir3 = tempfile.mkdtemp(prefix="triweb-cache-extract-test-", dir=TMP_HOME)
        args_ext = ["query", "page extraction test", "--backends", "searxng", "--searxng-url", sx,
                    "--top", "3", "--retries", "0", "--extract", "1", "--cache-dir", cdir3,
                    "--cache-ttl", "300"]
        e1, _ = ok_doc(args_ext)
        after_ext = len(srv.state.requests)
        e2, _ = ok_doc(args_ext)
        assert e1["stats"]["cached"] is False and e2["stats"]["cached"] is True, (e1["stats"], e2["stats"])
        pages1 = [r["page"] for r in e1["results"] if "page" in r]
        pages2 = [r["page"] for r in e2["results"] if "page" in r]
        assert len(pages1) == 1 and pages1[0]["cached"] is False, pages1
        assert len(pages2) == 1 and pages2[0]["cached"] is False, pages2
        assert pages2[0]["text"] == pages1[0]["text"]
        assert len(srv.state.requests) == after_ext, "cached extraction replay must not fetch backend or page"

    @test("source-family independence aliases and syndication deduplication")
    def _():
        doc, _ = ok_doc(["query", "independence alias test", "--backends", "searxng", "--searxng-url", sx,
                         "--top", "3", "--retries", "0", "--cache-ttl", "0"])
        by_url = {r["url"]: r for r in doc["results"]}
        one = by_url["https://alias1.example.com/startpage"]
        assert one["source_families"] == ["google"], one["source_families"]
        assert one["provenance"]["family_count"] == 1 and one["corroborated"] is False, one
        two = by_url["https://alias2.example.org/yahoo"]
        assert two["source_families"] == ["bing"], two["source_families"]
        assert two["provenance"]["family_count"] == 1 and two["corroborated"] is False, two
        three = by_url["https://alias3.example.net/brave"]
        assert set(three["source_families"]) == {"brave", "mojeek"}, three["source_families"]
        assert three["provenance"]["family_count"] == 2 and three["corroborated"] is True, three

    @test("calibrated confidence matches embedded lookup table and label thresholds")
    def _():
        cal_path = ROOT / "bench" / "calibration.json"
        assert cal_path.exists(), "bench/calibration.json should be committed"
        cal = json.loads(cal_path.read_text(encoding="utf-8"))
        knots = cal["recommended"]["lookup_table"]["knots"]
        xs = [k["raw"] for k in knots]
        ys = [k["calibrated"] for k in knots]
        def expected(raw: float) -> float:
            raw = max(0.0, min(1.0, raw))
            if raw <= xs[0]:
                return ys[0]
            for i in range(len(xs) - 1):
                if raw <= xs[i + 1]:
                    t = (raw - xs[i]) / (xs[i + 1] - xs[i]) if xs[i + 1] > xs[i] else 0.0
                    return ys[i] + (ys[i + 1] - ys[i]) * t
            return ys[-1]
        doc, _ = ok_doc(["query", "goose programming language aardappel", "--backends", "searxng",
                         "--searxng-url", sx, "--top", "4", "--retries", "0", "--cache-ttl", "0"])
        for r in doc["results"]:
            exp = expected(r["confidence_raw"])
            assert abs(r["confidence"] - exp) <= 1e-3, (r["confidence"], exp, r["confidence_raw"])
            label = "high" if exp >= 0.75 else ("medium" if exp >= 0.5 else "low")
            assert r["confidence_label"] == label, (r["confidence_label"], label, exp)
        assert any(r["corroborated"] and r["confidence_label"] == "high" for r in doc["results"]), doc["results"]

    @test("DDG profile cookie jar persists, reloads and clears on CAPTCHA")
    def _():
        cdir = tempfile.mkdtemp(prefix="triweb-cookie-test-", dir=TMP_HOME)
        for p in range(3):
            (Path(cdir) / f"ddg_html_cookie_{p}.txt").write_text(f"tw_session=ok; jar=probe{p}", encoding="utf-8")
        before = len(srv.state.requests)
        ok_doc(["query", "goose programming language aardappel", "--backends", "ddg_html", "--retries", "0",
                "--top", "1", "--cache-dir", cdir, "--cache-ttl", "0"], ddg_env)
        vqds = [r for r in srv.state.requests[before:] if r.get("backend") == "ddg_vqd"]
        assert vqds and "jar=probe" in vqds[0]["cookie"] and "tw_session=ok" in vqds[0]["cookie"], vqds
        files = sorted(p.name for p in Path(cdir).iterdir())
        assert files == ["ddg_html_cookie_0.txt", "ddg_html_cookie_1.txt", "ddg_html_cookie_2.txt"], files
        assert all("tw_session=ok" in (Path(cdir) / f).read_text(encoding="utf-8") for f in files)
        cdir2 = tempfile.mkdtemp(prefix="triweb-cookie-clear-test-", dir=TMP_HOME)
        for p in range(3):
            (Path(cdir2) / f"ddg_html_cookie_{p}.txt").write_text(f"tw_session=ok; jar=gone{p}", encoding="utf-8")
        err_doc(["query", "__202__", "--backends", "ddg_html", "--retries", "0",
                 "--cache-dir", cdir2, "--cache-ttl", "0"], "CAPTCHA", ddg_env)
        left = sorted(p.name for p in Path(cdir2).iterdir())
        assert len(left) == 2, left
        assert all("jar=gone" in (Path(cdir2) / f).read_text(encoding="utf-8") for f in left)

    @test("YouTube backend parses ytInitialData, maps errors and bypasses host cap")
    def _():
        args = ["query", "goose programming language aardappel", "--domain", "youtube.com",
                "--backends", "youtube", "--top", "4", "--retries", "0", "--cache-ttl", "0"]
        doc, _ = ok_doc(args, yt_env)
        assert_result_contract(doc, 4)
        assert len(doc["results"]) == 4, len(doc["results"])
        top = doc["results"][0]
        assert top["title"] == "goose programming language aardappel video 1", top["title"]
        assert top["url"] == "https://youtube.com/watch?v=vid1", top["url"]
        assert "Channel 1" in top["snippet"] and "1:00" in top["snippet"] and "1,000 views" in top["snippet"], top["snippet"]
        assert top["source_families"] == ["google"] and top["backends"] == ["youtube"], top
        hop = doc["hops"][0]
        assert hop["backend"] == "youtube" and hop["stage"] == "youtube" and hop["status"] == 200 and hop["outcome"] == "ok", hop
        assert doc["triangulation"]["backends_used"] == ["youtube"]
        assert [r["provenance"]["host"] for r in doc["results"]] == ["youtube.com"] * 4
        yt_reqs = [r for r in srv.state.requests if r.get("backend") == "youtube"]
        assert yt_reqs[-1]["referer"] == "https://www.youtube.com/", yt_reqs[-1]
        assert "search_query=goose+programming+language+aardappel" in doc["hops"][0]["url"], doc["hops"][0]["url"]
        err_doc(["query", "x __yt_fail__", "--domain", "youtube.com", "--backends", "youtube", "--retries", "0"],
                "CAPTCHA", yt_env)
        err_doc(["query", "x __yt_blocked__", "--domain", "youtube.com", "--backends", "youtube", "--retries", "0"],
                "BLOCKED", yt_env)
        err_doc(["query", "x __yt_captcha200__", "--domain", "youtube.com", "--backends", "youtube", "--retries", "0"],
                "CAPTCHA", yt_env)
        err_doc(["query", "x __yt_malformed__", "--domain", "youtube.com", "--backends", "youtube", "--retries", "0"],
                "BACKEND_UNAVAILABLE", yt_env)
        err_doc(["query", "x __yt_empty__", "--domain", "youtube.com", "--backends", "youtube", "--retries", "0"],
                "NO_RESULTS", yt_env)

    @test("YouTube cascade: SearXNG failure -> direct YouTube, retry rotates profile")
    def _():
        env = dict(ddg_env)
        env.update(yt_env)
        doc, _ = ok_doc(["query", "goose programming language aardappel __searx_fail__", "--domain", "youtube.com",
                         "--backends", "auto", "--searxng-url", sx, "--top", "2", "--retries", "0", "--cache-ttl", "0"], env)
        assert doc["hops"][0]["backend"] == "searxng" and doc["hops"][0]["error"] == "RATE_LIMITED"
        assert doc["hops"][-1]["backend"] == "youtube" and doc["hops"][-1]["outcome"] == "ok"
        assert not any(h["backend"] in ("ddg_html", "ddg_lite") for h in doc["hops"]), doc["hops"]
        assert doc["triangulation"]["backends_used"] == ["youtube"]
        assert doc["triangulation"]["backends_failed"] == ["searxng"]
        before = len(srv.state.requests)
        doc2, _ = ok_doc(["query", "goose programming language aardappel __yt_rotate__", "--domain", "youtube.com",
                          "--backends", "youtube", "--top", "1", "--retries", "1", "--cache-ttl", "0"], yt_env)
        uas = [r["ua"] for r in srv.state.requests[before:] if r.get("backend") == "youtube"]
        assert len(uas) >= 2 and len(set(uas)) >= 2, uas
        yh = [h for h in doc2["hops"] if h["backend"] == "youtube"]
        assert [h["attempt"] for h in yh] == [1, 2], yh
        assert yh[0]["status"] == 202 and yh[0]["error"] == "CAPTCHA" and yh[-1]["outcome"] == "ok", yh

    def make_helper(name: str, body: str) -> str:
        path = Path(TMP_HOME) / name
        path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
        path.chmod(0o755)
        return str(path)

    @test("TLS/HTTP2 profile options, env validation and transport stats")
    def _():
        base = ["query", "goose programming language aardappel", "--backends", "searxng",
                "--searxng-url", sx, "--retries", "0", "--top", "1", "--cache-ttl", "0"]
        # Default auto + explicit off: stock libcurl fallback is reported.
        doc, _ = ok_doc(base + ["--tls-profile", "off"], {"TRIWEB_IMPERSONATE": ""})
        st = doc["stats"]
        assert st["tls_profile"] == "off", st
        assert st["captcha_mode"] == "auto" and st["captcha_solved"] == 0 and st["captcha_timeout_ms"] == 12000, st
        assert st["transport"].startswith("system "), st["transport"]
        # Explicit target and env-selected profile are reported; impersonation may
        # be loaded (if libcurl-impersonate is installed) or transparently fall back.
        doc2, _ = ok_doc(base + ["--tls-profile", "chrome116"], {"TRIWEB_IMPERSONATE": ""})
        st2 = doc2["stats"]
        assert st2["tls_profile"] == "chrome116", st2
        assert st2["transport"].startswith(("libcurl-impersonate ", "system ")), st2["transport"]
        doc3, _ = ok_doc(base, {"TRIWEB_IMPERSONATE": "", "TRIWEB_TLS_PROFILE": "safari",
                                "TRIWEB_CAPTCHA": "http", "TRIWEB_CAPTCHA_TIMEOUT": "4321"})
        st3 = doc3["stats"]
        assert st3["tls_profile"] == "safari", st3
        assert st3["captcha_mode"] == "http" and st3["captcha_timeout_ms"] == 4321, st3
        # Invalid values are rejected as typed USAGE errors.
        for args in (["query", "x", "--tls-profile", "netscape"],
                     ["query", "x", "--captcha", "sometimes"],
                     ["query", "x", "--captcha-timeout", "50"],
                     ["query", "x", "--captcha-timeout", "999999"]):
            rc, doc, wall, out, err = run(args)
            assert rc == 2 and doc["ok"] is False and doc["error"]["code"] == "USAGE", (args, rc, doc)
        for env in ({"TRIWEB_TLS_PROFILE": "bogus"}, {"TRIWEB_CAPTCHA": "bogus"},
                    {"TRIWEB_CAPTCHA_TIMEOUT": "999999"}):
            rc, out, err, wall = run_raw(["query", "x"], env)
            doc = json.loads(out)
            assert rc == 2 and doc["error"]["code"] == "USAGE", (env, rc, doc)

    @test("CAPTCHA helper success on SearXNG 202 (cookie/UA replay, http mode)")
    def _():
        helper = make_helper("helper_success.py", """
import json, os, sys
data = json.load(sys.stdin)
log = os.environ.get("TRIWEB_TEST_HELPER_LOG")
if log:
    with open(log, "w", encoding="utf-8") as f:
        json.dump(data, f)
print(json.dumps({"ok": True, "solver": "fake-helper", "cookie": "tw_clear=ok",
                  "user_agent": "Mozilla/5.0 SolverUA", "token": "", "error": ""}))
""")
        logpath = str(Path(TMP_HOME) / "helper_success_input.json")
        q = "goose programming language aardappel __solve_me__"
        doc, _ = ok_doc(["query", q, "--backends", "searxng", "--searxng-url", sx,
                         "--top", "1", "--retries", "0", "--cache-ttl", "0",
                         "--captcha", "http", "--captcha-timeout", "3000"],
                        {"TRIWEB_CAPTCHA_HELPER": helper, "TRIWEB_TEST_HELPER_LOG": logpath})
        assert doc["results"][0]["url"] == "https://github.com/aardappel/goose", doc["results"][0]
        st = doc["stats"]
        assert st["captcha_mode"] == "http" and st["captcha_solved"] == 1 and st["captcha_timeout_ms"] == 3000, st
        hops = [(h["stage"], h["status"], h["outcome"], h["error"]) for h in doc["hops"] if h["backend"] == "searxng"]
        assert hops[0] == ("json", 202, "error", "CAPTCHA"), hops
        assert ("captcha", 202, "ok", None) in hops, hops
        assert hops[-1] == ("json", 200, "ok", None), hops
        reqs = [r for r in srv.state.requests if r.get("backend") == "searxng" and "__solve_me__" in r["q"]]
        assert reqs[-1]["ua"] == "Mozilla/5.0 SolverUA" and "tw_clear=ok" in reqs[-1]["cookie"], reqs[-1]
        inp = json.loads(Path(logpath).read_text(encoding="utf-8"))
        assert inp["status"] == 202 and inp["mode"] == "http" and inp["timeout_ms"] == 3000, inp
        assert "Human verification" in inp["html"] and inp["user_agent"], inp

    @test("built-in ArvanCloud pure-HTTP CAPTCHA helper decodes and replays cookies")
    def _():
        helper = str(ROOT / "triweb_captcha.py")
        q = "goose programming language aardappel __arvan__"
        doc, _ = ok_doc(["query", q, "--backends", "searxng", "--searxng-url", sx,
                         "--top", "1", "--retries", "0", "--cache-ttl", "0"],
                        {"TRIWEB_CAPTCHA_HELPER": helper, "TRIWEB_PYTHON": sys.executable})
        assert doc["results"][0]["url"] == "https://github.com/aardappel/goose", doc["results"][0]
        assert doc["stats"]["captcha_solved"] == 1 and doc["stats"]["captcha_mode"] == "auto", doc["stats"]
        ch = [h for h in doc["hops"] if h["stage"] == "captcha"]
        assert len(ch) == 1 and ch[0]["outcome"] == "ok" and "arvancloud-http" in ch[0]["message"], ch
        reqs = [r for r in srv.state.requests if r.get("backend") == "searxng" and "__arvan__" in r["q"]]
        assert "__arcsjs=2" in reqs[-1]["cookie"] and "__arcsjsc=ab" in reqs[-1]["cookie"], reqs[-1]

    @test("CAPTCHA token replay into DDG HTML form (recaptcha response)")
    def _():
        helper = make_helper("helper_token.py", """
import json, sys
json.load(sys.stdin)
print(json.dumps({"ok": True, "solver": "fake-token", "cookie": "", "user_agent": "",
                  "token": "tok123", "error": ""}))
""")
        env = dict(ddg_env)
        env["TRIWEB_CAPTCHA_HELPER"] = helper
        q = "goose programming language aardappel __solve_token__"
        doc, _ = ok_doc(["query", q, "--backends", "ddg_html", "--retries", "0", "--top", "1",
                         "--cache-ttl", "0"], env)
        assert doc["results"][0]["url"] == "https://github.com/aardappel/goose", doc["results"][0]
        assert doc["stats"]["captcha_solved"] == 1, doc["stats"]
        reqs = [r for r in srv.state.requests if r.get("backend") == "ddg_html" and "__solve_token__" in r["q"]]
        assert reqs[-1]["token"] == "tok123", reqs[-1]
        html_hops = [h for h in doc["hops"] if h["stage"] == "html"]
        assert html_hops[0]["status"] == 202 and html_hops[-1]["status"] == 200 and html_hops[-1]["outcome"] == "ok", html_hops
        assert any(h["stage"] == "captcha" and h["outcome"] == "ok" for h in doc["hops"]), doc["hops"]

    @test("CAPTCHA helper failure, timeout and --captcha off are bounded and typed")
    def _():
        failing = make_helper("helper_fail.py", """
import json, sys
json.load(sys.stdin)
print(json.dumps({"ok": False, "solver": "", "cookie": "", "user_agent": "",
                  "token": "", "error": "no solver configured"}))
""")
        doc, _ = err_doc(["query", "__202__", "--backends", "searxng", "--searxng-url", sx,
                          "--retries", "0", "--cache-ttl", "0", "--captcha", "auto",
                          "--captcha-timeout", "2000"], "CAPTCHA",
                         {"TRIWEB_CAPTCHA_HELPER": failing})
        assert doc["stats"]["captcha_solved"] == 0, doc["stats"]
        ch = [h for h in doc["hops"] if h["stage"] == "captcha"]
        assert len(ch) == 1 and ch[0]["outcome"] == "error" and "captcha solver failed: no solver configured" in ch[0]["message"], ch
        sleeping = make_helper("helper_sleep.py", """
import json, sys, time
json.load(sys.stdin)
time.sleep(5)
print(json.dumps({"ok": True, "solver": "late", "cookie": "x=1", "user_agent": "", "token": "", "error": ""}))
""")
        doc2, wall = err_doc(["query", "__202__", "--backends", "searxng", "--searxng-url", sx,
                              "--retries", "0", "--cache-ttl", "0", "--captcha", "auto",
                              "--captcha-timeout", "300", "--max-time", "3000"], "CAPTCHA",
                             {"TRIWEB_CAPTCHA_HELPER": sleeping}, timeout=8)
        assert wall < 2.0, f"captcha timeout should be bounded, took {wall:.2f}s"
        assert doc2["stats"]["captcha_solved"] == 0, doc2["stats"]
        ch2 = [h for h in doc2["hops"] if h["stage"] == "captcha"]
        assert len(ch2) == 1 and ch2[0]["outcome"] == "error" and "captcha helper timed out" in ch2[0]["message"], ch2
        logpath = str(Path(TMP_HOME) / "helper_off_log.json")
        offenv = {"TRIWEB_CAPTCHA_HELPER": failing, "TRIWEB_TEST_HELPER_LOG": logpath}
        doc3, _ = err_doc(["query", "__202__", "--backends", "searxng", "--searxng-url", sx,
                           "--retries", "0", "--cache-ttl", "0", "--captcha", "off"], "CAPTCHA", offenv)
        assert doc3["stats"]["captcha_mode"] == "off" and doc3["stats"]["captcha_solved"] == 0, doc3["stats"]
        assert not any(h["stage"] == "captcha" for h in doc3["hops"]), doc3["hops"]
        assert not Path(logpath).exists(), "helper must not be invoked with --captcha off"

    def gquery(q, cache, space="default", extra=None, env=None):
        e = {"TRIWEB_HEALTH": "0"}
        if env:
            e.update(env)
        args = ["query", q, "--graph", "on", "--graph-space", space,
                "--backends", "searxng", "--searxng-url", sx, "--top", "4",
                "--retries", "0", "--cache-dir", cache]
        if extra:
            args.extend(extra)
        return ok_doc(args, e)

    @test("graph query ingestion: opt-in persistence, proof fields, dedup and JSONL summary")
    def _():
        ws = Path(tempfile.mkdtemp(prefix="graph-ingest-", dir=TMP_HOME))
        cache = str(ws / "cache")
        ge = {"TRIWEB_HEALTH": "0"}
        common = ["--backends", "searxng", "--searxng-url", sx, "--top", "4", "--retries", "0"]
        # Default is off: no graph field, no graph directory, result contract unchanged.
        rc, raw, err, wall = run_raw(["query", "goose programming language aardappel", *common,
                                      "--cache-ttl", "0", "--cache-dir", cache], ge)
        doc = json.loads(raw)
        assert rc == 0 and doc["schema"] == "triweb.result.v1" and "graph" not in doc
        assert not (Path(cache) / "graph").exists()

        doc, _ = ok_doc(["query", "alpha beta acquisition", "--graph", "on", "--graph-space", "test",
                         *common, "--cache-dir", cache], ge)
        g = doc["graph"]
        assert g["enabled"] is True and g["space"] == "test"
        assert g["events_added"] == 4 and g["edges"] == 1 and len(g["new_edges"]) == 1, g
        ne = g["new_edges"][0]
        assert (ne["subject"], ne["predicate"], ne["object"]) == ("Alpha Corp", "acquired", "Beta Inc"), ne
        assert ne["confidence"] == "corroborated" and ne["id"].startswith("e_"), ne
        assert ne["backend"] == "searxng" and ne["source_family"], ne
        p = Path(cache) / "graph" / "test" / "events.jsonl"
        assert p.exists() and oct(p.stat().st_mode & 0o777) == "0o600", p
        rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        assert len(rows) == 4, rows
        fx = mock_server.FIXTURES["alpha beta acquisition"]
        texts = [x["title"] + " " + x["content"] for x in fx["results"]]
        for r in rows:
            assert r["id"] == ne["id"] and r["kind"] == "relation", r
            assert r["subject_key"] == "alpha corp" and r["object_key"] == "beta inc", r
            assert r["predicate"] == "acquired" and r["quote"], r
            assert r["source_url"].startswith("https://news") and r["host"] in ("news1.example.com", "news2.example.org"), r
            assert r["backend"] == "searxng" and r["family"], r
            assert r["query"] == "alpha beta acquisition" and r["origin"] == "snippet", r
            assert r["observed_at"] > 0 and r["expires_at"] == 0 and r["pub_year"] == 2026, r
            assert r["obs"] and any(r["quote"] in t for t in texts), (r["quote"], texts)

        # Re-running the same query dedups observations (and graph mode bypasses the response cache).
        doc2, _ = ok_doc(["query", "alpha beta acquisition", "--graph", "on", "--graph-space", "test",
                          *common, "--cache-dir", cache], ge)
        assert doc2["stats"]["cached"] is False
        assert doc2["graph"]["events_added"] == 0 and doc2["graph"]["new_edges"] == [], doc2["graph"]
        st, _ = graph_doc(["graph", "stats", "--graph-space", "test", "--cache-dir", cache], ge)
        s = st["stats"]
        assert (s["nodes"], s["edges"], s["corroborated_edges"], s["single_source_edges"]) == (2, 1, 1, 0), s
        assert (s["contradictions"], s["sources"], s["queries"], s["total_events"], s["corrupt_lines"]) == (0, 2, 1, 4, 0), s

        # Graph off leaves the graph untouched.
        doc3, _ = ok_doc(["query", "delta labs ceo", "--graph", "off", *common,
                          "--cache-ttl", "0", "--cache-dir", cache], ge)
        assert "graph" not in doc3
        st2, _ = graph_doc(["graph", "stats", "--graph-space", "test", "--cache-dir", cache], ge)
        assert st2["stats"]["total_events"] == 4

        # JSONL meta line carries the graph summary.
        rc, raw, err, wall = run_raw(["query", "delta labs ceo", "--graph", "on", "--graph-space", "jsonl",
                                      "--jsonl", *common, "--cache-dir", cache], ge)
        assert rc == 0, (rc, raw, err)
        lines = [json.loads(x) for x in raw.splitlines() if x.strip()]
        meta = lines[0]
        assert meta["type"] == "meta" and meta["schema"] == "triweb.result.v1", meta
        assert meta["graph"]["enabled"] is True and meta["graph"]["space"] == "jsonl", meta["graph"]
        assert meta["graph"]["events_added"] == 2 and len(meta["graph"]["new_edges"]) == 2, meta["graph"]
        assert all(x["type"] == "result" for x in lines[1:]) and len(lines) == 3, [x["type"] for x in lines]
        assert {e["confidence"] for e in meta["graph"]["new_edges"]} == {"contested"}

    @test("graph cross-query memory: aliases, expand/path/explain and relation filters")
    def _():
        ws = Path(tempfile.mkdtemp(prefix="graph-memory-", dir=TMP_HOME))
        cache = str(ws / "cache")
        ge = {"TRIWEB_HEALTH": "0"}
        for q in ("alpha beta acquisition", "beta epsilon partnership", "gamma holdings alias acquisition"):
            gquery(q, cache, "team", env=ge)
        st, _ = graph_doc(["graph", "entities", "--graph-space", "team", "--cache-dir", cache], ge)
        names = {e["name"] for e in st["result"]["entities"]}
        assert names == {"Alpha Corp", "Beta Inc", "Epsilon AI", "Gamma Holdings", "Gamma AI", "Omega Labs"}, names
        assert all(e["key"] == e["key"].lower() for e in st["result"]["entities"])
        lim, _ = graph_doc(["graph", "entities", "--graph-space", "team", "--limit", "2", "--cache-dir", cache], ge)
        assert len(lim["result"]["entities"]) == 2 and lim["result"]["truncated"] is True

        exp, _ = graph_doc(["graph", "expand", "Alpha Corp", "--graph-space", "team", "--depth", "2",
                            "--limit", "20", "--evidence", "--cache-dir", cache], ge)
        r = exp["result"]
        assert r["entity"] == "Alpha Corp" and r["truncated"] is False, r
        assert set(r["nodes"]) == {"Alpha Corp", "Beta Inc", "Epsilon AI"}, r["nodes"]
        preds = [e["predicate"] for e in r["edges"]]
        assert sorted(preds) == ["acquired", "partnered_with"], preds
        for e in r["edges"]:
            for k in ("id", "subject", "predicate", "object", "quote", "source_url", "source_host",
                      "source_family", "backend", "origin", "observed_at", "observed_at_iso", "age_days",
                      "pub_year", "confidence", "status", "freshness", "observation_count", "evidence"):
                assert k in e, (k, e)
            assert e["backend"] == "searxng" and e["source_family"], e
            assert e["status"] == "supported" and e["freshness"] == "fresh", e
            assert e["quote"] and e["source_url"].startswith("https://") and e["evidence"], e
            for ev in e["evidence"]:
                assert ev["obs"] and ev["source_url"] and ev["source_host"] and ev["source_family"] and ev["backend"] == "searxng", ev
                assert ev["origin"] in ("snippet", "page") and ev["quote"] and ev["observed_at"] > 0, ev
        acq = [e for e in r["edges"] if e["predicate"] == "acquired"][0]
        assert acq["confidence"] == "corroborated" and acq["observation_count"] == 4, acq
        rel, _ = graph_doc(["graph", "expand", "Beta Inc", "--graph-space", "team", "--relations", "partnered_with",
                            "--cache-dir", cache], ge)
        assert [e["predicate"] for e in rel["result"]["edges"]] == ["partnered_with"], rel["result"]

        pth, _ = graph_doc(["graph", "path", "alpha corp.", "epsilon ai", "--graph-space", "team",
                            "--evidence", "--cache-dir", cache], ge)
        assert pth["found"] is True and pth["max_hops"] == 3, pth
        one = pth["paths"][0]
        assert one["hop_count"] == 2 and one["nodes"] == ["Alpha Corp", "Beta Inc", "Epsilon AI"], one
        assert [(e["subject"], e["predicate"], e["object"], e["traversal"]) for e in one["edges"]] == [
            ("Alpha Corp", "acquired", "Beta Inc", "forward"),
            ("Beta Inc", "partnered_with", "Epsilon AI", "forward"),
        ], one["edges"]
        assert all(e["evidence"] for e in one["edges"])
        nf, _ = graph_doc(["graph", "path", "Alpha Corp", "Epsilon AI", "--graph-space", "team",
                           "--relations", "partnered_with", "--cache-dir", cache], ge)
        assert nf["found"] is False and nf["paths"] == [], nf
        same, _ = graph_doc(["graph", "path", "Beta Inc", "Beta Inc", "--graph-space", "team", "--cache-dir", cache], ge)
        assert same["found"] is True and same["paths"][0]["hop_count"] == 0 and same["paths"][0]["edges"] == []

        alias, _ = graph_doc(["graph", "path", "Gamma AI", "Omega Labs", "--graph-space", "team",
                              "--evidence", "--cache-dir", cache], ge)
        assert alias["found"] is True, alias
        ap = alias["paths"][0]
        assert ap["nodes"] == ["Gamma AI", "Gamma Holdings", "Omega Labs"], ap
        assert [(e["predicate"], e["traversal"]) for e in ap["edges"]] == [("same_as", "reverse"), ("acquired", "forward")], ap["edges"]
        eid = ap["edges"][0]["id"]
        ex, _ = graph_doc(["graph", "explain", eid, "--graph-space", "team", "--cache-dir", cache], ge)
        assert ex["found"] is True and ex["edge"]["id"] == eid and ex["edge"]["predicate"] == "same_as", ex
        assert ex["edge"]["evidence"] and ex["edge"]["backend"] == "searxng", ex["edge"]
        graph_err_doc(["graph", "explain", "e_0000000000000000", "--graph-space", "team", "--cache-dir", cache],
                      "NOT_FOUND", ge)

    @test("graph contradictions, diff ledger, export, forget and corrupt-line tolerance")
    def _():
        ws = Path(tempfile.mkdtemp(prefix="graph-ledger-", dir=TMP_HOME))
        cache = str(ws / "cache")
        ge = {"TRIWEB_HEALTH": "0"}
        doc, _ = gquery("delta labs ceo", cache, "ledger", env=ge)
        ne = doc["graph"]["new_edges"]
        assert len(ne) == 2 and {e["confidence"] for e in ne} == {"contested"}, ne
        st, _ = graph_doc(["graph", "stats", "--graph-space", "ledger", "--cache-dir", cache], ge)
        s = st["stats"]
        assert (s["nodes"], s["edges"], s["relation_observations"], s["contradictions"]) == (3, 2, 2, 1), s
        assert s["corroborated_edges"] == 0 and s["single_source_edges"] == 2 and s["sources"] == 2, s

        con, _ = graph_doc(["graph", "contradictions", "--graph-space", "ledger", "--evidence", "--cache-dir", cache], ge)
        cs = con["result"]["contradictions"]
        assert len(cs) == 1 and cs[0]["reason"] == "functional_relation_conflict", cs
        a, b = cs[0]["edge_a"], cs[0]["edge_b"]
        assert {a["subject"], b["subject"]} == {"Alice Smith", "Bob Jones"} and a["object"] == b["object"] == "Delta Labs", cs
        assert a["id"] != b["id"] and a["status"] == b["status"] == "contradicted", cs
        assert a["confidence"] == b["confidence"] == "contested" and a["evidence"] and b["evidence"], cs
        assert a["predicate"] == b["predicate"] == "ceo_of", cs

        diff, _ = graph_doc(["graph", "diff", "--graph-space", "ledger", "--since", "2020-01-01",
                             "--limit", "1", "--evidence", "--cache-dir", cache], ge)
        dr = diff["result"]
        assert dr["since"] == 1577836800 and dr["new_observations"] == 2 and len(dr["changes"]) == 1, dr
        assert dr["changes"][0]["evidence"], dr["changes"][0]
        diff2, _ = graph_doc(["graph", "diff", "--graph-space", "ledger", "--evidence", "--cache-dir", cache], ge)
        assert diff2["result"]["new_observations"] == 2 and len(diff2["result"]["changes"]) == 2, diff2
        graph_err_doc(["graph", "diff", "--graph-space", "ledger", "--since", "not-a-date", "--cache-dir", cache],
                      "USAGE", ge)

        p = Path(cache) / "graph" / "ledger" / "events.jsonl"
        with p.open("a", encoding="utf-8") as fh:
            fh.write("{broken json line\n")
        cst, _ = graph_doc(["graph", "stats", "--graph-space", "ledger", "--cache-dir", cache], ge)
        assert cst["stats"]["corrupt_lines"] == 1 and cst["stats"]["edges"] == 2, cst["stats"]

        rc, raw, err, wall = run_raw(["graph", "export", "--graph-space", "ledger", "--cache-dir", cache,
                                      "--format", "jsonl"], ge)
        assert rc == 0, (rc, raw, err)
        rows = [json.loads(x) for x in raw.splitlines() if x.strip()]
        assert len(rows) == 2 and all(r["kind"] == "relation" and r["backend"] == "searxng" for r in rows), rows
        for r in rows:
            for k in ("id", "obs", "kind", "subject", "subject_key", "predicate", "object", "object_key",
                      "quote", "source_url", "host", "backend", "family", "query", "origin", "observed_at",
                      "expires_at", "pub_year"):
                assert k in r, (k, r)
        expj, _ = graph_doc(["graph", "export", "--graph-space", "ledger", "--cache-dir", cache,
                             "--format", "json"], ge)
        assert expj["action"] == "export" and expj["format"] == "json" and expj["events"] == rows, expj
        rc, raw, err, wall = run_raw(["graph", "export", "--graph-space", "ledger", "--cache-dir", cache,
                                      "--format", "mermaid"], ge)
        assert rc == 0 and "graph LR" in raw and "Alice Smith" in raw and "Bob Jones" in raw and "ceo_of" in raw, raw
        rc, raw, err, wall = run_raw(["graph", "export", "--graph-space", "ledger", "--cache-dir", cache], ge)
        assert rc == 0 and len([x for x in raw.splitlines() if x.strip()]) == 2, raw

        gquery("alpha beta acquisition", cache, "other", env=ge)
        fg, _ = graph_doc(["graph", "forget", "--graph-space", "ledger", "--cache-dir", cache], ge)
        assert fg["action"] == "forget" and fg["removed_events"] == 2, fg
        z, _ = graph_doc(["graph", "stats", "--graph-space", "ledger", "--cache-dir", cache], ge)
        assert z["stats"]["total_events"] == 0 and z["stats"]["edges"] == 0, z["stats"]
        o, _ = graph_doc(["graph", "stats", "--graph-space", "other", "--cache-dir", cache], ge)
        assert o["stats"]["edges"] == 1 and o["stats"]["total_events"] == 4, o["stats"]

    @test("graph connect local-first, web fallback, negative evidence TTL and refresh")
    def _():
        ws = Path(tempfile.mkdtemp(prefix="graph-connect-", dir=TMP_HOME))
        cache = str(ws / "cache")
        ge = {"TRIWEB_HEALTH": "0"}
        for q in ("alpha beta acquisition", "beta epsilon partnership"):
            gquery(q, cache, "net", env=ge)
        base_args = ["graph", "connect", "--graph-space", "net", "--cache-dir", cache]

        before = len(srv.state.requests)
        local, _ = graph_doc(base_args + ["Alpha Corp", "Epsilon AI", "--evidence"], ge)
        assert local["connected"] is True and local["source"] == "graph" and local["web_requests"] == 0, local
        assert len(srv.state.requests) == before, "local graph connect must not issue web requests"
        assert local["paths"][0]["hop_count"] == 2
        assert [e["predicate"] for e in local["paths"][0]["edges"]] == ["acquired", "partnered_with"]
        assert all(e["evidence"] for e in local["paths"][0]["edges"])

        before = len(srv.state.requests)
        web, _ = graph_doc(base_args + ["Zeta Corp", "Tau Labs", "--backends", "searxng",
                                        "--searxng-url", sx, "--retries", "0", "--evidence"], ge)
        assert web["connected"] is True and web["source"] == "web" and web["web_requests"] >= 1, web
        assert len(srv.state.requests) > before
        assert web["search"]["ok"] is True and web["search"]["events_added"] >= 1 and web["negative_evidence"] is False, web
        pe = web["paths"][0]["edges"][0]
        assert (pe["subject"], pe["predicate"], pe["object"]) == ("Zeta Corp", "partnered_with", "Tau Labs"), pe
        assert "partnered with" in pe["quote"] and pe["backend"] == "searxng" and pe["evidence"], pe
        cached, _ = graph_doc(base_args + ["Zeta Corp", "Tau Labs"], ge)
        assert cached["connected"] is True and cached["source"] == "graph" and cached["web_requests"] == 0, cached

        before = len(srv.state.requests)
        neg, _ = graph_doc(base_args + ["Novel One", "Unseen Two", "--backends", "searxng",
                                        "--searxng-url", sx, "--retries", "0"], ge)
        now = int(time.time())
        assert neg["connected"] is False and neg["source"] == "web" and neg["negative_evidence"] is True, neg
        assert neg["search"]["ok"] is True and len(srv.state.requests) > before, neg
        exp1 = neg["negative_expires_at"]
        assert now + 86000 <= exp1 <= now + 86600, exp1
        before = len(srv.state.requests)
        negc, _ = graph_doc(base_args + ["Novel One", "Unseen Two"], ge)
        assert negc["source"] == "negative_cache" and negc["negative_evidence"] is True and negc["web_requests"] == 0, negc
        assert negc["negative_expires_at"] == exp1 and len(srv.state.requests) == before

        # Expire the negative receipt on disk, verify stats/export exclusion and refresh with a short TTL.
        p = Path(cache) / "graph" / "net" / "events.jsonl"
        rows = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
        expired = 0
        for r in rows:
            if r["kind"] == "no_evidence":
                r["expires_at"] = 1
                expired += 1
        assert expired == 1, rows
        p.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows), encoding="utf-8")
        st, _ = graph_doc(["graph", "stats", "--graph-space", "net", "--cache-dir", cache], ge)
        assert st["stats"]["negative_evidence"] == 0 and st["stats"]["expired_negative_evidence"] == 1, st["stats"]
        rc, raw, err, wall = run_raw(["graph", "export", "--graph-space", "net", "--cache-dir", cache,
                                      "--format", "jsonl"], ge)
        exp_lines = [json.loads(x) for x in raw.splitlines() if x.strip()]
        assert rc == 0 and len(exp_lines) == 6, raw
        assert all(x["kind"] == "relation" and x["source_url"] for x in exp_lines), exp_lines
        before = len(srv.state.requests)
        shorte = dict(ge, TRIWEB_GRAPH_NEGATIVE_TTL="60")
        ref, _ = graph_doc(base_args + ["Novel One", "Unseen Two", "--backends", "searxng",
                                        "--searxng-url", sx, "--retries", "0"], shorte)
        now = int(time.time())
        assert ref["source"] == "web" and ref["negative_evidence"] is True and len(srv.state.requests) > before, ref
        assert now + 50 <= ref["negative_expires_at"] <= now + 125, ref["negative_expires_at"]
        before = len(srv.state.requests)
        refc, _ = graph_doc(base_args + ["Novel One", "Unseen Two"], ge)
        assert refc["source"] == "negative_cache" and refc["negative_expires_at"] == ref["negative_expires_at"], refc
        assert len(srv.state.requests) == before
        st2, _ = graph_doc(["graph", "stats", "--graph-space", "net", "--cache-dir", cache], ge)
        assert st2["stats"]["negative_evidence"] == 1 and st2["stats"]["expired_negative_evidence"] == 1, st2["stats"]

    @test("graph page extraction evidence and graph CLI/env validation")
    def _():
        ws = Path(tempfile.mkdtemp(prefix="graph-page-", dir=TMP_HOME))
        cache = str(ws / "cache")
        ge = {"TRIWEB_HEALTH": "0"}
        doc, _ = gquery("graph page evidence test", cache, "pages", extra=["--extract", "1"], env=ge)
        assert doc["results"][0]["page"]["ok"] is True, doc["results"][0]
        ne = doc["graph"]["new_edges"]
        assert len(ne) == 2 and {e["subject"] for e in ne} == {"Nova Systems"} and {e["predicate"] for e in ne} == {"acquired", "same_as"}, ne
        exp, _ = graph_doc(["graph", "expand", "Nova Systems", "--graph-space", "pages", "--evidence",
                            "--cache-dir", cache], ge)
        page_text = doc["results"][0]["page"]["text"]
        assert len(exp["result"]["edges"]) == 2
        for e in exp["result"]["edges"]:
            assert e["origin"] == "page" and e["backend"] == "searxng", e
            assert e["source_url"].endswith("/graphpage") and e["source_host"] == "127.0.0.1", e
            assert e["source_family"] and e["quote"] in page_text and e["observation_count"] == 1, e
            assert e["evidence"][0]["origin"] == "page" and e["evidence"][0]["backend"] == "searxng", e

        # Env-driven opt-in and cache/space selection.
        ecache = str(ws / "envcache")
        env = {"TRIWEB_GRAPH": "on", "TRIWEB_GRAPH_SPACE": "envspace", "TRIWEB_CACHE_DIR": ecache,
               "TRIWEB_HEALTH": "0"}
        edoc, _ = ok_doc(["query", "alpha beta acquisition", "--backends", "searxng", "--searxng-url", sx,
                          "--top", "4", "--retries", "0"], env)
        assert edoc["graph"]["enabled"] is True and edoc["graph"]["space"] == "envspace", edoc["graph"]
        assert (Path(ecache) / "graph" / "envspace" / "events.jsonl").exists()
        err_doc(["query", "alpha", "--backends", "searxng", "--searxng-url", sx, "--retries", "0"],
                "USAGE", {"TRIWEB_GRAPH": "maybe"})
        err_doc(["query", "alpha", "--backends", "searxng", "--searxng-url", sx, "--retries", "0"],
                "USAGE", {"TRIWEB_GRAPH_SPACE": "bad space"})

        # Typed graph USAGE errors across actions/options.
        bad = [
            ["graph"],
            ["graph", "bogus"],
            ["graph", "expand"],
            ["graph", "path", "A"],
            ["graph", "stats", "extra"],
            ["graph", "stats", "--graph-space", "../evil", "--cache-dir", cache],
            ["graph", "stats", "--graph-space", "bad space", "--cache-dir", cache],
            ["graph", "expand", "A", "--depth", "4", "--cache-dir", cache],
            ["graph", "path", "A", "B", "--max-hops", "0", "--cache-dir", cache],
            ["graph", "stats", "--limit", "0", "--cache-dir", cache],
            ["graph", "stats", "--format", "xml", "--cache-dir", cache],
            ["graph", "connect", "A", "B", "--budget-ms", "50", "--cache-dir", cache],
            ["graph", "connect", "A", "B", "--backends", "bogus", "--cache-dir", cache],
            ["graph", "stats", "--unknown", "--cache-dir", cache],
            ["graph", "connect", "A", "B", "--backends", "searxng", "--searxng-url", sx, "--retries", "9", "--cache-dir", cache],
        ]
        for args in bad:
            graph_err_doc(args, "USAGE", ge)

    @test("version and help do not require network")
    def _():
        rc, out, err, wall = run_raw(["version"])
        assert rc == 0 and "triweb 1.6" in out, (rc, out)
        rc, out, err, wall = run_raw(["help"])
        assert rc == 0 and "--backends" in out and "--max-time" in out and "youtube" in out
        assert "mwmbl" in out and "wikipedia" in out, out
        assert "--tls-profile" in out and "--captcha" in out and "--captcha-timeout" in out, out
        assert "--graph" in out and "--graph-space" in out and "graph connect" in out and "graph contradictions" in out, out

    srv.shutdown()
    shutil.rmtree(TMP_HOME, ignore_errors=True)
    print(f"\n{passed}/{passed + failed} tests passed")
    if failures:
        print("FAILURES:")
        for f in failures:
            print(" -", f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
