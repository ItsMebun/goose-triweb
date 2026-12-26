# License review — `ItsMebun/goose-triweb`

**Review date:** 2026-12-22; **v1.3 update:** 2026-12-23; **v1.4/v1.5 update:** 2026-12-26
**Repository:** `https://github.com/ItsMebun/goose-triweb` (public, MIT)
**Scope:** repository contents at the reviewed commit plus the v1.4/v1.5
changes (`net.c` TLS/process shim, `triweb_captcha.py` optional CAPTCHA
helper, `scripts/install-curl-impersonate.sh`, license texts, docs, tests);
installed/runtime dependencies observed in the verification environment;
optional SearXNG companion, optional libcurl-impersonate/PyPasser/browser
solver components; live web endpoints used by `triweb`. v1.4/v1.5 changes
were present as uncommitted working-tree changes at the time of this review.
**Reviewer note:** this is a good-faith engineering license review based on
inspection of repository files, package metadata, dynamic linkage and upstream
license files. It is **not legal advice**; consult counsel for redistribution,
commercial, or regulated use.

---

## 1. Result summary

| Area | Finding | Status |
| --- | --- | --- |
| Project code | All original code in this repository is MIT-licensed under `LICENSE` (Copyright (c) 2026 ItsMebun). `triweb_captcha.py` incorporates a decoder adapted from MIT-licensed PyPasser (Copyright (c) 2021 xHossein), with attribution in the file header and a full MIT notice at `licenses/PyPasser-LICENSE.txt`; no PyPasser package is vendored. | OK with attribution |
| Goose toolchain/runtime | Goose is Apache-2.0. `triweb` is compiled by Goose, and the compiled binary contains Goose runtime support code (`goose_runtime.c` strings observed). Redistributing binaries requires including Apache-2.0 and any upstream NOTICE. Full Apache-2.0 text added at `licenses/Apache-2.0.txt`. | OK with redistribution notice |
| libcurl | Stock libcurl is loaded dynamically (`libcurl.so.4`, fallback `libcurl-gnutls.so.4`/`libcurl.so`) via `dlopen`; not linked at build time and not bundled. curl license is MIT-like; text included at `licenses/curl-LICENSE.txt`. | OK |
| libcurl-impersonate | Optional v1.5 runtime libraries downloaded by `scripts/install-curl-impersonate.sh` into the user's home; not bundled or linked into `triweb`. Upstream repo is MIT (Copyright (c) 2022 lwthiker; notice at `licenses/libcurl-impersonate-LICENSE.txt`), but release `.so` files bundle/statically link curl, BoringSSL, nghttp2 and other components under their own notices. | OK for download script/attribution; redistributors of the `.so` files must review all upstream notices |
| glibc (`libc`, `libm`) | Dynamic `DT_NEEDED` only (`libm.so.6`, `libc.so.6`, loader). glibc is LGPL-2.1; system-library dynamic linking only, no glibc files vendored. | OK; avoid static glibc linking without LGPL review |
| SearXNG companion | Optional script fetches pinned upstream `3d7dbb6a...` into the user's home, unmodified. AGPL-3.0-or-later; separate process over HTTP; not vendored or linked. | OK if unmodified/local; AGPL obligations apply if redistributed or modified + offered over network |
| SearXNG Python deps | Installed on demand with `pip --target`; not in repo/binary. Local environment had 35 distributions with MIT/BSD/Apache/PSF/ISC/MPL-2.0/MIT-0/dual/unknown metadata. | OK for local setup; redistributors must preserve each package's notices |
| DuckDuckGo endpoints | Public HTML/Lite HTTP endpoints; no code bundled. Use subject to DuckDuckGo terms and law. v1.3 persistent profile cookie jars are plaintext user runtime data under the cache directory, not distributed. v1.5 optionally forwards challenge responses to a local CAPTCHA helper and replays returned cookies/UA/tokens; automated CAPTCHA solving carries ToS/legal/reliability risk. | User responsibility |
| YouTube endpoint | Public HTML results page (`youtube.com/results`) with embedded `ytInitialData`; no code/API bundled and no API key. Use subject to YouTube/Google terms and law. | User responsibility |
| OpenCode plugin | Our plugin file is MIT; imports host-provided `@opencode/plugin`. OpenCode host is MIT, not bundled. | OK |
| CloakBrowser | MIT design reference only (v1.1); no code, binary, license key or runtime copied, bundled or executed. | OK |
| CamoFox Browser | MIT license (Copyright (c) 2025 Jo, Inc), inspected as a v1.3 design reference for persistent profile cookies and a direct-site YouTube search concept; no code, browser runtime, license key, CAPTCHA solver or behavioral humanization copied, bundled or executed. | OK |
| PyPasser | MIT (Copyright (c) 2021 xHossein); ArvanCloud JSFuck `values()` decoder logic adapted into `triweb_captcha.py` with attribution; full MIT text at `licenses/PyPasser-LICENSE.txt`. The optional `pypasser` Python package is not bundled or installed by this repo. | OK with attribution; optional package under its own license/terms |
| Patchright / Playwright | Optional browser automation packages (Apache-2.0), not vendored, downloaded or installed by this repo. Used by `triweb_captcha.py` only if separately installed by the user; browser binaries are covered by their own upstream notices. | User-installed optional dependency |
| Live-output snippets in docs | Third-party snippets/article summaries captured for verification remain property of their sources; not covered by project MIT license. | Noted; attribution/source URLs present |

