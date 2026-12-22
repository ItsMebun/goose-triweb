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
| [SearXNG](https://github.com/searxng/searxng) | Optional companion pin `3d7dbb6a3d56a70ee3126750a152168a9baca078` | AGPL-3.0-or-later | Optional self-hosted metasearch companion installed by `scripts/searxng.sh` under `~/.local/share/triweb` (user's home). Spoken to over HTTP; not linked, bundled or vendored in this repo or the `triweb` binary. | If you redistribute a SearXNG checkout or offer a modified version as a network service, comply with AGPL-3.0-or-later (including source availability). Local unmodified use is a separate process. |
| SearXNG Python dependencies | Installed by `pip --target` on demand (35 distributions in the test environment) | Mixed: MIT, BSD-2/3-Clause, Apache-2.0, PSF-2.0, ISC, MPL-2.0, MIT-0, dual/other | Installed at companion setup time into `~/.local/share/triweb/searxng-deps`; not bundled in this repo or in `triweb`. | Each dependency carries its own license in its package metadata; redistributors of the companion dependency tree must preserve those notices. |
| DuckDuckGo HTML and Lite endpoints | Public endpoints (no code bundled) | DuckDuckGo service terms and applicable law | Optional keyless web-search backends queried over HTTPS by `triweb`. | No DuckDuckGo code is bundled. Users are responsible for complying with DuckDuckGo's terms, robots/rate limits and applicable law; `triweb` reports CAPTCHA/blocks as typed errors and does not solve CAPTCHAs. |
| [OpenCode](https://github.com/anomalyco/opencode) | OpenCode v2.6.6 | MIT | Optional host application for the typed plugin `opencode-plugin/index.ts` (installed as `~/.config/opencode/plugins/triweb.ts`). The plugin imports host-provided `@opencode/plugin` types/APIs. | OpenCode itself is not bundled; the plugin source is this project's MIT code. |
| [CloakBrowser](https://github.com/CloakHQ/cloakbrowser) | Reference only (v0.8.x documented) | MIT | Consulted as the anti-bot design reference for v1.1: coherent browser profiles, session-cookie continuity, consistent Origin/Referer, block-page detection, optional proxy. | No CloakBrowser code, Chromium binary, license key or runtime is copied, bundled or executed; attribution given as a design reference. |
| Node.js / Python standard libraries | Runtime tools | Node.js MIT; Python PSF-2.0 | Used to run the optional OpenCode plugin host/tests/bench scripts; not bundled in `triweb`. | Tooling only. |

## Third-party content in documentation captures

The README and report include captured search-result titles, URLs and snippets
from live queries (for example SearXNG documentation, GitHub repository names
and article summaries). That third-party content remains the property of its
respective authors/sites and is **not** relicensed under MIT by this project;
it is included as factual test/verification output with source URLs.

## Optional companion note

SearXNG itself queries third-party search engines under their own terms and
licenses. Operators are responsible for complying with those terms and with
applicable law when using a self-hosted SearXNG instance. `scripts/searxng.sh`
only fetches and configures an unmodified upstream checkout; it does not
relicense or vendor SearXNG.
