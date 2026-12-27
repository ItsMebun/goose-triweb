#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Deterministic local mock for SearXNG JSON, DDG vqd+HTML, DDG Lite, YouTube,
Mwmbl and Wikipedia search endpoints.

Used by tests/run_tests.py to exercise parsing, error mapping, retries,
canonicalisation, cascade order and triangulation without the public internet.
The tool points at this server through --searxng-url and the documented
TRIWEB_*_URL endpoint overrides.
"""
from __future__ import annotations

import html
import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VQD = "4-1234567890-abcdef"

# Each fixture has a known expected top result.  The first block doubles as the
# 12-query correctness fixture with exact expected top titles/URLs.
FIXTURES: dict[str, dict] = {
    "goose programming language aardappel": {
        "top": "https://github.com/aardappel/goose",
        "top_title": "aardappel/goose: The Goose Programming Language - GitHub",
        "results": [
            {"title": "aardappel/goose: The Goose Programming Language - GitHub",
             "url": "https://github.com/aardappel/goose",
             "content": "The Goose Programming Language. A memory-safe systems language with no GC.",
             "engines": ["duckduckgo", "google cse"], "publishedDate": "2026-01-01T00:00:00Z"},
            {"title": "The Goose Programming Language · Goose",
             "url": "https://aardappel.github.io/goose/",
             "content": "Official Goose language home: features, install, build and documentation.",
             "engines": ["google cse"], "publishedDate": "2025-06-01T00:00:00Z"},
            {"title": "goose/docs/reference.md at master · aardappel/goose",
             "url": "https://github.com/aardappel/goose/blob/master/docs/reference.md",
             "content": "Goose language reference: syntax, extern fn, builders and arrays.",
             "engines": ["duckduckgo"], "publishedDate": "2026-02-01T00:00:00Z"},
            {"title": "Goose language tutorial",
             "url": "https://example.org/goose-tutorial",
             "content": "A tutorial for the Goose systems programming language by aardappel.",
             "engines": ["bing"], "publishedDate": "2020-01-01T00:00:00Z"},
        ],
    },
    "python official documentation": {
        "top": "https://docs.python.org/3",
        "top_title": "Python 3 Documentation",
        "results": [
            {"title": "Python 3 Documentation", "url": "https://docs.python.org/3/",
             "content": "Official Python documentation: tutorial, library reference, language reference.",
             "engines": ["duckduckgo", "google cse"], "publishedDate": "2026-03-01"},
            {"title": "Python Documentation", "url": "https://www.python.org/doc/",
             "content": "Python documentation index on python.org.", "engines": ["google cse"]},
            {"title": "Evil Python mirror", "url": "https://evilpython.org/doc",
             "content": "Unrelated unofficial mirror, not python.org.", "engines": ["bing"]},
        ],
    },
    "rust ownership borrow checker": {
        "top": "https://doc.rust-lang.org/book/ch04-00-understanding-ownership.html",
        "top_title": "Understanding Ownership - The Rust Programming Language",
        "results": [
            {"title": "Understanding Ownership - The Rust Programming Language",
             "url": "https://doc.rust-lang.org/book/ch04-00-understanding-ownership.html",
             "content": "Ownership and the borrow checker in Rust, explained in the official Rust book.",
             "engines": ["duckduckgo", "google cse"], "publishedDate": "2024-10-01"},
            {"title": "Borrowing - Rust By Example", "url": "https://doc.rust-lang.org/rust-by-example/scope/borrow.html",
             "content": "Rust borrowing examples with the borrow checker.", "engines": ["google cse"]},
        ],
    },
    "rfc 9110 http semantics": {
        "top": "https://rfc-editor.org/rfc/rfc9110.html",
        "top_title": "RFC 9110: HTTP Semantics",
        "results": [
            {"title": "RFC 9110: HTTP Semantics", "url": "https://www.rfc-editor.org/rfc/rfc9110.html",
             "content": "HTTP Semantics request for comments 9110 from the RFC Editor.",
             "engines": ["duckduckgo", "google cse"], "publishedDate": "2022-06-01"},
            {"title": "HTTP Semantics draft", "url": "https://datatracker.ietf.org/doc/draft-ietf-httpbis-semantics/",
             "content": "IETF datatracker draft for HTTP semantics.", "engines": ["bing"]},
        ],
    },
    "wikipedia ada lovelace": {
        "top": "https://en.wikipedia.org/wiki/Ada_Lovelace",
        "top_title": "Ada Lovelace - Wikipedia",
        "results": [
            {"title": "Ada Lovelace - Wikipedia", "url": "https://en.wikipedia.org/wiki/Ada_Lovelace",
             "content": "Ada Lovelace was an English mathematician and writer, chiefly known for work on Charles Babbage's Analytical Engine.",
             "engines": ["duckduckgo", "google cse", "wikipedia"], "publishedDate": "2026-01-15"},
            {"title": "Ada Lovelace | Biography", "url": "https://www.britannica.com/biography/Ada-Lovelace",
             "content": "Ada Lovelace biography from Britannica.", "engines": ["bing"]},
        ],
    },
    "linux kernel official website": {
        "top": "https://kernel.org/",
        "top_title": "The Linux Kernel Archives",
        "results": [
            {"title": "The Linux Kernel Archives", "url": "https://www.kernel.org/",
             "content": "Official Linux kernel website and source archives.", "engines": ["duckduckgo", "google cse"]},
            {"title": "Linux kernel - Wikipedia", "url": "https://en.wikipedia.org/wiki/Linux_kernel",
             "content": "The Linux kernel is a free and open-source kernel.", "engines": ["wikipedia"]},
        ],
    },
    "opencode plugin documentation": {
        "top": "https://opencode.ai/docs/build/plugins",
        "top_title": "Plugins | OpenCode",
        "results": [
            {"title": "Plugins | OpenCode", "url": "https://opencode.ai/docs/build/plugins/",
             "content": "OpenCode plugin documentation: server plugins, Plugin.define, typed tools and transforms.",
             "engines": ["duckduckgo", "google cse"], "publishedDate": "2026-05-01"},
            {"title": "Server plugins | OpenCode", "url": "https://opencode.ai/docs/build/plugins/server/",
             "content": "OpenCode server plugin API, ctx.tool.transform and tool registration.", "engines": ["google cse"]},
        ],
    },
    "searxng documentation": {
        "top": "https://docs.searxng.org/",
        "top_title": "SearXNG documentation",
        "results": [
            {"title": "SearXNG documentation", "url": "https://docs.searxng.org/",
             "content": "Official SearXNG documentation and setup guide for a metasearch engine.",
             "engines": ["duckduckgo", "google cse"], "publishedDate": "2025-11-01"},
            {"title": "searxng/searxng on GitHub", "url": "https://github.com/searxng/searxng",
             "content": "SearXNG source repository on GitHub.", "engines": ["github"]},
        ],
    },
    "duckduckgo html search": {
        "top": "https://html.duckduckgo.com/html",
        "top_title": "DuckDuckGo HTML Search",
        "results": [
            {"title": "DuckDuckGo HTML Search", "url": "https://html.duckduckgo.com/html/",
             "content": "DuckDuckGo HTML search endpoint using vqd token flow.", "engines": ["duckduckgo"]},
            {"title": "DuckDuckGo Lite", "url": "https://lite.duckduckgo.com/lite/",
             "content": "DuckDuckGo Lite HTML search endpoint.", "engines": ["duckduckgo"]},
        ],
    },
    "sqlite json1 functions": {
        "top": "https://sqlite.org/json1.html",
        "top_title": "JSON Functions And Operators - SQLite",
        "results": [
            {"title": "JSON Functions And Operators - SQLite", "url": "https://sqlite.org/json1.html",
             "content": "SQLite JSON1 functions and operators documentation.", "engines": ["duckduckgo", "google cse"], "publishedDate": "2023-11-01"},
            {"title": "SQLite JSON documentation", "url": "https://www.sqlite.org/json1.html",
             "content": "SQLite JSON functions documentation mirror.", "engines": ["google cse"]},
        ],
    },
    "postgresql vacuum documentation": {
        "top": "https://postgresql.org/docs/current/sql-vacuum.html",
        "top_title": "PostgreSQL: Documentation: VACUUM",
        "results": [
            {"title": "PostgreSQL: Documentation: VACUUM",
             "url": "https://www.postgresql.org/docs/current/sql-vacuum.html",
             "content": "VACUUM documentation for PostgreSQL.", "engines": ["duckduckgo", "google cse"], "publishedDate": "2026-02-01"},
            {"title": "Routine Vacuuming - PostgreSQL", "url": "https://www.postgresql.org/docs/current/routine-vacuuming.html",
             "content": "PostgreSQL routine vacuuming documentation.", "engines": ["google cse"]},
        ],
    },
    "東京 天気": {
        "top": "https://weather.example.jp/tokyo",
        "top_title": "東京の天気予報",
        "results": [
            {"title": "東京の天気予報", "url": "https://weather.example.jp/tokyo",
             "content": "東京都の今日・明日の天気予報と週間予報です。", "engines": ["duckduckgo", "google cse"], "publishedDate": "2026-06-01"},
            {"title": "Tokyo weather", "url": "https://weather.example.org/tokyo",
             "content": "Tokyo weather forecast in English.", "engines": ["bing"]},
        ],
    },
    "café résumé guide": {
        "top": "https://example.com/cafe-resume",
        "top_title": "Café Résumé Guide",
        "results": [
            {"title": "Café Résumé Guide", "url": "https://example.com/cafe-resume",
             "content": "A guide to café résumé writing with Unicode accents.", "engines": ["duckduckgo", "google cse"]},
            {"title": "Resume tips", "url": "https://example.org/resume-tips",
             "content": "General resume tips.", "engines": ["bing"]},
        ],
    },
    "diversity test": {
        "top": "https://one.example.com/a",
        "top_title": "Diversity One",
        "results": [
            {"title": "Diversity One", "url": "https://one.example.com/a", "content": "Diversity test result one.", "engines": ["duckduckgo"]},
            {"title": "Diversity Two", "url": "https://one.example.com/b", "content": "Diversity test result two.", "engines": ["duckduckgo"]},
            {"title": "Diversity Three", "url": "https://one.example.com/c", "content": "Diversity test result three.", "engines": ["duckduckgo"]},
            {"title": "Diversity Four", "url": "https://two.example.org/d", "content": "Diversity test result four.", "engines": ["google cse"]},
            {"title": "Diversity Five", "url": "https://three.example.net/e", "content": "Diversity test result five.", "engines": ["googLe cse"]},
        ],
    },
    # Headless evidence graph fixtures: exact sentences with relation cues.
    "alpha beta acquisition": {
        "top": "https://news1.example.com/alpha-beta",
        "top_title": "Alpha Corp acquires Beta Inc.",
        "results": [
            {"title": "Alpha Corp acquires Beta Inc.", "url": "https://news1.example.com/alpha-beta",
             "content": "Alpha Corp acquired Beta Inc. in a 2025 cash and stock deal.",
             "engines": ["duckduckgo"], "publishedDate": "2026-01-02"},
            {"title": "Beta Inc. acquired by Alpha Corp", "url": "https://news2.example.org/alpha-beta",
             "content": "Beta Inc. was acquired by Alpha Corp, according to regulatory filings.",
             "engines": ["google cse"], "publishedDate": "2026-02-03"},
        ],
    },
    "delta labs ceo": {
        "top": "https://ledger1.example.com/delta-ceo",
        "top_title": "Delta Labs leadership",
        "results": [
            {"title": "Delta Labs leadership", "url": "https://ledger1.example.com/delta-ceo",
             "content": "Alice Smith is CEO of Delta Labs.",
             "engines": ["duckduckgo"], "publishedDate": "2026-03-01"},
            {"title": "Delta Labs announcement", "url": "https://ledger2.example.org/delta-ceo",
             "content": "Bob Jones is CEO of Delta Labs.",
             "engines": ["google cse"], "publishedDate": "2026-03-02"},
        ],
    },
    "beta epsilon partnership": {
        "top": "https://partner1.example.com/beta-epsilon",
        "top_title": "Beta and Epsilon partnership",
        "results": [
            {"title": "Beta and Epsilon partnership", "url": "https://partner1.example.com/beta-epsilon",
             "content": "Beta Inc. partnered with Epsilon AI on edge inference.",
             "engines": ["duckduckgo"], "publishedDate": "2026-04-01"},
        ],
    },
    "zeta corp tau labs": {
        "top": "https://connect1.example.com/zeta-tau",
        "top_title": "Zeta Corp and Tau Labs",
        "results": [
            {"title": "Zeta Corp and Tau Labs", "url": "https://connect1.example.com/zeta-tau",
             "content": "Zeta Corp partnered with Tau Labs in a new research program.",
             "engines": ["duckduckgo"], "publishedDate": "2026-05-01"},
        ],
    },
    "gamma holdings alias acquisition": {
        "top": "https://alias2.example.org/gamma",
        "top_title": "Gamma Holdings acquisition of Omega Labs",
        "results": [
            {"title": "Gamma Holdings alias", "url": "https://alias1.example.com/gamma",
             "content": "Gamma Holdings is also known as Gamma AI.",
             "engines": ["duckduckgo"], "publishedDate": "2026-04-10"},
            {"title": "Gamma Holdings acquisition of Omega Labs", "url": "https://alias2.example.org/gamma",
             "content": "Gamma Holdings acquired Omega Labs in 2026.",
             "engines": ["google cse"], "publishedDate": "2026-05-11"},
        ],
    },
    "novel one unseen two": {
        "top": "https://negative1.example.com/novel-unseen",
        "top_title": "Novel One and Unseen Two",
        "results": [
            {"title": "Novel One and Unseen Two", "url": "https://negative1.example.com/novel-unseen",
             "content": "Novel One and Unseen Two appeared at the same industry conference.",
             "engines": ["duckduckgo"], "publishedDate": "2026-05-02"},
        ],
    },
}


def clean_query(q: str) -> str:
    # Strip test marker tokens and the site: filter added by the tool.
    q = q.split(" site:", 1)[0]
    return " ".join(tok for tok in q.split() if not tok.startswith("__")).strip()


def fixture_for(q: str, base: str = "http://127.0.0.1") -> dict:
    cq = clean_query(q)
    if cq == "long page extraction test":
        return {
            "top": base + "/long",
            "top_title": "Long Page Extraction Test",
            "results": [
                {"title": "Long Page Extraction Test", "url": base + "/long",
                 "content": "long page extraction test", "engines": ["duckduckgo"]},
            ],
        }
    if cq == "graph page evidence test":
        return {
            "top": base + "/graphpage",
            "top_title": "Graph Page Evidence Test",
            "results": [
                {"title": "Graph Page Evidence Test", "url": base + "/graphpage",
                 "content": "Graph page summary without relation cues", "engines": ["duckduckgo"]},
            ],
        }
    if cq == "independence alias test":
        return {
            "top": "https://alias1.example.com/startpage",
            "top_title": "Independence alias test One",
            "results": [
                {"title": "Independence alias test One", "url": "https://alias1.example.com/startpage",
                 "content": "independence alias test startpage google cse",
                 "engines": ["Startpage", "Google CSE"]},
                {"title": "Independence alias test Two", "url": "https://alias2.example.org/yahoo",
                 "content": "independence alias test yahoo ecosia qwant bing",
                 "engines": ["Yahoo", "Ecosia", "Qwant", "Bing"]},
                {"title": "Independence alias test Three", "url": "https://alias3.example.net/brave",
                 "content": "independence alias test brave search mojeek",
                 "engines": ["Brave Search", "Mojeek"]},
            ],
        }
    if cq == "page extraction test":
        return {
            "top": base + "/page",
            "top_title": "Page Extraction Test",
            "results": [
                {"title": "Page Extraction Test", "url": base + "/page",
                 "content": "page extraction test example article content",
                 "engines": ["duckduckgo", "google cse"]},
                {"title": "Unrelated dead link", "url": base.replace("://127.0.0.1", "://localhost") + "/missing",
                 "content": "gone unavailable placeholder", "engines": ["bing"]},
            ],
        }
    if cq == "challenge page extraction test":
        return {
            "top": base + "/cloudflare",
            "top_title": "Challenge Page Extraction Test",
            "results": [
                {"title": "Challenge Page Extraction Test", "url": base + "/cloudflare",
                 "content": "challenge page extraction test", "engines": ["duckduckgo"]},
            ],
        }
    if cq in FIXTURES:
        return FIXTURES[cq]
    # Case-insensitive fallback for a few fixtures.
    for k, v in FIXTURES.items():
        if k.lower() == cq.lower():
            return v
    return FIXTURES["goose programming language aardappel"]


class State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.counts: dict[str, int] = {}
        self.html_uas: list[str] = []
        self.requests: list[dict] = []

    def bump(self, key: str) -> int:
        with self.lock:
            n = self.counts.get(key, 0)
            self.counts[key] = n + 1
            return n

    def record(self, row: dict) -> None:
        with self.lock:
            self.requests.append(row)


class Handler(BaseHTTPRequestHandler):
    server_version = "triweb-mock/1.0"

    def log_message(self, fmt: str, *args) -> None:
        return

    @property
    def state(self) -> State:
        return self.server.state  # type: ignore[attr-defined]

    def _send(self, status: int, body: str | bytes, ctype: str = "text/html; charset=utf-8",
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
            self._handle_vqd(qs)
            return
        if path == "/lite" or path == "/lite/":
            self._handle_lite_warmup(qs)
            return
        if path == "/search":
            self._handle_searx(qs)
            return
        if path == "/youtube":
            self._handle_youtube(qs)
            return
        if path == "/mwmbl":
            self._handle_mwmbl(qs)
            return
        if path == "/wikipedia":
            self._handle_wikipedia(qs)
            return
        if path == "/page":
            self.state.record({"backend": "page", "path": "/page", "ua": self.headers.get("User-Agent", ""),
                               "accept_language": self.headers.get("Accept-Language", "")})
            self._send(200, "<!doctype html><html><head><title>Extract Me</title><style>.hidden{color:red}</style>"
                            "<script>var secret='script-side';</script></head><body><nav>navigation junk</nav><h1>Goose page extraction works</h1>"
                            "<p>Real content &amp; entities for readers.</p><!-- hidden comment --></body></html>")
            return
        if path == "/graphpage":
            self._send(200, "<html><body><article><p>Nova Systems acquired Quasar Labs in a 2026 agreement. Nova Systems is also known as Nova AI.</p></article></body></html>")
            return
        if path == "/page2":
            self._send(200, "<html><body><p>Second page body text for extraction tests.</p></body></html>")
            return
        if path == "/cloudflare":
            self._send(200, "<!doctype html><html><head><title>Just a moment...</title></head>"
                            "<body>Checking your browser before accessing the site.</body></html>")
            return
        if path == "/long":
            body = "<html><body><p>LongStart " + ("extraction word " * 400) + "LongEnd</p></body></html>"
            self._send(200, body)
            return
        if path == "/missing":
            self._send(404, "not found", "text/plain")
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
        if parsed.path == "/lite" or parsed.path == "/lite/":
            self._handle_lite(form)
            return
        self._send(404, "not found", "text/plain")

    def base_url(self) -> str:
        host = self.headers.get("Host") or f"127.0.0.1:{self.server.server_port}"
        return "http://" + host

    def _handle_searx(self, qs: dict[str, list[str]]) -> None:
        q = (qs.get("q") or [""])[0]
        ua = self.headers.get("User-Agent", "")
        cookie = self.headers.get("Cookie", "")
        self.state.record({"backend": "searxng", "q": q, "path": "/search", "status": None,
                           "ua": ua, "cookie": cookie})
        if "__slow__" in q:
            time.sleep(6.0)
        if "__solve_me__" in q:
            key = "solve-me:" + clean_query(q)
            seen = self.state.bump(key)
            if seen == 0 or "tw_clear=ok" not in cookie or ua != "Mozilla/5.0 SolverUA":
                self._send(202, "<html><body>Human verification required</body></html>")
                return
        if "__arvan__" in q:
            if "__arcsjs=2" not in cookie or "__arcsjsc=ab" not in cookie:
                e1 = "[!+[]+!+[]]+[]"
                e2 = "([]+[])['constructor']['fromCharCode'](97)+([]+[])['constructor']['fromCharCode'](98)"
                html = ('<html><body>__arcsjs<script>function values(){eval("' + e1 +
                        '");eval("' + e2 + '");}</script></body></html>')
                self._send(202, html)
                return
        if "__searx_fail__" in q:
            self._send(429, "Too Many Requests", "text/plain")
            return
        if "__429_once__" in q:
            key = "searx:" + clean_query(q)
            if self.state.bump(key) == 0:
                self._send(429, "Too Many Requests", "text/plain")
                return
        if "__429__" in q:
            self._send(429, "Too Many Requests", "text/plain")
            return
        if "__403__" in q:
            self._send(403, "Forbidden", "text/plain")
            return
        if "__202__" in q:
            self._send(202, "<html><body>Human verification required</body></html>")
            return
        if "__500__" in q:
            self._send(500, "Internal Server Error", "text/plain")
            return
        if "__malformed__" in q:
            self._send(200, "{broken json", "application/json")
            return
        if "__empty__" in q:
            self._send(200, json.dumps({"query": q, "results": []}), "application/json")
            return
        fx = fixture_for(q, self.base_url())
        out = []
        for r in fx["results"]:
            item = {
                "title": r["title"],
                "url": r["url"],
                "content": r["content"],
                "engine": r["engines"][0],
                "engines": r["engines"],
                "score": 1.0,
                "publishedDate": r.get("publishedDate"),
            }
            out.append(item)
        self._send(200, json.dumps({"query": q, "results": out}), "application/json")

    def _handle_vqd(self, qs: dict[str, list[str]]) -> None:
        q = (qs.get("q") or [""])[0]
        ua = self.headers.get("User-Agent", "")
        cookie = self.headers.get("Cookie", "")
        self.state.record({"backend": "ddg_vqd", "q": q, "path": "/vqd", "ua": ua, "cookie": cookie})
        if "__vqd_fail__" in q:
            self._send(202, "<html><body>Human verification required on vqd</body></html>")
            return
        self._send(200, "<!doctype html><html><body><script>vqd=\"" + VQD + "\";</script></body></html>",
                   extra_headers=[("Set-Cookie", "tw_session=ok; Path=/; HttpOnly")])

    def _html_fixture(self, q: str) -> str:
        fx = fixture_for(q, self.base_url())
        extra = " captcha mention in a real snippet" if "__captcha_content__" in q else ""
        parts = ["<!doctype html><html><body>"]
        for i, r in enumerate(fx["results"]):
            url = r["url"]
            if i == 0:
                # Redirect wrapper plus tracking parameter to exercise canonicalisation.
                target = url + ("&" if "?" in url else "?") + "utm_source=mock&utm_medium=test"
                href = "//duckduckgo.com/l/?uddg=" + urllib.parse.quote_plus(target) + "&rut=abc123"
            else:
                href = url
            title = html.escape(r["title"], quote=True)
            if i == 0:
                title = "<b>" + title + "</b>"
            snippet = html.escape(r["content"], quote=True) + " &amp; more" + extra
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
        ua = self.headers.get("User-Agent", "")
        cookie = self.headers.get("Cookie", "")
        origin = self.headers.get("Origin", "")
        referer = self.headers.get("Referer", "")
        token = (form.get("g-recaptcha-response") or [""])[0]
        self.state.record({"backend": "ddg_html", "q": q, "path": "/html", "ua": ua, "vqd": vqd,
                           "cookie": cookie, "origin": origin, "referer": referer, "token": token})
        if vqd != VQD:
            self._send(400, "missing or invalid vqd", "text/plain")
            return
        if "tw_session=ok" not in cookie or origin != "https://html.duckduckgo.com" or referer != "https://html.duckduckgo.com/":
            self._send(403, "missing session cookie or inconsistent browser origin", "text/plain")
            return
        with self.state.lock:
            self.state.html_uas.append(ua)
        if "__slow__" in q:
            time.sleep(6.0)
        if "__rotate__" in q:
            key = "rotate:" + clean_query(q)
            if self.state.bump(key) == 0:
                self._send(202, "<html><body>Human verification required</body></html>")
                return
        if "__solve_token__" in q and token != "tok123":
            self._send(202, "<html><body>Human verification required</body></html>")
            return
        if "__202__" in q or "__html_fail__" in q:
            self._send(202, "<html><body>Human verification required</body></html>")
            return
        if "__403__" in q:
            self._send(403, "Forbidden", "text/plain")
            return
        if "__429__" in q:
            self._send(429, "Too Many Requests", "text/plain")
            return
        if "__empty__" in q:
            self._send(200, "<!doctype html><html><body>No results.</body></html>")
            return
        if "__malformed__" in q:
            self._send(200, "not html at all")
            return
        if "__captcha200__" in q:
            self._send(200, '<!doctype html><html><body><div class="anomaly-modal">Human verification</div></body></html>')
            return
        if "__blocked200__" in q:
            self._send(200, '<!doctype html><html><head><title>Attention Required! | Cloudflare</title></head><body>cf-error-details</body></html>')
            return
        if "__cf200__" in q:
            self._send(200, '<!doctype html><html><head><title>Just a moment...</title></head><body>Checking your browser before accessing the site.</body></html>')
            return
        if "__headerchallenge__" in q:
            self._send(200, '<!doctype html><html><body>Please wait while we verify your request.</body></html>',
                       extra_headers=[("cf-mitigated", "challenge")])
            return
        self._send(200, self._html_fixture(q))

    def _lite_fixture(self, q: str) -> str:
        fx = fixture_for(q, self.base_url())
        extra = " captcha mention in a real snippet" if "__captcha_content__" in q else ""
        parts = ["<!doctype html><html><body><table>"]
        for i, r in enumerate(fx["results"]):
            url = r["url"]
            if i == 0:
                href = "//duckduckgo.com/l/?uddg=" + urllib.parse.quote_plus(url + "?utm_medium=mock") + "&rut=xyz"
            else:
                href = url
            title = html.escape(r["title"], quote=True)
            snip = html.escape(r["content"], quote=True) + extra
            parts.append(
                f"<tr><td>{i + 1}.</td><td><a rel=\"nofollow\" href=\"{html.escape(href, quote=True)}\" "
                f"class='result-link'>{title}</a></td></tr>"
                f"<tr><td>&nbsp;</td><td class='result-snippet'>{snip}</td></tr>"
            )
        parts.append("</table></body></html>")
        return "".join(parts)

    def _handle_youtube(self, qs: dict[str, list[str]]) -> None:
        q = (qs.get("search_query") or [""])[0]
        ua = self.headers.get("User-Agent", "")
        cookie = self.headers.get("Cookie", "")
        referer = self.headers.get("Referer", "")
        self.state.record({"backend": "youtube", "q": q, "path": "/youtube", "ua": ua,
                           "cookie": cookie, "referer": referer})
        if "__slow__" in q:
            time.sleep(6.0)
        if "__yt_fail__" in q:
            self._send(202, "<html><body>Human verification required</body></html>")
            return
        if "__yt_rotate__" in q:
            key = "yt-rotate:" + clean_query(q)
            if self.state.bump(key) == 0:
                self._send(202, "<html><body>Human verification required</body></html>")
                return
        if "__yt_blocked__" in q:
            self._send(200, "<html><head><title>Attention Required! | Cloudflare</title></head><body>cf-error-details</body></html>")
            return
        if "__yt_captcha200__" in q:
            self._send(200, '<!doctype html><html><body><div class="anomaly-modal">Human verification</div></body></html>')
            return
        if "__yt_malformed__" in q:
            self._send(200, "<!doctype html><html><body>no initial data here</body></html>")
            return
        cq = clean_query(q) or "query"
        videos = []
        if "__yt_empty__" not in q:
            for i in range(5):
                videos.append({
                    "videoRenderer": {
                        "videoId": f"vid{i + 1}",
                        "title": {"runs": [{"text": f"{cq} video {i + 1}"}]},
                        "ownerText": {"runs": [{"text": f"Channel {i + 1}"}]},
                        "lengthText": {"simpleText": f"{i + 1}:00"},
                        "viewCountText": {"simpleText": f"{1000 * (i + 1):,} views"},
                        "publishedTimeText": {"simpleText": f"{i + 1} day ago"},
                    }
                })
        data = {
            "contents": {
                "twoColumnSearchResultsRenderer": {
                    "primaryContents": {
                        "sectionListRenderer": {
                            "contents": [
                                {"itemSectionRenderer": {"contents": videos}}
                            ]
                        }
                    }
                }
            }
        }
        body = ("<!doctype html><html><body><script>var ytInitialData = "
                + json.dumps(data) + ";</script></body></html>")
        self._send(200, body)

    def _handle_lite_warmup(self, qs: dict[str, list[str]]) -> None:
        ua = self.headers.get("User-Agent", "")
        cookie = self.headers.get("Cookie", "")
        self.state.record({"backend": "ddg_lite_warmup", "path": "/lite", "method": "GET",
                           "ua": ua, "cookie": cookie})
        self._send(200, "<!doctype html><html><body><form method='post' action='/lite/'>"
                        "<input name='q'></form></body></html>",
                   extra_headers=[("Set-Cookie", "tw_lite=ok; Path=/; HttpOnly")])

    def _handle_lite(self, form: dict[str, list[str]]) -> None:
        q = (form.get("q") or [""])[0]
        ua = self.headers.get("User-Agent", "")
        cookie = self.headers.get("Cookie", "")
        origin = self.headers.get("Origin", "")
        referer = self.headers.get("Referer", "")
        self.state.record({"backend": "ddg_lite", "q": q, "path": "/lite", "method": "POST", "ua": ua,
                           "cookie": cookie, "origin": origin, "referer": referer})
        if "tw_lite=ok" not in cookie or origin != "https://lite.duckduckgo.com" or referer != "https://lite.duckduckgo.com/lite/":
            self._send(403, "missing lite warmup cookie or inconsistent browser origin", "text/plain")
            return
        if "__slow__" in q:
            time.sleep(6.0)
        if "__rotate__" in q:
            key = "lite-rotate:" + clean_query(q)
            if self.state.bump(key) == 0:
                self._send(202, "<html><body>Human verification required</body></html>")
                return
        if "__lite_fail__" in q:
            self._send(202, "<html><body>Human verification required</body></html>")
            return
        if "__empty__" in q:
            self._send(200, "<!doctype html><html><body>No results.</body></html>")
            return
        if "__malformed__" in q:
            self._send(200, "not html at all")
            return
        if "__captcha200__" in q:
            self._send(200, '<!doctype html><html><body><div class="anomaly-modal">Human verification</div></body></html>')
            return
        if "__blocked200__" in q:
            self._send(200, '<!doctype html><html><head><title>Attention Required! | Cloudflare</title></head><body>cf-error-details</body></html>')
            return
        if "__cf200__" in q:
            self._send(200, '<!doctype html><html><head><title>Just a moment...</title></head><body>Checking your browser before accessing the site.</body></html>')
            return
        if "__headerchallenge__" in q:
            self._send(200, '<!doctype html><html><body>Please wait while we verify your request.</body></html>',
                       extra_headers=[("cf-mitigated", "challenge")])
            return
        self._send(200, self._lite_fixture(q))

    def _handle_mwmbl(self, qs: dict[str, list[str]]) -> None:
        q = (qs.get("s") or [""])[0]
        ua = self.headers.get("User-Agent", "")
        self.state.record({"backend": "mwmbl", "q": q, "path": "/mwmbl", "ua": ua,
                           "accept": self.headers.get("Accept", "")})
        if "__mwmbl_fail__" in q:
            self._send(403, "Forbidden", "text/plain")
            return
        if "__mwmbl_captcha__" in q:
            self._send(202, "<html><body>Human verification required</body></html>")
            return
        if "__mwmbl_bad__" in q:
            self._send(200, "{not valid json", "application/json")
            return
        if "__mwmbl_empty__" in q or "__mwmbl_ok__" not in q:
            self._send(200, "[]", "application/json")
            return
        fx = fixture_for(q, self.base_url())
        items = []
        for r in fx["results"]:
            items.append({
                "url": r["url"],
                "title": [{"value": r["title"], "is_bold": False}],
                "extract": [{"value": r["content"], "is_bold": False}],
                "source": "mock",
            })
        self._send(200, json.dumps(items), "application/json")

    def _handle_wikipedia(self, qs: dict[str, list[str]]) -> None:
        q = (qs.get("srsearch") or [""])[0]
        ua = self.headers.get("User-Agent", "")
        self.state.record({"backend": "wikipedia", "q": q, "path": "/wikipedia", "ua": ua,
                           "accept": self.headers.get("Accept", "")})
        if "__wiki_fail__" in q:
            self._send(403, "Forbidden", "text/plain")
            return
        if "__wiki_captcha__" in q:
            self._send(202, "<html><body>Human verification required</body></html>")
            return
        if "__wiki_bad__" in q:
            self._send(200, "{not valid json", "application/json")
            return
        if "__wiki_empty__" in q or "__wiki_ok__" not in q:
            self._send(200, json.dumps({"query": {"search": []}}), "application/json")
            return
        fx = fixture_for(q, self.base_url())
        search = []
        for r in fx["results"]:
            title = r["title"]
            search.append({
                "title": title,
                "snippet": r["content"],
            })
        self._send(200, json.dumps({"query": {"search": search}}), "application/json")


def start_server(port: int = 0) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.state = State()  # type: ignore[attr-defined]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


if __name__ == "__main__":
    s = start_server(18999)
    print("mock server on http://127.0.0.1:18999", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        s.shutdown()