**Overall finding:** the repository's licensing is internally consistent and
redistributable under MIT for its original code, provided binary redistributors
also include the Apache-2.0 text for Goose runtime and respect optional
SearXNG AGPL obligations if they distribute or network-host a modified SearXNG.
The v1.5 helper's adapted PyPasser decoder carries attribution and the upstream
MIT notice; optional libcurl-impersonate release `.so` files and optional
PyPasser/Patchright/Playwright packages are not bundled, and redistributors of
those separately obtained components must also preserve their upstream notices.
No license conflict was found in the reviewed scope.

---

## 2. Method and evidence

1. Read `LICENSE`, all source/scripts/tests/plugin files, `Makefile`,
   `triweb.build`, `README.md` and prior `THIRD_PARTY_NOTICES.md`.
2. Checked local Goose source snapshot license (`LICENSE` in the Goose v2026.6
   source tree, Apache License 2.0) and confirmed the compiled `triweb` binary
   contains Goose runtime strings (`goose_runtime.c`, stack/runtime messages).
3. Inspected dynamic dependencies with `ldd` and `readelf -d` on the built
   binary: only `libm.so.6`, `libc.so.6` and the dynamic loader.
4. Inspected SearXNG checkout pin (`git rev-parse HEAD` =
   `3d7dbb6a3d56a70ee3126750a152168a9baca078`) and its `LICENSE`
   (GNU AGPL v3) and SPDX headers (`AGPL-3.0-or-later`).
5. Inspected installed SearXNG dependency `*.dist-info/METADATA` license
   metadata in the local companion installation (`~/.local/share/triweb/searxng-deps`).
6. Checked upstream repository license metadata for Goose, OpenCode, SearXNG
   and CloakBrowser via the GitHub API; inspected the cloned CamoFox repo's
   `LICENSE` (MIT, Copyright (c) 2025 Jo, Inc) and `package.json` (`MIT`) for
   the v1.3 design-reference review.
7. Added license texts for Apache-2.0 and curl under `licenses/` and linked
   them from `THIRD_PARTY_NOTICES.md`.
8. For the v1.4/v1.5 update, inspected `triweb_captcha.py`, the rewritten
   `net.c`, `scripts/install-curl-impersonate.sh`, `Makefile`,
   `THIRD_PARTY_NOTICES.md` and `docs/LIMITATIONS.md`; verified upstream
   repository licenses for PyPasser (MIT, Copyright (c) 2021 xHossein) and
   libcurl-impersonate v0.6.1 (MIT, Copyright (c) 2022 lwthiker); added
   `licenses/PyPasser-LICENSE.txt` and
   `licenses/libcurl-impersonate-LICENSE.txt` and linked them from
   `THIRD_PARTY_NOTICES.md` and `licenses/README.md`. Optional Python packages
   (PyPasser, Patchright, Playwright) and downloaded libcurl-impersonate
   release `.so` files were not present as installed dependencies in the test
   environment, so their bundled third-party notices were not exhaustively
   recatalogued.

