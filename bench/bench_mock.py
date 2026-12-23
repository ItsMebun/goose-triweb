#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Configurable local mock server and forwarding proxy for offline benchmarks.

This module is self-contained and uses only the Python standard library.  It is
used by bench/bench_suite.py, bench/longitudinal_bench.py and bench/geo_bench.py
to exercise the real `triweb` binary deterministically without public internet
access.

Features:
  - SearXNG-compatible JSON search endpoint (/search)
  - DuckDuckGo vqd + HTML (/vqd, /html/) and Lite (/lite/) endpoints
  - Per-query, per-backend scripted fault sequences (429/500/403/202/slow/etc.)
  - Deterministic fallback fixtures for arbitrary queries
  - Tiny HTTP forward proxy used to test TRIWEB_PROXY and region handling locally

Nothing here performs live network calls; all sockets bind to loopback.
"""
from __future__ import annotations

import hashlib
import html
import http.client
import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VQD = "4-bench-1234567890-abcdef"
MOCK_COOKIE = "tw_session=bench"


def clean_query(q: str) -> str:
    """Strip the site: filter added by triweb and any test marker tokens."""
    q = q.split(" site:", 1)[0]
    return " ".join(tok for tok in q.split() if not tok.startswith("__")).strip()


def dynamic_results(query: str, count: int = 8) -> list[dict]:
    """Deterministic generic fixture for any query string.

    Each result has a distinct host so triweb's per-host diversity cap does not
    remove results when benchmarks ask for higher --top values.
    """
    digest = hashlib.sha1(query.encode("utf-8")).hexdigest()[:10]
    rows: list[dict] = []
    for i in range(count):
        engines = ["duckduckgo", "google cse"] if i == 0 else ["google cse"]
        rows.append({
            "title": f"{query} result {i + 1}",
            "url": f"https://site{i + 1}.bench.example/{digest}/{i + 1}",
            "content": f"Deterministic local mock result {i + 1} for query: {query}.",
            "engines": engines,
            "publishedDate": "2026-01-01T00:00:00Z",
        })
    return rows


def make_fixture(query: str, count: int = 8, engines: list[str] | None = None) -> dict:
    rows = dynamic_results(query, count)
    if engines:
        for row in rows:
            row["engines"] = list(engines)
    return {"results": rows}


def default_fixture(query: str) -> dict:
    return {"results": dynamic_results(query, 8)}


class MockState:
    def __init__(self, fixtures: dict[str, dict] | None = None,
                 scripts: dict[str, dict[str, list[dict]]] | None = None) -> None:
        self.lock = threading.Lock()
        self.fixtures: dict[str, dict] = dict(fixtures or {})
        self.scripts: dict[str, dict[str, list[dict]]] = {
            k: {backend: list(actions) for backend, actions in v.items()}
            for k, v in (scripts or {}).items()
        }
        self.counts: dict[tuple[str, str], int] = {}
        self.requests: list[dict] = []
        self.html_uas: list[str] = []

    def record(self, row: dict) -> None:
        with self.lock:
            self.requests.append(row)

    def set_script(self, query: str, backend: str, actions: list[dict]) -> None:
        with self.lock:
            self.scripts.setdefault(clean_query(query), {})[backend] = list(actions)

    def fixture_for(self, q: str) -> dict:
        cq = clean_query(q)
        with self.lock:
            fx = self.fixtures.get(cq)
        if fx is not None:
            return fx
        return default_fixture(cq)

    def next_action(self, q: str, backend: str) -> dict | None:
        cq = clean_query(q)
        with self.lock:
            seq = self.scripts.get(cq, {}).get(backend)
            if not seq:
                return None
            key = (cq, backend)
            idx = self.counts.get(key, 0)
            self.counts[key] = idx + 1
            action = seq[idx] if idx < len(seq) else seq[-1]
            return dict(action)


class Handler(BaseHTTPRequestHandler):
    server_version = "triweb-bench-mock/1.0"
    protocol_version = "HTTP/1.0"

    def log_message(self, fmt: str, *args) -> None:
        return

    @property
    def state(self) -> MockState:
        return self.server.state  # type: ignore[attr-defined]

    def _send(self, status: int, body: str | bytes,
              ctype: str = "text/html; charset=utf-8",
              extra_headers: list[tuple[str, str]] | None = None) -> None:
        data = body.encode("utf-8") if isinstance(body, str) else body
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            for k, v in (extra_headers or []):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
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
        if path in ("/lite", "/lite/"):
            self._handle_lite(qs)
            return
        if path == "/search":
            self._handle_searx(qs)
            return
        self._send(404, "not found", "text/plain")

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length).decode("utf-8", "replace") if length > 0 else ""
        form = urllib.parse.parse_qs(raw)
        if parsed.path in ("/html", "/html/"):
            self._handle_html(form)
            return
        self._send(404, "not found", "text/plain")

    def _apply_action(self, action: dict | None, backend: str) -> bool:
        """Apply a scripted action. Return True when a response was emitted."""
        if not action:
            return False
        sleep_s = action.get("sleep")
        if sleep_s:
            time.sleep(float(sleep_s))
        kind = action.get("kind", "ok")
        if kind in ("http", "status"):
            status = int(action.get("status", 500))
            body = action.get("body", "fault injected")
            if isinstance(body, (dict, list)):
                body = json.dumps(body)
            ctype = action.get("content_type", "text/plain")
            self._send(status, body, ctype, action.get("headers"))
            return True
        if kind == "captcha":
            self._send(202, "<html><body>Human verification required</body></html>")
            return True
        if kind == "blocked":
            if backend == "searxng":
                self._send(403, "Forbidden", "text/plain")
            else:
                self._send(200, "<!doctype html><html><head><title>Attention Required! | Cloudflare"
                                "</title></head><body>cf-error-details</body></html>")
            return True
        if kind == "malformed":
            if backend == "searxng":
                self._send(200, "{broken json", "application/json")
            else:
                self._send(200, "not html at all")
            return True
        if kind == "empty":
            if backend == "searxng":
                self._send(200, json.dumps({"query": "", "results": []}), "application/json")
            else:
                self._send(200, "<!doctype html><html><body>No results.</body></html>")
            return True
        # kind == "ok": fall through to the normal fixture response
        return False

    def _handle_searx(self, qs: dict[str, list[str]]) -> None:
        q = (qs.get("q") or [""])[0]
        self.state.record({"backend": "searxng", "q": q, "path": "/search"})
        action = self.state.next_action(q, "searxng")
        if self._apply_action(action, "searxng"):
            return
        fx = self.state.fixture_for(q)
        out = []
        for r in fx.get("results") or []:
            engines = r.get("engines") or [r.get("engine") or "duckduckgo"]
            out.append({
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "content": r.get("content", r.get("snippet", "")),
                "engine": engines[0],
                "engines": engines,
                "score": r.get("score", 1.0),
                "publishedDate": r.get("publishedDate"),
            })
        self._send(200, json.dumps({"query": q, "results": out}), "application/json")

    def _handle_vqd(self, qs: dict[str, list[str]]) -> None:
        q = (qs.get("q") or [""])[0]
        self.state.record({"backend": "ddg_vqd", "q": q, "path": "/vqd"})
        action = self.state.next_action(q, "ddg_vqd")
        if self._apply_action(action, "ddg_vqd"):
            return
        self._send(200, '<!doctype html><html><body><script>vqd="' + VQD +
                   '";</script></body></html>',
                   extra_headers=[("Set-Cookie", MOCK_COOKIE + "; Path=/; HttpOnly")])

    def _html_fixture(self, rows: list[dict]) -> str:
        parts = ["<!doctype html><html><body>"]
        for i, r in enumerate(rows):
            url = r.get("url", "")
            if i == 0:
                target = url + ("&" if "?" in url else "?") + "utm_source=bench&utm_medium=test"
                href = "//duckduckgo.com/l/?uddg=" + urllib.parse.quote_plus(target) + "&rut=bench"
            else:
                href = url
            title = html.escape(r.get("title", ""), quote=True)
            if i == 0:
                title = "<b>" + title + "</b>"
            snippet = html.escape(r.get("content", r.get("snippet", "")), quote=True)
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
        self.state.record({"backend": "ddg_html", "q": q, "path": "/html", "ua": ua,
                           "vqd": vqd, "cookie": cookie})
        if vqd != VQD:
            self._send(400, "missing or invalid vqd", "text/plain")
            return
        if MOCK_COOKIE not in cookie or origin != "https://html.duckduckgo.com" or \
                referer != "https://html.duckduckgo.com/":
            self._send(403, "missing session cookie or inconsistent browser origin", "text/plain")
            return
        with self.state.lock:
            self.state.html_uas.append(ua)
        action = self.state.next_action(q, "ddg_html")
        if self._apply_action(action, "ddg_html"):
            return
        fx = self.state.fixture_for(q)
        rows = fx.get("ddg_html_results")
        if rows is None:
            rows = fx.get("results") or []
        self._send(200, self._html_fixture(rows))

    def _lite_fixture(self, rows: list[dict]) -> str:
        parts = ["<!doctype html><html><body><table>"]
        for i, r in enumerate(rows):
            url = r.get("url", "")
            if i == 0:
                target = url + ("&" if "?" in url else "?") + "utm_medium=bench"
                href = "//duckduckgo.com/l/?uddg=" + urllib.parse.quote_plus(target) + "&rut=bench"
            else:
                href = url
            title = html.escape(r.get("title", ""), quote=True)
            snippet = html.escape(r.get("content", r.get("snippet", "")), quote=True)
            parts.append(
                f"<tr><td>{i + 1}.</td><td><a rel=\"nofollow\" href=\"{html.escape(href, quote=True)}\" "
                f"class='result-link'>{title}</a></td></tr>"
                f"<tr><td>&nbsp;</td><td class='result-snippet'>{snippet}</td></tr>"
            )
        parts.append("</table></body></html>")
        return "".join(parts)

    def _handle_lite(self, qs: dict[str, list[str]]) -> None:
        q = (qs.get("q") or [""])[0]
        ua = self.headers.get("User-Agent", "")
        self.state.record({"backend": "ddg_lite", "q": q, "path": "/lite", "ua": ua})
        action = self.state.next_action(q, "ddg_lite")
        if self._apply_action(action, "ddg_lite"):
            return
        fx = self.state.fixture_for(q)
        rows = fx.get("ddg_lite_results")
        if rows is None:
            rows = fx.get("results") or []
        self._send(200, self._lite_fixture(rows))


def start_mock_server(port: int = 0, fixtures: dict[str, dict] | None = None,
                      scripts: dict[str, dict[str, list[dict]]] | None = None) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True  # type: ignore[attr-defined]
    srv.state = MockState(fixtures=fixtures, scripts=scripts)  # type: ignore[attr-defined]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


# ---------------------------------------------------------------------------
# Minimal loopback HTTP forward proxy for region / TRIWEB_PROXY self-tests.

class ProxyState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.forwarded = 0
        self.errors = 0
        self.requests: list[dict] = []

    def record(self, row: dict) -> None:
        with self.lock:
            self.requests.append(row)
            if row.get("ok"):
                self.forwarded += 1
            else:
                self.errors += 1


class ForwardProxyHandler(BaseHTTPRequestHandler):
    server_version = "triweb-bench-proxy/1.0"
    protocol_version = "HTTP/1.0"
    hop_by_hop = {
        "connection", "proxy-connection", "keep-alive", "proxy-authenticate",
        "proxy-authorization", "te", "trailer", "trailers", "transfer-encoding",
        "upgrade",
    }

    def log_message(self, fmt: str, *args) -> None:
        return

    @property
    def state(self) -> ProxyState:
        return self.server.state  # type: ignore[attr-defined]

    def _send(self, status: int, body: str | bytes, ctype: str = "text/plain") -> None:
        data = body.encode("utf-8") if isinstance(body, str) else body
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self) -> None:
        self._forward("GET")

    def do_POST(self) -> None:
        self._forward("POST")

    def do_CONNECT(self) -> None:
        self.state.record({"method": "CONNECT", "ok": False})
        self._send(502, "bench self-test proxy supports http:// targets only")

    def _forward(self, method: str) -> None:
        target = self.path
        if not target.startswith(("http://", "https://")):
            host = self.headers.get("Host", "")
            path = target if target.startswith("/") else "/" + target
            target = f"http://{host}{path}"
        parsed = urllib.parse.urlsplit(target)
        if parsed.scheme != "http" or not parsed.hostname:
            self.state.record({"method": method, "ok": False})
            self._send(502, "bench self-test proxy supports http:// targets only")
            return
        body: bytes | None = None
        if method == "POST":
            length = int(self.headers.get("Content-Length", "0") or 0)
            body = self.rfile.read(length) if length > 0 else b""
        headers: dict[str, str] = {}
        for k, v in self.headers.items():
            lk = k.lower()
            if lk in self.hop_by_hop or lk in ("host", "content-length"):
                continue
            headers[k] = v
        headers["Host"] = parsed.netloc
        if body is not None:
            headers["Content-Length"] = str(len(body))
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        conn = None
        try:
            conn = http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=15)
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            status = resp.status
            reason = resp.reason
            resp_headers = resp.getheaders()
        except Exception as exc:  # pragma: no cover - diagnostic path
            self.state.record({"method": method, "ok": False, "error": type(exc).__name__})
            self._send(502, f"bench proxy upstream error: {exc}")
            return
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        self.state.record({"method": method, "ok": True, "status": status})
        try:
            self.send_response(status, reason)
            for k, v in resp_headers:
                lk = k.lower()
                if lk in self.hop_by_hop or lk == "content-length":
                    continue
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass


def start_forward_proxy(port: int = 0) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), ForwardProxyHandler)
    srv.daemon_threads = True  # type: ignore[attr-defined]
    srv.state = ProxyState()  # type: ignore[attr-defined]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv


if __name__ == "__main__":  # pragma: no cover - manual debugging helper
    mock = start_mock_server(0)
    port = mock.server_address[1]
    print(f"bench mock server on http://127.0.0.1:{port}", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        mock.shutdown()
