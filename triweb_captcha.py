#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""triweb optional CAPTCHA / anti-bot companion.

triweb invokes this helper only when a backend response looks like a
challenge/CAPTCHA and a helper is installed.  The protocol is deliberately
small and local:

  stdin  : one JSON object
           {url, status, headers, html, user_agent, cookie, timeout_ms,
            mode ("off"|"auto"|"http"), proxy?}
  stdout : one JSON object
           {ok, solver, cookie, user_agent, token, error}

The built-in solver is pure HTTP and dependency-free: it decodes the
ArvanCloud JSFuck ``values()`` interstitial into the ``__arcsjs`` /
``__arcsjsc`` clearance cookies.  The decoder is adapted from PyPasser
(https://github.com/xHossein/PyPasser, MIT License, Copyright (c) 2021
xHossein); see THIRD_PARTY_NOTICES.md.

If the optional ``pypasser`` Python package is installed, ``auto``/``http``
modes also dispatch reCAPTCHA V3, GeeTest V4, Lemin, ARCaptcha, and (in
``auto`` mode with Patchright/Playwright available) browser-backed
reCAPTCHA V2, Cloudflare Turnstile and Cloudflare interstitial challenges.

This helper never talks to a paid CAPTCHA service.  Use it only where
automated access is authorized and permitted by the target site's terms.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
from urllib.parse import urlparse

MAX_STDIN = 4 * 1024 * 1024
MAX_HTML = 1024 * 1024


# ---------------------------------------------------------------------------
# Pure-Python JSFuck decoder for the ArvanCloud ``values()`` challenge.
# Adapted from pypasser.antibot.arvancloud.decoder (MIT, xHossein).
# ---------------------------------------------------------------------------

STR_SOURCES = {
    "TRUE": "true",
    "FALSE": "false",
    "UNDEF": "undefined",
    "FILL": "function fill() { [native code] }",
    "ENTRIES": "[object Array Iterator]",
}

_TOK = r"(?:(?:\+!?|!))?\+\[\]"
_NUM = rf"(?:{_TOK}|\d)+"
_MERGE = re.compile(rf"(?<![\)\]])\[({_NUM})\]\+\[]")


def _num(expr: str) -> int:
    if not re.fullmatch(_NUM, expr):
        raise ValueError(f"not a JSFuck number: {expr!r}")
    if "!" in expr:
        return expr.count("!")
    if expr.isdigit():
        return int(expr)
    return 0


def _split_terms(expr: str) -> list[str]:
    parts: list[str] = []
    cur = ""
    depth = 0
    in_str = False
    i = 0
    while i < len(expr):
        ch = expr[i]
        if in_str:
            cur += ch
            if ch == "\\":
                if i + 1 < len(expr):
                    cur += expr[i + 1]
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            cur += ch
            i += 1
            continue
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "+" and depth == 0:
            parts.append(cur)
            cur = ""
            i += 1
            continue
        cur += ch
        i += 1
    if cur:
        parts.append(cur)
    return parts


def _term(term: str) -> str:
    t = term.strip().replace(" ", "")
    if len(t) >= 2 and t[0] == '"' and t[-1] == '"':
        return t[1:-1]
    m = re.fullmatch(rf"\[({_NUM})\]\+\[]", t)
    if m:
        return str(_num(m.group(1)))
    m = re.fullmatch(rf"\(!!\[\]\+\[\]\)\[({_NUM})\]", t)
    if m:
        return STR_SOURCES["TRUE"][_num(m.group(1))]
    m = re.fullmatch(rf"\(!\[\]\+\[\]\)\[({_NUM})\]", t)
    if m:
        return STR_SOURCES["FALSE"][_num(m.group(1))]
    m = re.fullmatch(r"\(\[\]\[\[\]\]\+\[\]\)\[(%s)\]" % _NUM, t)
    if m:
        return STR_SOURCES["UNDEF"][_num(m.group(1))]
    m = re.fullmatch(rf"\(\[\]\['fill'\]\+''\)\[({_NUM})\]", t)
    if m:
        return STR_SOURCES["FILL"][_num(m.group(1))]
    m = re.fullmatch(rf"\(\[\]\['entries'\]\(\)\+''\)\[({_NUM})\]", t)
    if m:
        return STR_SOURCES["ENTRIES"][_num(m.group(1))]
    m = re.fullmatch(
        rf"\(\[\]\+\[\]\)\['constructor'\]\['fromCharCode'\]\(({_NUM})\)", t
    )
    if m:
        return chr(_num(m.group(1)))
    raise ValueError(f"unknown JSFuck term: {t!r}")