---

## 3. Component-by-component review

### 3.1 Project code (MIT)

- `LICENSE`: standard MIT License, Copyright (c) 2026 ItsMebun.
- Source/script files carry short `SPDX-License-Identifier: MIT` headers (Goose, C, plugin, shell, Python, Makefile) to make the project license explicit per file. The installed plugin inherits the header because it is copied verbatim.
- Repository source files (`triweb.goose`, `net.c`, `opencode-plugin/index.ts`,
  `scripts/searxng.sh`, `scripts/install-curl-impersonate.sh`, `tests/*.py`,
  `bench/*.py`, `Makefile`, docs) were written for this project. The v1.5
  `triweb_captcha.py` helper is also project code except for its built-in
  ArvanCloud JSFuck `values()` decoder, whose logic is adapted from MIT-licensed
  PyPasser (Copyright (c) 2021 xHossein); the file header and
  `THIRD_PARTY_NOTICES.md` state the adaptation and the upstream MIT notice is
  included at `licenses/PyPasser-LICENSE.txt`. No PyPasser package files or
  other third-party source files are vendored.
- The C shim declares libcurl public ABI constants and type names locally
  (facts/constants, not copied libcurl implementation) and includes Goose's
  generated `goose.h` at build time.
- `tests/` and `bench/` use Python standard library only (PSF-2.0 tooling; no
  bundled Python code).

### 3.2 Goose toolchain and generated runtime (Apache-2.0)

- Goose programming language: `https://github.com/aardappel/goose`,
  Apache-2.0; tested version `Goose v2026.6 (runtime 946b329085cc)`.
- `triweb.build` names `net.c` as C sidecar; build output includes Goose
  runtime support code (Apache-2.0). The repo does not vendor Goose itself.
- Apache-2.0 §4 obligations for redistributing the compiled binary include
  providing a copy of the Apache License and retaining any NOTICE/attribution
  notices. No upstream NOTICE file was present in the local Goose source
  snapshot; check upstream releases when distributing binaries.
- Full license text: [`licenses/Apache-2.0.txt`](../licenses/Apache-2.0.txt).
- Goose source includes its own `third_party/` directory (e.g. TinyCC for the
  compiler project) for building Goose itself. Those components are not copied
  into this repository; if you redistribute the Goose compiler, review Goose's
  own notices separately.

### 3.3 libcurl (curl license, MIT-like)

- `net.c` loads `libcurl.so.4` (fallbacks `libcurl-gnutls.so.4`, `libcurl.so`)
  with `dlopen` at runtime; `ldd triweb` does not list libcurl. The optional
  v1.5 libcurl-impersonate libraries are loaded the same way and are not
  linked at build time.
- No libcurl headers, source or static library are included in the repository.
- curl license text included at
  [`licenses/curl-LICENSE.txt`](../licenses/curl-LICENSE.txt) to preserve the
  copyright/permission notice and for completeness if the binary is packaged
  with libcurl.

### 3.4 glibc / libm (LGPL-2.1)

- The built binary's only `DT_NEEDED` entries are `libm.so.6`, `libc.so.6` and
  the loader. Goose's JSON/float support requires libm.
- glibc is dynamically linked as a system library; no glibc binaries or source
  are vendored. Dynamic linking is consistent with LGPL-2.1; static linking
  would require a separate LGPL relinking review.

### 3.5 SearXNG companion (AGPL-3.0-or-later)

- `scripts/searxng.sh` is this project's MIT code. At the user's request it
  fetches an unmodified upstream checkout pinned to
  `3d7dbb6a3d56a70ee3126750a152168a9baca078` under
  `~/.local/share/triweb/searxng` (fallback: shallow default branch) and
  installs Python dependencies into `~/.local/share/triweb/searxng-deps`.
- SearXNG is licensed AGPL-3.0-or-later (upstream `LICENSE` is GNU AGPL v3;
  source headers declare `SPDX-License-Identifier: AGPL-3.0-or-later`).
