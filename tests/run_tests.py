#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Deterministic integration/correctness suite for triweb.

Runs the compiled Goose binary against tests/mock_server.py.  The suite covers:
- 12 queries with known expected top results (including non-ASCII queries)
- empty results, malformed bodies, timeout, HTTP 202, 403, 429, 500
- hard wall-clock cap, retries with header-profile rotation
- DDG HTML vqd flow, DDG Lite flow, redirect/tracking canonicalisation
- cascade order SearXNG -> DDG HTML -> DDG Lite and exhausted-cascade typing
- triangulation across source families and backends, domain filter, JSONL, caps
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
        assert isinstance(r["corroborated"], bool)
        assert r["confidence_label"] in ("high", "medium", "low")
        pv = r["provenance"]
        assert pv["host"] and pv["publisher"] and pv["evidence"], pv
        assert pv["canonical_url"].startswith("https://")
        for ev in pv["evidence"]:
            assert ev["backend"] in ("searxng", "ddg_html", "ddg_lite")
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
    }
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
        assert doc["hops"][0]["stage"] == "lite" and doc["hops"][0]["status"] == 200
        assert doc["triangulation"]["backends_used"] == ["ddg_lite"]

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

    @test("cascade: no SearXNG -> DDG HTML")
    def _():
        doc, _ = ok_doc(["query", "goose programming language aardappel", "--backends", "auto", "--retries", "0", "--top", "2"], ddg_env)
        assert doc["results"][0]["url"] == "https://github.com/aardappel/goose"
        hops = [(h["backend"], h["outcome"]) for h in doc["hops"]]
        assert hops[0] == ("searxng", "skipped"), hops
        assert ("ddg_html", "ok") in hops and not any(b == "ddg_lite" for b, _ in hops), hops
        assert doc["triangulation"]["backends_used"] == ["ddg_html"]

    @test("cascade: SearXNG 429 -> DDG HTML succeeds")
    def _():
        env = dict(ddg_env)
        doc, _ = ok_doc(["query", "goose programming language aardappel __searx_fail__", "--backends", "auto",
                         "--searxng-url", sx, "--retries", "0", "--top", "2"], env)
        assert doc["results"][0]["url"] == "https://github.com/aardappel/goose"
        assert doc["hops"][0]["backend"] == "searxng" and doc["hops"][0]["error"] == "RATE_LIMITED"
        assert any(h["backend"] == "ddg_html" and h["outcome"] == "ok" for h in doc["hops"])
        assert doc["triangulation"]["backends_used"] == ["ddg_html"]
        assert doc["triangulation"]["backends_failed"] == ["searxng"]

    @test("cascade: SearXNG 429 -> DDG HTML 202 -> DDG Lite succeeds")
    def _():
        doc, _ = ok_doc(["query", "goose programming language aardappel __searx_fail__ __html_fail__", "--backends", "auto",
                         "--searxng-url", sx, "--retries", "0", "--top", "2"], ddg_env)
        assert doc["results"][0]["url"] == "https://github.com/aardappel/goose"
        assert doc["triangulation"]["backends_used"] == ["ddg_lite"]
        errs = [h for h in doc["hops"] if h["outcome"] != "ok" and h["outcome"] != "skipped"]
        assert len(errs) >= 2 and any(h["error"] == "CAPTCHA" for h in errs)

    @test("cascade exhausted => typed aggregate error (CAPTCHA priority)")
    def _():
        doc, _ = err_doc(["query", "goose programming language aardappel __searx_fail__ __html_fail__ __lite_fail__",
                          "--backends", "auto", "--searxng-url", sx, "--retries", "0"], "CAPTCHA", ddg_env)
        backends = [h["backend"] for h in doc["hops"]]
        assert "searxng" in backends and "ddg_html" in backends and "ddg_lite" in backends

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
                     ["query", "x", "--retries", "9"], ["query", "x", "--unknown"], ["bogus", "x"]):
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

    @test("version and help do not require network")
    def _():
        rc, out, err, wall = run_raw(["version"])
        assert rc == 0 and "triweb" in out, (rc, out)
        rc, out, err, wall = run_raw(["help"])
        assert rc == 0 and "--backends" in out and "--max-time" in out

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