def decode_eval(expr: str) -> str:
    e = expr.strip()
    if e.startswith('"') and e.endswith('"'):
        inner = e[1:-1]
        if not any(ch in inner for ch in "[()+"):
            return inner.replace('\\"', '"')
    e = _MERGE.sub(lambda m: '"' + str(_num(m.group(1))) + '"', e)
    return "".join(_term(t) for t in _split_terms(e))


def extract_values(js: str) -> tuple[str, str]:
    m = re.search(r"function\s+values\s*\(\s*\)\s*\{", js)
    if not m:
        raise ValueError("values() not found")
    body = js[m.start():]
    evals = re.findall(r"eval\(\"((?:[^\"\\]|\\.)*)\"\)", body)
    if len(evals) != 2:
        raise ValueError(f"expected 2 eval arguments, got {len(evals)}")
    return decode_eval(evals[0]), decode_eval(evals[1])


def arvancloud_cookies(html: str) -> dict[str, str]:
    match = re.search(r"<script[^>]*>\s*function values\(\).*?</script>", html, re.S)
    if not match:
        raise ValueError("challenge page has no values() script block")
    value_v1, value = extract_values(match.group(0))
    if not value_v1 or not value:
        raise ValueError("decoded challenge cookies are empty")
    return {"__arcsjs": value_v1, "__arcsjsc": value}


# ---------------------------------------------------------------------------
# Challenge detection and optional PyPasser dispatch.
# ---------------------------------------------------------------------------

def _text(data: dict) -> str:
    html = data.get("html") or ""
    headers = data.get("headers") or ""
    if not isinstance(html, str):
        html = ""
    if not isinstance(headers, str):
        headers = ""
    return html[:MAX_HTML] + "\n" + headers[:16384]


def detect_kind(data: dict) -> str:
    blob = _text(data)
    low = blob.lower()
    html = data.get("html") if isinstance(data.get("html"), str) else ""
    if "function values()" in html and "__arcsjs" in html:
        return "arvancloud"
    if "cf-turnstile" in low or "challenges.cloudflare.com" in low:
        return "turnstile"
    if (
        "just a moment" in low
        or "checking your browser" in low
        or "cf-mitigated: challenge" in low
        or "cf-mitigated: managed_challenge" in low
        or "__cf_chl" in low
        or "cf-chl" in low
        or "challenge-platform" in low
        or "enable javascript and cookies to continue" in low
    ):
        return "cloudflare"
    if "geetest" in low or "initgeetest4" in low:
        return "geetest"
    if "lemin" in low or "cropped_" in low:
        return "lemin"
    if "arcaptcha" in low:
        return "arcaptcha"
    if "recaptcha" in low or "g-recaptcha" in low:
        if "render=" in low or "grecaptcha.execute" in low:
            return "recaptcha_v3"
        return "recaptcha_v2"
    return "unknown"


def _cookie_header(cookies: dict | None) -> str:
    if not cookies:
        return ""
    return "; ".join(f"{k}={v}" for k, v in cookies.items() if k and v is not None)


def _origin(url: str) -> str:
    p = urlparse(url)
    if not p.scheme or not p.netloc:
        return ""
    return f"{p.scheme}://{p.netloc}"


def _site_key(html: str) -> str:
    for pat in (
        r"""data-sitekey\s*=\s*["']([^"']+)["']""",
        r"""data-site-key\s*=\s*["']([^"']+)["']""",
        r"""sitekey["']?\s*[:=]\s*["']([^"']+)["']""",
        r"""[?&]k=([A-Za-z0-9_\-]+)""",
    ):
        m = re.search(pat, html, re.I)
        if m:
            return m.group(1)
    return ""