- `triweb` communicates with SearXNG only over HTTP on `127.0.0.1`; it does not
  link, embed or relicense SearXNG. The `triweb` binary itself remains MIT.
- **Local personal use of unmodified SearXNG:** generally no distribution
  obligation is triggered by installing/running it locally.
- **Redistributing SearXNG or modifying it and making it available as a
  network service:** AGPL-3.0-or-later requires providing corresponding source
  and license notices to network users. The triweb repo does not bundle SearXNG
  source, so the MIT license on this repo does not cover a SearXNG checkout.
- SearXNG's Python dependencies: 35 `.dist-info` distributions were observed in
  the local test setup. Raw `License`/`License-Expression` fields gave MIT (13),
  BSD-3-Clause (9), BSD-2-Clause (1), Apache-2.0 (1), PSF-2.0 (1), ISC (1),
  MPL-2.0 (1), MIT-0 (1), one "Dual License" string and one copyright-notice
  string. Five entries lacked a clean license field but carried OSI classifiers:
  three MIT (`blinker`, `markdown-it-py`, `mdurl`) and two BSD (`itsdangerous`,
  `Jinja2`), bringing approximate totals to MIT ~16 and BSD-3 ~11. Some wheels
  bundle third-party native libraries whose notices are not captured by
  METADATA alone (for example `curl_cffi` bundles libcurl/nghttp2 symbols under
  an MIT package license), so redistributors must inspect bundled wheel
  licenses, not just package metadata. Dependencies are installed on demand by
  pip from upstream requirements without a hash lock, not shipped in this repo
  or binary.

### 3.6 OpenCode plugin (MIT host, MIT plugin source)

- `opencode-plugin/index.ts` is original MIT code in this repo; it imports
  `Plugin` from host-provided `@opencode/plugin` and calls Node standard
  libraries. OpenCode v2.6.6 is MIT. OpenCode is not bundled; users install it
  separately.
- The plugin invokes the compiled `triweb` binary; it does not embed OpenCode
  runtime code.

### 3.7 DuckDuckGo endpoints and live services

- No DuckDuckGo code/assets are bundled. `triweb` optionally queries public
  DuckDuckGo HTML/Lite endpoints over HTTPS.
- Use is subject to DuckDuckGo's service terms and applicable law. The v1.1
  transport hardening (consistent browser profiles, vqd session-cookie
  continuity, retries, typed block/CAPTCHA errors, optional proxy) and the
  v1.3 persistent per-profile cookie jars (plaintext user runtime data under
  the cache directory) were not CAPTCHA solvers or guarantees of access.
  v1.5 adds an optional local CAPTCHA/challenge helper and TLS/HTTP2
  fingerprint impersonation; both are best-effort, do not guarantee bypass or
  access, and automated CAPTCHA solving may violate target-site terms or law.
  Users must only use them where authorized and remain responsible for
  compliance, rate limits and the data they send to any configured helper,
  proxy or optional solver.
- No YouTube/Google code or API is bundled. The v1.3 direct YouTube backend
  fetches the public search results HTML page and parses embedded JSON without
  an API key; use is subject to YouTube/Google service terms, robots/rate-limit
  rules and applicable law. `triweb` does not download videos, bypass consent
  or CAPTCHA pages, or guarantee access.

### 3.8 CloakBrowser reference (MIT)

- CloakBrowser is MIT-licensed. This project used its documented design
  principles as a reference for plain-HTTP anti-bot hardening (coherent browser
  profiles, cookie continuity, consistent Origin/Referer, block-page detection,
  optional proxy).
- No CloakBrowser source code, C++ patches, Chromium binaries, license keys or
  runtime are present in this repository or binary.

### 3.9 CamoFox Browser reference (MIT)

- `redf0x1/camofox-browser` is MIT-licensed (Copyright (c) 2025 Jo, Inc) as
  observed in its repository `LICENSE` and `package.json` on 2026-12-23.
- This project consulted its documented design ideas as a reference for v1.3
  plain-HTTP hardening: persistent per-profile cookie/session jars, rotating
  profiles by attempt/query, and direct-site YouTube search (`@youtube_search`
  macro concept).
