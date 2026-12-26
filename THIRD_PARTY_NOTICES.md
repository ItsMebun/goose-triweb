# Third-party notices

`triweb` itself is MIT-licensed — see [`LICENSE`](LICENSE), Copyright (c) 2026
ItsMebun. This file summarizes third-party software, services and references
used by the project. It is informational and is not legal advice; see
[`docs/LICENSE_REVIEW.md`](docs/LICENSE_REVIEW.md) for the full review,
methodology and redistribution checklist.

## Summary

| Component | Version / pin observed | License / terms | How it is used / distributed | Attribution / obligations |
| --- | --- | --- | --- | --- |
| [Goose programming language](https://github.com/aardappel/goose) | Goose v2026.6 (runtime `946b329085cc`) | Apache-2.0 | Source language and native compiler; `goose build` generates and compiles C and links Goose runtime support code into the `triweb` binary. Not vendored in this repo. | Apache-2.0 requires including a copy of the license (and any NOTICE) when distributing the compiled binary; text included at [`licenses/Apache-2.0.txt`](licenses/Apache-2.0.txt). |
| [libcurl](https://curl.se/libcurl/) | System `libcurl.so.4` (test host curl 8.5.0) | curl license (MIT-like) | Loaded dynamically at runtime by `net.c` via `dlopen`/`dlsym` for HTTP(S) transport; also the fallback when libcurl-impersonate is absent or disabled. Not bundled or linked at build time. | Copyright/permission notice included at [`licenses/curl-LICENSE.txt`](licenses/curl-LICENSE.txt) for completeness; no libcurl source is vendored. |
| [libcurl-impersonate](https://github.com/lwthiker/curl-impersonate) | Optional v0.6.1 release shared libraries (`libcurl-impersonate-chrome.so.*`, `libcurl-impersonate-ff.so.*`) fetched on demand | MIT (upstream repo); release libraries also bundle/statically link curl, BoringSSL, nghttp2 and other components under their own notices | Optional v1.5 TLS/HTTP2 fingerprint impersonation: `scripts/install-curl-impersonate.sh` downloads the upstream release tarball into `${TRIWEB_DATA_DIR:-~/.local/share/triweb}/tls` (user's home; no root/system paths). `net.c` loads the `.so` via `dlopen` at runtime and calls `curl_easy_impersonate()`; not bundled in this repo or linked into `triweb`. | Upstream repo MIT notice is included at [`licenses/libcurl-impersonate-LICENSE.txt`](licenses/libcurl-impersonate-LICENSE.txt). Review all other license/NOTICE files in the release and redistribute the `.so` files only with all applicable notices; this repo only ships the MIT download script and attribution. |
| glibc (`libc.so.6`, `libm.so.6`, dynamic loader) | System glibc | LGPL-2.1 (glibc) | Dynamic runtime linkage only; `libm` is required by Goose's JSON/float helpers. | System libraries, not bundled; dynamic linking is the intended LGPL use. Do not statically link glibc without reviewing LGPL relinking obligations. |
| [SearXNG](https://github.com/searxng/searxng) | Optional companion preferred pin `3d7dbb6a3d56a70ee3126750a152168a9baca078` (falls back to shallow default branch if the pin fetch fails) | AGPL-3.0-or-later | Optional self-hosted metasearch companion installed by `scripts/searxng.sh` under `${TRIWEB_DATA_DIR:-~/.local/share/triweb}` (user's home). Spoken to over HTTP; not linked, bundled or vendored in this repo or the `triweb` binary. | If you redistribute a SearXNG checkout or offer a modified version as a network service, comply with AGPL-3.0-or-later (including source availability). The script's unpinned fallback means the installed commit should be recorded/verified if reproducibility matters. Local unmodified use is a separate process. |
| SearXNG Python dependencies | Installed by `pip --target` on demand from upstream requirements without a hash lock (35 distributions observed in the test environment) | Mixed: MIT (~16 incl. classifiers), BSD-3-Clause (~11 incl. classifiers), BSD-2-Clause, Apache-2.0, PSF-2.0, ISC, MPL-2.0, MIT-0, dual/copyright-notice strings | Installed at companion setup time into `${TRIWEB_DATA_DIR:-~/.local/share/triweb}/searxng-deps`; not bundled in this repo or in `triweb`. | Preserve each package's notices. METADATA alone is incomplete: some wheels bundle native libraries with additional notices (e.g. `curl_cffi` bundles libcurl/nghttp2 code), so redistributors must inspect bundled wheel licenses too. |
| DuckDuckGo HTML and Lite endpoints | Public endpoints (no code bundled) | DuckDuckGo service terms and applicable law | Optional keyless web-search backends queried over HTTPS by `triweb`. v1.3 stores plaintext `name=value` session pairs received from DuckDuckGo in per-profile cookie-jar files under the user's cache directory (user runtime data, not distributed). v1.5 can optionally forward CAPTCHA/challenge responses to a local solver helper and replay returned cookies/UA/tokens. | No DuckDuckGo code is bundled. Users are responsible for complying with DuckDuckGo's terms, robots/rate limits and applicable law; `triweb` still reports unsolved CAPTCHA/blocks as typed errors, makes no guarantee of bypass/access, and users can disable solving (`--captcha off`/`TRIWEB_CAPTCHA=off`) or delete the jar files to clear sessions. |
| YouTube search results page | Public endpoint (no code bundled, no API key) | YouTube/Google service terms and applicable law | Optional v1.3 keyless backend (`--backends youtube`, or auto-enabled for `youtube.com`/`m.youtube.com` domains) that fetches the public HTML results page and parses embedded `ytInitialData` JSON. | No YouTube/Google code or API is bundled. Use is subject to YouTube/Google terms and robots/rate-limit rules; `triweb` does not download videos or guarantee access, and unsolved consent/CAPTCHA/block pages remain typed errors (optional v1.5 helper solving applies only where authorized and supported). |
| [OpenCode](https://github.com/anomalyco/opencode) | OpenCode v2.6.6 | MIT | Optional host application for the typed plugin `opencode-plugin/index.ts` (installed as `~/.config/opencode/plugins/triweb.ts`). The plugin imports host-provided `@opencode/plugin` types/APIs. | OpenCode itself is not bundled; the plugin source is this project's MIT code. |
| [PyPasser](https://github.com/xHossein/PyPasser) | Reference/optional dependency (repo inspected for v1.5) | MIT (Copyright (c) 2021 xHossein) | Its ArvanCloud JSFuck `values()` decoder logic was adapted into the optional `triweb_captcha.py` helper (MIT, with attribution in the file header). The helper can also dispatch to a separately installed `pypasser` package for reCAPTCHA V3, GeeTest V4, Lemin, ARCaptcha and browser-backed Cloudflare/Turnstile/reCAPTCHA V2/V3 solving. PyPasser is not vendored or required by the default build/tests. | Keep the upstream MIT notice ([`licenses/PyPasser-LICENSE.txt`](licenses/PyPasser-LICENSE.txt), also referenced in the helper header) when redistributing the helper/adapted decoder. PyPasser's own disclaimer restricts use to educational/research/authorized testing; users must not rely on it for unauthorized access and must comply with target terms and law. |
| Patchright / Playwright | Optional, not installed by this repo | Apache-2.0 / Apache-2.0 | Optional browser automation backends used only by `triweb_captcha.py` in `auto` mode when installed by the user for Turnstile/Cloudflare/reCAPTCHA browser challenges. Not bundled, downloaded or invoked by default tests. | Install and use separately under their licenses and the target site's terms; browser automation is not required for `triweb` or the built-in ArvanCloud decoder. |
| [CloakBrowser](https://github.com/CloakHQ/cloakbrowser) | Reference only (v0.8.x documented) | MIT | Consulted as the anti-bot design reference for v1.1: coherent browser profiles, session-cookie continuity, consistent Origin/Referer, block-page detection, optional proxy. | No CloakBrowser code, Chromium binary, license key or runtime is copied, bundled or executed; attribution given as a design reference. |
| [CamoFox Browser](https://github.com/redf0x1/camofox-browser) | Reference only (repo inspected 2026-12-23) | MIT (Copyright (c) 2025 Jo, Inc) | Consulted as the v1.3 design reference for persistent per-profile cookie/session jars, query-seeded profile rotation and a direct-site YouTube search macro concept. | No CamoFox code, CamoFox/Chromium browser binary, license key, CAPTCHA solver, behavioral humanization or runtime is copied, bundled or executed; v1.5's optional solver helper is independent and based on PyPasser, not CamoFox. Attribution given as a design reference. |
| Node.js / Python standard libraries | Runtime tools | Node.js MIT; Python PSF-2.0 | Used to run the optional OpenCode plugin host/tests/bench scripts; not bundled in `triweb`. | Tooling only. |

## Third-party content in documentation captures

The README and report include captured search-result titles, URLs and snippets
from live queries (for example SearXNG documentation, GitHub repository names,
article summaries and YouTube result metadata). That third-party content remains the property of its
respective authors/sites and is **not** relicensed under MIT by this project;
it is included as factual test/verification output with source URLs.

## Installed copies

`make install` installs the binary under `~/.local/bin`, the plugin under
`~/.config/opencode/plugins`, and the optional `triweb_captcha.py` helper
under `${TRIWEB_DATA_DIR:-~/.local/share/triweb}` (override `DATA_DIR`);
it also copies `LICENSE`, this file and `licenses/` to
`~/.local/share/doc/triweb` (`DOC_DIR`). The installed plugin and helper are
copies of the MIT source files with their SPDX headers. Other scripts/tests/
docs are not installed. If you copy files manually (e.g. the plugin into a
project), keep the MIT notice with the copy. `scripts/install-curl-impersonate.sh`
downloads upstream libcurl-impersonate binaries into the user data directory
on demand and is not run by `make install`.

## Runtime data note

Persistent search-cache files, DuckDuckGo profile cookie jars and health
cooldown files are written under the user's cache directory
(`~/.cache/triweb` by default, or `--cache-dir`/`TRIWEB_CACHE_DIR`). They are
plaintext local runtime data, not repository artifacts or installed
distribution files; remove them to clear cached queries/results, DDG sessions
and backend health state. The optional CAPTCHA helper receives challenge HTML
on stdin and returns cookies/tokens on stdout; it does not keep its own state
files, but returned cookies/tokens live only in the current `triweb` process
memory and are not persisted. Optional libcurl-impersonate libraries installed
by the script live under `~/.local/share/triweb/tls`.

## Optional companion note

SearXNG itself queries third-party search engines under their own terms and
licenses. Operators are responsible for complying with those terms and with
applicable law when using a self-hosted SearXNG instance. `scripts/searxng.sh`
only fetches and configures an unmodified upstream checkout; it does not
relicense or vendor SearXNG.

Automatic CAPTCHA/challenge solving is off-by-install in the sense that it
requires the optional helper (`make install` places it, or set
`TRIWEB_CAPTCHA_HELPER`), and non-ArvanCloud solvers additionally require
optional PyPasser/Patchright/Playwright packages the user installs. Automated
CAPTCHA solving can violate target-site terms or law and is not guaranteed to
work; PyPasser describes itself as intended for educational, research and
authorized testing only. Use `--captcha off`/`TRIWEB_CAPTCHA=off` to disable it.