def _anchor_url(html: str, url: str, site_key: str) -> str:
    m = re.search(
        r"""https?://(?:www\.)?google\.com/recaptcha/(?:api2|enterprise)/anchor\?[^"'\s<>]+""",
        html,
        re.I,
    )
    if m:
        return m.group(0).replace("&amp;", "&")
    if not site_key:
        return ""
    origin = _origin(url)
    co = base64.b64encode(origin.encode("utf-8")).decode("ascii") if origin else ""
    return (
        "https://www.google.com/recaptcha/api2/anchor?ar=1&k="
        + site_key
        + "&co="
        + co
        + "&hl=en"
    )


def _remaining(deadline: float, cap: float = 20.0) -> float:
    return max(0.2, min(cap, deadline - time.monotonic()))


def _result(solver: str, *, cookies: dict | None = None, token: str = "",
            user_agent: str = "") -> dict:
    return {
        "ok": True,
        "solver": solver,
        "cookie": _cookie_header(cookies),
        "user_agent": user_agent or "",
        "token": token or "",
        "error": "",
    }


def _fail(error: str, solver: str = "") -> dict:
    return {
        "ok": False,
        "solver": solver,
        "cookie": "",
        "user_agent": "",
        "token": "",
        "error": error,
    }


def _token_str(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        return str(value)


def _solve_pypasser_http(kind: str, data: dict, deadline: float, pypasser) -> dict | None:
    html = data.get("html") if isinstance(data.get("html"), str) else ""
    url = data.get("url") or ""
    proxy = data.get("proxy") or None
    timeout = _remaining(deadline)
    ua = data.get("user_agent") or ""
    domain = urlparse(url).hostname or ""

    if kind == "recaptcha_v3":
        from pypasser.captcha import recaptcha

        anchor = _anchor_url(html, url, _site_key(html))
        if not anchor:
            raise ValueError("reCAPTCHA V3 site key/anchor URL not found in challenge page")
        res = recaptcha.v3.solve(anchor, proxy=proxy, timeout=timeout)
        return _result("pypasser-recaptcha-v3", token=_token_str(res.response_token),
                       user_agent=res.user_agent or ua)

    if kind == "geetest":
        from pypasser.captcha import geetest

        m = re.search(
            r"""(?:captcha_id|gt4?|geetest_id)["']?\s*[:=]\s*["']([A-Za-z0-9]{16,64})["']""",
            html,
            re.I,
        )
        if not m:
            raise ValueError("GeeTest captcha_id not found in challenge page")
        kwargs = {"risk_type": "auto", "proxy": proxy, "timeout": timeout}
        if ua:
            kwargs["user_agent"] = ua
        res = geetest.v4.solve(m.group(1), **kwargs)
        return _result("pypasser-geetest-v4", token=_token_str(res.response_token))

    if kind == "lemin":
        from pypasser.captcha import lemin

        m = re.search(r"""CROPPED_[A-Za-z0-9_\-]+""", html)
        if not m:
            raise ValueError("Lemin captcha id not found in challenge page")
        kwargs = {"domain": _origin(url), "proxy": proxy, "timeout": timeout}
        if ua:
            kwargs["user_agent"] = ua
        res = lemin.solve(m.group(0), **kwargs)
        return _result("pypasser-lemin", token=_token_str(res.response_token))

    if kind == "arcaptcha":
        from pypasser.captcha import arcaptcha

        key = _site_key(html)
        if not key or not domain:
            raise ValueError("ARCaptcha site key or domain not available")
        res = arcaptcha.solve(key, domain=domain, proxy=proxy, timeout=timeout)
        return _result("pypasser-arcaptcha", token=_token_str(res.response_token))

    return None


def _launch_browser():
    """Return (playwright_context_manager, engine_name) for optional browser solves."""
    errors = []
    for modname in ("patchright.sync_api", "playwright.sync_api"):
        try:
            mod = __import__(modname, fromlist=["sync_playwright"])
            return mod.sync_playwright(), modname.split(".")[0], errors
        except Exception as exc:  # pragma: no cover - optional dependency
            errors.append(f"{modname}: {exc}")
    return None, "", errors


def _solve_pypasser_browser(kind: str, data: dict, deadline: float) -> dict | None:
    url = data.get("url") or ""
    if not url:
        raise ValueError("missing url for browser solver")
    if kind not in ("cloudflare", "turnstile", "recaptcha_v2", "recaptcha_v3"):
        return None
    pw, engine, errors = _launch_browser()
    if pw is None:
        raise RuntimeError(
            "browser solver requires Patchright or Playwright ("
            + "; ".join(errors)
            + ")"
        )
    proxy = data.get("proxy") or None
    headless = os.environ.get("TRIWEB_CAPTCHA_HEADLESS", "1").lower() not in (
        "0", "false", "no", "off"
    )
    timeout = _remaining(deadline)
    try:
        with pw as p:
            launch_kwargs = {"headless": headless}
            if proxy:
                launch_kwargs["proxy"] = {"server": proxy}
            browser = p.chromium.launch(**launch_kwargs)
            context = browser.new_context()
            page = context.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=int(timeout * 1000))
            except Exception:
                pass
            if kind == "cloudflare":
                from pypasser.antibot import cloudflare

                res = cloudflare.solve(page, timeout=timeout)
            elif kind == "turnstile":
                from pypasser.captcha import turnstile

                res = turnstile.solve(page, timeout=timeout)
            elif kind == "recaptcha_v2":
                from pypasser.captcha import recaptcha

                res = recaptcha.v2.solve(page, timeout=timeout)
            else:
                from pypasser.captcha import recaptcha

                res = recaptcha.v3.solve(page, timeout=timeout)
            cookies = dict(res.cookies or {})
            try:
                for c in context.cookies([url]):
                    if c.get("name") and c.get("name") not in cookies:
                        cookies[c["name"]] = c.get("value", "")
            except Exception:
                pass
            ua = res.user_agent or ""
            if not ua:
                try:
                    ua = page.evaluate("() => navigator.userAgent") or ""
                except Exception:
                    ua = ""
            browser.close()
    except Exception as exc:
        raise RuntimeError(f"browser {kind} solve failed: {exc}") from exc
    return _result(
        f"pypasser-{kind}-{engine}",
        cookies=cookies,
        token=_token_str(res.response_token),
        user_agent=ua,
    )


