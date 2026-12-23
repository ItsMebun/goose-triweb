# License review — `ItsMebun/goose-triweb`

**Review date:** 2026-12-22; **v1.3 update:** 2026-12-23
**Repository:** `https://github.com/ItsMebun/goose-triweb` (public, MIT)
**Scope:** repository contents at the reviewed commit plus the v1.2/v1.3
working-tree changes (cookie jars, YouTube backend, docs); installed/runtime
dependencies observed in the verification environment; optional SearXNG
companion; live web endpoints used by `triweb`.
**Reviewer note:** this is a good-faith engineering license review based on
inspection of repository files, package metadata, dynamic linkage and upstream
license files. It is **not legal advice**; consult counsel for redistribution,
commercial, or regulated use.

---

## 1. Result summary

| Area | Finding | Status |
| --- | --- | --- |
| Project code | All original code in this repository is MIT-licensed under `LICENSE` (Copyright (c) 2026 ItsMebun). Manual inspection found no copied third-party source files or incompatible snippets vendored into the repo. | OK |
| Goose toolchain/runtime | Goose is Apache-2.0. `triweb` is compiled by Goose, and the compiled binary contains Goose runtime support code (`goose_runtime.c` strings observed). Redistributing binaries requires including Apache-2.0 and any upstream NOTICE. Full Apache-2.0 text added at `licenses/Apache-2.0.txt`. | OK with redistribution notice |
| libcurl | Loaded dynamically from system `libcurl.so.4` via `dlopen`; not linked at build time and not bundled. curl license is MIT-like; text included at `licenses/curl-LICENSE.txt`. | OK |
| glibc (`libc`, `libm`) | Dynamic `DT_NEEDED` only (`libm.so.6`, `libc.so.6`, loader). glibc is LGPL-2.1; system-library dynamic linking only, no glibc files vendored. | OK; avoid static glibc linking without LGPL review |
| SearXNG companion | Optional script fetches pinned upstream `3d7dbb6a...` into the user's home, unmodified. AGPL-3.0-or-later; separate process over HTTP; not vendored or linked. | OK if unmodified/local; AGPL obligations apply if redistributed or modified + offered over network |
| SearXNG Python deps | Installed on demand with `pip --target`; not in repo/binary. Local environment had 35 distributions with MIT/BSD/Apache/PSF/ISC/MPL-2.0/MIT-0/dual/unknown metadata. | OK for local setup; redistributors must preserve each package's notices |
| DuckDuckGo endpoints | Public HTML/Lite HTTP endpoints; no code bundled. Use subject to DuckDuckGo terms and law. v1.3 persistent profile cookie jars are plaintext user runtime data under the cache directory, not distributed. | User responsibility |
| YouTube endpoint | Public HTML results page (`youtube.com/results`) with embedded `ytInitialData`; no code/API bundled and no API key. Use subject to YouTube/Google terms and law. | User responsibility |
| OpenCode plugin | Our plugin file is MIT; imports host-provided `@opencode/plugin`. OpenCode host is MIT, not bundled. | OK |
| CloakBrowser | MIT design reference only (v1.1); no code, binary, license key or runtime copied, bundled or executed. | OK |
| CamoFox Browser | MIT license (Copyright (c) 2025 Jo, Inc), inspected as a v1.3 design reference for persistent profile cookies and a direct-site YouTube search concept; no code, browser runtime, license key, CAPTCHA solver or behavioral humanization copied, bundled or executed. | OK |
| Live-output snippets in docs | Third-party snippets/article summaries captured for verification remain property of their sources; not covered by project MIT license. | Noted; attribution/source URLs present |

**Overall finding:** the repository's licensing is internally consistent and
redistributable under MIT for its original code, provided binary redistributors
also include the Apache-2.0 text for Goose runtime and respect optional
SearXNG AGPL obligations if they distribute or network-host a modified SearXNG.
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

---

## 3. Component-by-component review

### 3.1 Project code (MIT)

- `LICENSE`: standard MIT License, Copyright (c) 2026 ItsMebun.
- Source/script files carry short `SPDX-License-Identifier: MIT` headers (Goose, C, plugin, shell, Python, Makefile) to make the project license explicit per file. The installed plugin inherits the header because it is copied verbatim.
- Repository source files (`triweb.goose`, `net.c`, `opencode-plugin/index.ts`,
  `scripts/searxng.sh`, `tests/*.py`, `bench/*.py`, `Makefile`, docs) were
  written for this project; no third-party source headers or copied code were
  found.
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

- `net.c` loads `libcurl.so.4` (fallback `libcurl-gnutls.so.4`) with `dlopen`
  at runtime; `ldd triweb` does not list libcurl.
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
  the cache directory) are not a CAPTCHA solver or a guarantee of access.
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
  this repository.

### 3.10 Documentation captures and third-party content

- README/report contain captured search result titles, URLs and snippets from
  live queries and a third-party article summary. Those remain third-party
  content, are identified by source URL, and are excluded from the project's
  MIT license grant; the MIT license covers the original code and docs
  authored by the project.
- Benchmarks/results are factual measurements, not third-party creative works.

---

## 4. Redistribution checklist

### If you redistribute source only

- Keep [`LICENSE`](../LICENSE) (MIT) with its copyright notice.
- Keep this review, [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md),
  [`LIMITATIONS.md`](LIMITATIONS.md) and [`licenses/`](../licenses/) for
  informational attribution and accuracy. `make install` copies the license
  notices to `~/.local/share/doc/triweb`.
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
- Upstream licenses/terms can change; re-check before redistribution. This
  v1.3 update added YouTube endpoint terms and the CamoFox (MIT) design
  reference to the reviewed scope; no dependency or vendored code was added.
- Persistent cache files and DDG cookie jars are runtime user data under the
  cache directory, not distributed with the repository or install, but they
  can contain sensitive query/result/session data and are not encrypted.
- This document is not legal advice.