- No CamoFox source code, CamoFox/Chromium binary, license key, CAPTCHA solver,
  behavioral humanization, browser patch or runtime is present in this
  repository or binary. All v1.3 implementation code is original Goose/C in
  this repository. The later v1.5 CAPTCHA helper is independent and based on
  PyPasser (see §3.11), not CamoFox.

### 3.10 Documentation captures and third-party content

- README/report contain captured search result titles, URLs and snippets from
  live queries and a third-party article summary. Those remain third-party
  content, are identified by source URL, and are excluded from the project's
  MIT license grant; the MIT license covers the original code and docs
  authored by the project.
- Benchmarks/results are factual measurements, not third-party creative works.

### 3.11 v1.5 optional TLS impersonation and CAPTCHA helper components

- **libcurl-impersonate:** `scripts/install-curl-impersonate.sh` (project MIT
  code) downloads the upstream `lwthiker/curl-impersonate` release archive for
  the detected architecture (default `v0.6.1`) and extracts runtime
  `libcurl-impersonate-*.so*` libraries into
  `${TRIWEB_DATA_DIR:-~/.local/share/triweb}/tls` under the user's home; it
  does not write system paths or run as root. The libraries are not bundled,
  linked, or installed by `make install`. Upstream repository license is MIT
  (Copyright (c) 2022 lwthiker), with notice included at
  [`licenses/libcurl-impersonate-LICENSE.txt`](../licenses/libcurl-impersonate-LICENSE.txt).
  However, the release shared libraries bundle/statically link curl, BoringSSL,
  nghttp2 and other third-party components under their own licenses; anyone
  redistributing those `.so` files must inspect the upstream release notices
  and comply with all of them. `net.c` loads them with `dlopen` at runtime and
  calls `curl_easy_impersonate()`; no upstream source is copied into this repo.
- **PyPasser:** upstream is MIT-licensed (Copyright (c) 2021 xHossein). The
  built-in ArvanCloud JSFuck `values()` decoder in `triweb_captcha.py` is
  adapted from PyPasser logic, with attribution in the helper header,
  `THIRD_PARTY_NOTICES.md`, and the full upstream MIT notice at
  [`licenses/PyPasser-LICENSE.txt`](../licenses/PyPasser-LICENSE.txt). The
  `pypasser` Python package itself is not vendored, bundled, or required; if
  the user separately installs it, `triweb_captcha.py` can dispatch to its
  reCAPTCHA V3, GeeTest V4, Lemin, ARCaptcha and browser-backed solvers. Any
  such separately installed package and its transitive dependencies remain
  under their own licenses and must be reviewed by the installer/
  redistributor. PyPasser's documentation states it is intended for
  educational, research and authorized testing; automated CAPTCHA solving may
  violate target-site terms or law.
- **Patchright / Playwright:** optional browser automation packages
  (Apache-2.0 upstream) used only by `triweb_captcha.py` in `auto` mode when
  separately installed by the user, together with a browser binary; not
  downloaded, bundled or invoked by this repository or its default tests. No
  paid CAPTCHA service is integrated. Browser binaries and any packages the
  user installs carry their own licenses/notices.
- **Installed helper:** `make install` copies the MIT project helper
  `triweb_captcha.py` (with its SPDX header and PyPasser attribution) to
  `${TRIWEB_DATA_DIR:-~/.local/share/triweb}/triweb_captcha.py`; `make
  uninstall` removes that copy. The helper is not linked into the binary. It
  executes local Python code with the user's privileges and receives challenge
  HTML, headers, cookies, user-agent and optional proxy URL on stdin (see
  `LIMITATIONS.md` §1.5); it is trusted local code, not a sandboxed service.
- **CA bundle env hooks:** v1.5 custom CA bundle support (`TRIWEB_CAINFO`,
  `CURL_CA_BUNDLE`, `SSL_CERT_FILE`) only selects a user-supplied certificate
  file for libcurl; no certificates or keys are bundled.

---

## 4. Redistribution checklist

### If you redistribute source only

