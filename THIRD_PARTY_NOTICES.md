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
| [libcurl](https://curl.se/libcurl/) | System `libcurl.so.4` (test host curl 8.5.0) | curl license (MIT-like) | Loaded dynamically at runtime by `net.c` via `dlopen`/`dlsym` for HTTP(S) transport. Not bundled or linked at build time. | Copyright/permission notice included at [`licenses/curl-LICENSE.txt`](licenses/curl-LICENSE.txt) for completeness; no libcurl source is vendored. |
| glibc (`libc.so.6`, `libm.so.6`, dynamic loader) | System glibc | LGPL-2.1 (glibc) | Dynamic runtime linkage only; `libm` is required by Goose's JSON/float helpers. | System libraries, not bundled; dynamic linking is the intended LGPL use. Do not statically link glibc without reviewing LGPL relinking obligations. |
| [SearXNG](https://github.com/searxng/searxng) | Optional companion preferred pin `3d7dbb6a3d56a70ee3126750a152168a9baca078` (falls back to shallow default branch if the pin fetch fails) | AGPL-3.0-or-later | Optional self-hosted metasearch companion installed by `scripts/searxng.sh` under `${TRIWEB_DATA_DIR:-~/.local/share/triweb}` (user's home). Spoken to over HTTP; not linked, bundled or vendored in this repo or the `triweb` binary. | If you redistribute a SearXNG checkout or offer a modified version as a network service, comply with AGPL-3.0-or-later (including source availability). The script's unpinned fallback means the installed commit should be recorded/verified if reproducibility matters. Local unmodified use is a separate process. |
| SearXNG Python dependencies | Installed by `pip --target` on demand from upstream requirements without a hash lock (35 distributions observed in the test environment) | Mixed: MIT (~16 incl. classifiers), BSD-3-Clause (~11 incl. classifiers), BSD-2-Clause, Apache-2.0, PSF-2.0, ISC, MPL-2.0, MIT-0, dual/copyright-notice strings | Installed at companion setup time into `${TRIWEB_DATA_DIR:-~/.local/share/triweb}/searxng-deps`; not bundled in this repo or in `triweb`. | Preserve each package's notices. METADATA alone is incomplete: some wheels bundle native libraries with additional notices (e.g. `curl_cffi` bundles libcurl/nghttp2 code), so redistributors must inspect bundled wheel licenses too. |
| DuckDuckGo HTML and Lite endpoints | Public endpoints (no code bundled) | DuckDuckGo service terms and applicable law | Optional keyless web-search backends queried over HTTPS by `triweb`. v1.3 stores plaintext `name=value` session pairs received from DuckDuckGo in per-profile cookie-jar files under the user's cache directory (user runtime data, not distributed). | No DuckDuckGo code is bundled. Users are responsible for complying with DuckDuckGo's terms, robots/rate limits and applicable law; `triweb` reports CAPTCHA/blocks as typed errors, does not solve CAPTCHAs, and users can delete the jar files to clear sessions. |
| YouTube search results page | Public endpoint (no code bundled, no API key) | YouTube/Google service terms and applicable law | Optional v1.3 keyless backend (`--backends youtube`, or auto-enabled for `youtube.com`/`m.youtube.com` domains) that fetches the public HTML results page and parses embedded `ytInitialData` JSON. | No YouTube/Google code or API is bundled. Use is subject to YouTube/Google terms and robots/rate-limit rules; `triweb` does not download videos, bypass consent/CAPTCHA pages or guarantee access, and reports blocks/CAPTCHAs as typed errors. |
| [OpenCode](https://github.com/anomalyco/opencode) | OpenCode v2.6.6 | MIT | Optional host application for the typed plugin `opencode-plugin/index.ts` (installed as `~/.config/opencode/plugins/triweb.ts`). The plugin imports host-provided `@opencode/plugin` types/APIs. | OpenCode itself is not bundled; the plugin source is this project's MIT code. |
| [CloakBrowser](https://github.com/CloakHQ/cloakbrowser) | Reference only (v0.8.x documented) | MIT | Consulted as the anti-bot design reference for v1.1: coherent browser profiles, session-cookie continuity, consistent Origin/Referer, block-page detection, optional proxy. | No CloakBrowser code, Chromium binary, license key or runtime is copied, bundled or executed; attribution given as a design reference. |
| [CamoFox Browser](https://github.com/redf0x1/camofox-browser) | Reference only (repo inspected 2026-12-23) | MIT (Copyright (c) 2025 Jo, Inc) | Consulted as the v1.3 design reference for persistent per-profile cookie/session jars, query-seeded profile rotation and a direct-site YouTube search macro concept. | No CamoFox code, CamoFox/Chromium browser binary, license key, CAPTCHA solver, behavioral humanization or runtime is copied, bundled or executed; attribution given as a design reference. |
| Node.js / Python standard libraries | Runtime tools | Node.js MIT; Python PSF-2.0 | Used to run the optional OpenCode plugin host/tests/bench scripts; not bundled in `triweb`. | Tooling only. |

## Third-party content in documentation captures

The README and report include captured search-result titles, URLs and snippets
from live queries (for example SearXNG documentation, GitHub repository names,
article summaries and YouTube result metadata). That third-party content remains the property of its
respective authors/sites and is **not** relicensed under MIT by this project;
it is included as factual test/verification output with source URLs.

## Installed copies

`make install` installs only the binary and plugin under `~/.local/bin` and
`~/.config/opencode/plugins`; it also copies `LICENSE`, this file and
`licenses/` to `~/.local/share/doc/triweb` (`DOC_DIR`). The installed plugin
is a copy of the MIT source file with its SPDX header. Scripts/tests/docs are
not installed. If you copy files manually (e.g. the plugin into a project),
keep the MIT notice with the copy.

## Runtime data note

Persistent search-cache files and v1.3 DuckDuckGo profile cookie jars are
written under the user's cache directory (`~/.cache/triweb` by default, or
`--cache-dir`/`TRIWEB_CACHE_DIR`). They are plaintext local runtime data, not
repository artifacts or installed distribution files; remove them to clear
cached queries/results and DuckDuckGo sessions.

## Optional companion note

SearXNG itself queries third-party search engines under their own terms and
licenses. Operators are responsible for complying with those terms and with
applicable law when using a self-hosted SearXNG instance. `scripts/searxng.sh`
only fetches and configures an unmodified upstream checkout; it does not
relicense or vendor SearXNG.