def solve(data: dict, deadline: float) -> dict:
    mode = str(data.get("mode") or "auto").lower()
    if mode in ("off", "0", "none"):
        return _fail("captcha mode is off")
    html = data.get("html") if isinstance(data.get("html"), str) else ""
    kind = detect_kind(data)

    # Built-in dependency-free pure-HTTP solver.
    if kind == "arvancloud" or ("function values()" in html and "__arcsjs" in html):
        try:
            cookies = arvancloud_cookies(html)
            return _result("arvancloud-http", cookies=cookies,
                           user_agent=data.get("user_agent") or "")
        except Exception as exc:
            return _fail(f"arvancloud decode failed: {exc}", "arvancloud-http")

    try:
        import pypasser  # noqa: F401
    except Exception as exc:
        if kind == "unknown":
            return _fail("no supported CAPTCHA/challenge detected in response")
        return _fail(
            f"detected {kind} challenge but optional pypasser package is not installed ({exc})"
        )

    try:
        res = _solve_pypasser_http(kind, data, deadline, pypasser)
        if res is not None:
            return res
    except Exception as exc:
        if mode == "http":
            return _fail(f"{kind} HTTP solve failed: {exc}")
        http_error = str(exc)
    else:
        http_error = ""

    if mode == "http":
        return _fail(f"{kind} challenge has no pure-HTTP solver in http mode")
    try:
        res = _solve_pypasser_browser(kind, data, deadline)
        if res is not None:
            return res
    except Exception as exc:
        return _fail(f"{kind} solve failed: {exc}" + (f" (HTTP: {http_error})" if http_error else ""))
    return _fail(f"no solver available for detected challenge kind: {kind}")


def _emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def main() -> int:
    try:
        raw = sys.stdin.buffer.read(MAX_STDIN + 1)
        if len(raw) > MAX_STDIN:
            _emit(_fail("captcha helper input too large"))
            return 0
        data = json.loads(raw.decode("utf-8", "replace") or "{}")
        if not isinstance(data, dict):
            _emit(_fail("captcha helper input must be a JSON object"))
            return 0
        try:
            timeout_ms = int(data.get("timeout_ms") or 12000)
        except Exception:
            timeout_ms = 12000
        timeout_ms = max(200, min(60000, timeout_ms))
        deadline = time.monotonic() + timeout_ms / 1000.0
        _emit(solve(data, deadline))
    except Exception as exc:
        _emit(_fail(f"captcha helper error: {exc}"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