- Keep [`LICENSE`](../LICENSE) (MIT) with its copyright notice.
- Keep this review, [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md),
  [`LIMITATIONS.md`](LIMITATIONS.md) and [`licenses/`](../licenses/) for
  informational attribution and accuracy. `make install` copies `LICENSE`,
  `THIRD_PARTY_NOTICES.md` and all files in `licenses/` (including the
  PyPasser and libcurl-impersonate MIT notices) to
  `~/.local/share/doc/triweb`.
- If you redistribute the optional `triweb_captcha.py` helper, keep its SPDX/
  PyPasser attribution and [`licenses/PyPasser-LICENSE.txt`](../licenses/PyPasser-LICENSE.txt);
  do not imply PyPasser, Patchright/Playwright or libcurl-impersonate endorse
  this project.
- Do not state that third-party services or projects (DuckDuckGo, YouTube,
  SearXNG, OpenCode, CloakBrowser, CamoFox, Goose) endorse this project.

### If you redistribute a compiled `triweb` binary

- Include the MIT license notice (`LICENSE`).
- Include the Apache-2.0 license text (`licenses/Apache-2.0.txt`) and any Goose
  NOTICE file shipped with the Goose version you used, because the binary
  contains Goose runtime support code.
- Include the curl license notice (`licenses/curl-LICENSE.txt`) if you package
  in a context where libcurl notice is required or you bundle libcurl; the
  tested binary dynamically loads the host's `libcurl.so.4` and does not embed
  libcurl.
- `libcurl-impersonate` is not embedded in the binary; if you redistribute its
  downloaded `.so` files alongside triweb, include
  `licenses/libcurl-impersonate-LICENSE.txt` and all notices for the other
  components bundled in the upstream release (curl, BoringSSL, nghttp2, etc.).
  If you distribute any optional CAPTCHA solver packages/browsers, include
  their notices separately.
- Do not statically link glibc without completing an LGPL-2.1 relinking review.
- For optional SearXNG: if you also redistribute the SearXNG checkout or
  dependencies, include their licenses (AGPL-3.0-or-later and each pip
  package's license). If you modify SearXNG and expose it over a network,
  provide corresponding source per AGPL.

---

## 5. Open items / limitations of this review

- This review is not exhaustive automated license scanning (e.g. SCANOSS,
  FOSSA); it is a manual review of this small repository and its observed
  runtime/build dependencies.
- Five SearXNG Python dependency METADATA entries lacked a simple license field;
  their OSI classifiers were inspected, but bundled native libraries inside
  wheels (e.g. `curl_cffi`) were not individually recatalogued because they are
  not redistributed by this repo. The pip dependency install is not hash-locked
  and `scripts/searxng.sh` can fall back from the preferred pin to the default
  branch if the pinned fetch fails.
- The Goose compiler's own `third_party/` dependencies (e.g. TinyCC for
  building Goose) are outside this repo's distribution scope and were not
  audited in detail; review them if you redistribute Goose itself.
- Upstream licenses/terms can change; re-check before redistribution. The
  v1.3 update added YouTube endpoint terms and the CamoFox (MIT) design
  reference to the reviewed scope; the v1.4/v1.5 update added the optional
  libcurl-impersonate, PyPasser, Patchright/Playwright, TLS-impersonation and
  CAPTCHA-helper scope. Upstream MIT license texts for PyPasser and
  libcurl-impersonate were verified and added under `licenses/`; optional
  Python packages and downloaded release `.so` files were not installed for
  package-level/notice-file audit and remain the user/redistributor's
  responsibility. Automated CAPTCHA solving and fingerprint impersonation also
  raise target-site terms-of-service and possibly legal issues that this
  engineering review does not resolve.
- v1.5 CAPTCHA-helper returned cookies/user-agent/tokens live only in process
  memory, but the helper receives challenge HTML/headers/cookies/proxy on
  stdin and is trusted local code that can read/write anything the user can;
  optional screenshots/browser state or solver network traffic depend on the
  helper and packages installed. Only run trusted helper code and only where
  automated access is authorized.
- Persistent cache files and DDG cookie jars are runtime user data under the
  cache directory, not distributed with the repository or install, but they
  can contain sensitive query/result/session data and are not encrypted.
- This document is not legal advice.
