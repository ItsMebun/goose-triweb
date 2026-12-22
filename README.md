# triweb — goose-triweb

**Keyless, no-API-key, provenance-aware web search with triangulated evidence, written in Goose and embedded as a typed OpenCode tool.**

**Current documentation release: `v1.1.3`** — compiled code remains `triweb 1.1` (anti-bot/session hardening informed by [CloakBrowser](https://github.com/CloakHQ/cloakbrowser), see [Transport hardening](#transport-hardening-cloakbrowser-informed)); tags `v1.1.1`–`v1.1.3` are documentation/license/limitations updates. See [docs/LIMITATIONS.md](docs/LIMITATIONS.md) for the full audit of known limitations.

`triweb` fuses independent search backends (optional self-hosted SearXNG, DuckDuckGo HTML with `vqd`, DuckDuckGo Lite), clusters duplicate URLs, grounds results against query terms, and attaches explicit confidence, missing terms, per-source evidence and a hop/error ledger. It is a single native binary compiled with `goose build` from `triweb.goose` plus a 273-line C transport shim (`net.c`). All parsing, normalization, URL canonicalization, clustering, scoring, fusion, confidence, retry/fallback policy and semantic typed error mapping are in Goose; `net.c` only maps libcurl transport failures to numeric transport codes and enforces URL/byte/timeout limits.

No API key, account, billing, Docker, root access, or background service is required for `triweb` itself. An optional user-space SearXNG companion can be installed under your home directory; without it, `triweb` falls back to DuckDuckGo HTML and DDG Lite.

Real live CLI capture from this repository's verification run (`--format jsonl`, one result requested, 2026-12-22; abbreviated only where marked):

```json
{"type":"meta","schema":"triweb.result.v1","ok":true,"query":{"text":"searxng documentation","domain":null,"top":1,"freshness":"any","mode":"balanced","backends":"auto","analyzed_terms":["searxng","documentation"],"retries":1,"max_time_ms":5000},"triangulation":{"candidate_evidence":10,"cluster_count":10,"returned":1,"corroborated_results":0,"multi_backend_results":0,"mean_confidence":0.7500,"backends_used":["searxng"],"backends_failed":[],"diversity_skipped":0},"hops":[{"backend":"searxng","attempt":1,"stage":"json","status":200,"outcome":"ok","error":null,"results":10,"elapsed_ms":3269.3,"url":"http://127.0.0.1:8888/search?q=searxng+documentation&format=json&language=en&safesearch=0","message":""}],"stats":{"elapsed_ms":3277.41,"max_time_ms":5000,"returned":1,"candidate_evidence":10}}
{"type":"result","schema":"triweb.result.v1","rank":1,"title":"SearXNG Documentation (2026.12.20+7338ddb46)","url":"https://docs.searxng.org/","snippet":"SearXNG is a free internet metasearch engine which aggregates results from up to 261 search services. Users are neither tracked nor profiled. Additionally, SearXNG can be used over Tor for online anonymity. Get started with SearXNG by using one of the instances listed at searx.space. If you don't trust anyone, you can set up your own, see Installation. features self hosted no user tracking ...","engine":"duckduckgo","engines":["duckduckgo"],"backends":["searxng"],"source_families":["duckduckgo"],"score":0.8520,"confidence":0.7500,"confidence_label":"high","corroborated":false,"coverage":1.0000,"grounding":1.0000,"missing_terms":[],"published_year":2026,"provenance":{"canonical_url":"https://docs.searxng.org/","host":"docs.searxng.org","publisher":"docs.searxng.org","backend_count":1,"family_count":1,"evidence":[{"backend":"searxng","engine":"duckduckgo","family":"duckduckgo","rank":1}]},"components":{"rank_signal":1.0000,"coverage":1.0000,"title_coverage":1.0000,"corroboration":0.0000,"freshness":1.0000,"freshness_known":true,"source_prior":0.8000,"anchor_missing":false}}
```

See [Benchmarks](#benchmarks) for the 20-query live reliability run and [docs/REPORT.md](docs/REPORT.md) for the full engineering report and Go/No-Go verdict.

---

## Table of contents

- [Name and disambiguation](#name-and-disambiguation)
- [Why triweb](#why-triweb)
- [Features](#features)
- [How it works](#how-it-works)
- [Input and output contract](#input-and-output-contract)
- [Requirements](#requirements)
- [Build from source](#build-from-source)
- [Install](#install)
- [Optional SearXNG companion setup](#optional-searxng-companion-setup)
- [CLI usage](#cli-usage)
- [OpenCode integration](#opencode-integration)
- [Tests](#tests)
- [Benchmarks](#benchmarks)
- [Limitations](#limitations)
- [Prior art and scope](#prior-art-and-scope)
- [Project structure](#project-structure)
- [Uninstall / rollback](#uninstall--rollback)
- [License and third-party notices](#license-and-third-party-notices)

---

## Name and disambiguation

**`triweb` = triangulated web search** (repository **`ItsMebun/goose-triweb`**).

- **`tri`** refers to triangulating evidence across independent search backends and source families: the same canonical URL found by independent families raises corroboration, and each result exposes its evidence trail.
- **`goose-triweb`** identifies the Goose implementation in this repository and distinguishes it from unrelated tools that may use similar names.
- The OpenCode tool is **`triweb_search`** in the `triweb` namespace (OpenCode plugin id `triweb`, tool `search`).

This repository is **not** any of the following, and is not affiliated with them:

| Name / thing | What it is | Relation to this project |
| --- | --- | --- |
| OpenCode built-in `websearch` | Host tool backed by a configured web-search provider (provider catalog includes Exa, Firecrawl, OpenCode Web Search, Parallel, Tavily, TinyFish) | Different tool; `triweb` has its own namespace and never shadows `websearch` |
| [SearXNG](https://github.com/searxng/searxng) | Self-hosted metasearch engine | Optional backend used by `triweb`; not bundled into the binary |
| `mcp-searxng` | MCP wrapper around SearXNG | Different interface (MCP); not used or required |
| `ddgs` / DuckDuckGo scraping libraries | Python libraries for querying search engines | Prior art for keyless backends; not a Goose-native typed OpenCode tool |
| [CloakBrowser](https://github.com/CloakHQ/cloakbrowser) | Stealth browser/automation project | Consulted as anti-bot prior art only; no code or browser runtime used |
| Other packages or services named "triweb" | Unrelated projects, if any exist | This project is specifically `ItsMebun/goose-triweb` |

If you are looking for **keyless, no-API-key public web search with provenance and a typed OpenCode tool**, this is the right repository.

---

## Why triweb

Most keyless search scripts are a pass-through: call one engine (or a SearXNG instance), print the first ten URLs, and hope for the best. They neither show why a result ranked where it did nor distinguish a result confirmed by two independent sources from a single-engine guess.

`triweb` adds a Goose-native **triangulated evidence layer**:

- independent search backends and engine families are treated as separate evidence sources;
- duplicate URLs are clustered after canonicalization (tracking parameters, fragments, redirect wrappers, `www.`, trailing slashes, GitHub branch suffixes);
- each result gets a transparent score, confidence label, query-term coverage, grounding, missing terms, corroboration and provenance evidence;
- backend failures are typed (`RATE_LIMITED`, `BLOCKED`, `CAPTCHA`, `TIMEOUT`, `NO_RESULTS`, `BACKEND_UNAVAILABLE`, plus `USAGE`) and every hop is logged;
- a strict wall-clock budget caps the whole query at 5000 ms by default and hard maximum;
- the binary is exposed to OpenCode as a first-class typed tool (`tools.triweb.search`) with JSON Schema-typed metadata (declared as raw JSON Schema, not Zod), not a shell-wrapper or MCP shell-out.

---

## Features

- **Keyless backends**: optional SearXNG JSON, DuckDuckGo HTML (`vqd` token + HTML POST), DuckDuckGo Lite (GET).
- **Cascade or fan-out**: `auto` cascades `SearXNG -> DDG HTML -> DDG Lite` and stops at the first backend with results; `all` (or an explicit list) merges evidence from multiple backends for cross-family corroboration.
- **Typed errors and hop ledger**: each backend attempt reports stage, HTTP status, transport/error code, outcome, results, elapsed time, URL and message.
- **Smart retries and rotation**: retryable errors (CAPTCHA / blocked / rate-limited / unavailable) get `retries` extra attempts with three browser header profiles; `TIMEOUT` and `NO_RESULTS` return immediately so the cascade can try the next backend.
- **Hard wall budget**: default and hard cap 5000 ms; per-request timeouts are clamped to remaining budget; no hang tests verify the cap.
- **Triangulated ranking**: RRF-style rank signal + query-term grounding + distinct-source corroboration + freshness + source prior, with publisher diversity cap (at most 2 results per host).
- **Explicit output contract**: `triweb.result.v1`, JSON or JSONL, `top` 1..25 (default 8), domain filter, freshness hint (`any|day|week|month|year`), scoring mode (`balanced|primary|recent`).
- **OpenCode typed tool**: plugin id `triweb`, namespace `triweb`, tool `search`, JSON Schema-typed arguments and typed JSON return, distinct from `websearch` (the plugin manually validates non-empty query and output shape; CLI validates the rest).
- **Anti-bot/session hardening (v1.1)**: per-query seeded coherent browser header profiles (Chrome, Firefox, Safari) that rotate on retry, DDG `vqd` `Set-Cookie` capture forwarded to the HTML POST within the query, correct `html.duckduckgo.com` Origin/Referer, HTTP-200 block/challenge page detection (`BLOCKED`), and optional `TRIWEB_PROXY` proxy support in the transport shim.
- **Small and dependency-light**: 1495-line Goose core (limit 1500; 1481 non-comment), 273-line C shim (limit 300), stripped copy 199,088 bytes (~0.19 MiB; installed unstripped build 227,040 bytes), runtime linkage only `libc` + `libm`; libcurl is loaded lazily from `libcurl.so.4` via `dlopen`.
- **No daemon for the tool**: `triweb` is a short-lived CLI/one-shot tool invocation. SearXNG is an optional separately managed companion.

---

## How it works

```
OpenCode typed tool / CLI
          |
          v
+---------------------------------------------------------------+
| Goose core (triweb.goose)                                     |
|  CLI parse + validation -> backend query builders             |
|  SearXNG JSON parse | DDG vqd/HTML parse | DDG Lite parse     |
|  canonicalize + cluster URLs                                  |
|  score / confidence / diversity / evidence + hop ledger       |
|  JSON / JSONL writer + typed error mapping                    |
+---------------------------------------------------------------+
          |
          | extern fn triweb_net_http(...)
          v
+---------------------------------------------------------------+
| net.c transport shim (273 lines, C)                           |
|  dlopen("libcurl.so.4"), one HTTP(S) GET/POST, timeout,       |
|  byte cap, optional TRIWEB_PROXY, returns raw bytes/status    |
+---------------------------------------------------------------+
          |
          v
libcurl -> SearXNG (local optional) / DuckDuckGo HTML / DDG Lite
```

### Scoring

For each clustered result, `triweb` computes:

- **rank signal** (weight `0.48`): `clamp(61 * sum_f 1 / (60 + best_rank_f), 0, 1)` where the sum is over distinct source families that returned the canonical URL;
- **grounding** (weight `0.30`): `0.65 * coverage + 0.35 * title_coverage`, with anchor terms weighted more heavily (`1.6`), title hits `1.0`, snippet-only hits `0.85`, and missing anchor terms penalized;
- **corroboration** (weight `0.14`): `0` when at most one source family is present, otherwise `clamp(1 - 1/(2*(n_fam - 1)), 0, 1)`;
- **freshness** and **host/source prior** (a hostname-pattern heuristic, not engine-family identity): small mode-dependent weights:
  - `balanced`: `fresh = 0.04`, `host/source prior = 0.04`
  - `primary`: `fresh = 0.02`, `host/source prior = 0.10`
  - `recent`: `fresh = 0.14`, `host/source prior = 0.02`
- **anchor penalty**: subtract `0.08` when an anchor term is missing.

`score = clamp(0.48*rank_sig + 0.30*grounding + 0.14*corr + fw*fresh + pw*source_prior - anchor_penalty, 0, 1)`

Confidence separates ranking from evidence quality; it is a deterministic weighted heuristic, not an empirically calibrated probability:

`confidence = clamp(0.40*grounding + 0.25*corr + 0.20*rank_sig + 0.15*anchor_factor, 0, 1)` where `anchor_factor` is `0.25` if a missing anchor term exists, otherwise `1.0`. Labels: `high >= 0.75`, `medium >= 0.50`, otherwise `low`.

Engine names are mapped to independent **source families** (for example DuckDuckGo -> 0, Google/Google CSE/Startpage -> 1, Bing/Yahoo -> 2, Brave -> 3, Mojeek -> 4, Wikipedia/Wikidata -> 5, Qwant -> 6, Marginalia -> 7, unknown engines hash into a stable family). SearXNG result items that list multiple engines contribute evidence per engine family per backend (same-family engines are deduplicated).

### Retries and fallback

- `auto` cascade order: **SearXNG -> DDG HTML -> DDG Lite**.
- `all` or an explicit comma list (for example `searxng,ddg_lite`) queries each selected backend sequentially and merges all evidence before clustering/scoring (no concurrent fan-out).
- Per-backend retryable errors (`CAPTCHA`, `BLOCKED`, `RATE_LIMITED`, `BACKEND_UNAVAILABLE`) retry up to `--retries` extra times if at least 250 ms of budget remains. Retries are immediate (no backoff/`Retry-After`); DDG browser header profiles rotate by attempt, while SearXNG uses a static user agent.
- `TIMEOUT` and `NO_RESULTS` are not retried on the same backend; the cascade moves on.
- On overall failure, the aggregate error uses priority order `CAPTCHA > RATE_LIMITED > BLOCKED > TIMEOUT > BACKEND_UNAVAILABLE > NO_RESULTS`.
- Every hop logs whether a backend was skipped (for example, no SearXNG URL configured).

### Transport hardening (CloakBrowser-informed)

[CloakBrowser](https://github.com/CloakHQ/cloakbrowser) is a source-patched stealth Chromium for anti-bot work. Its design principles were used as a reference for the HTTP transport layer, without embedding or executing a browser (which would violate the ~5 MB binary / no extra runtime constraints):

- **Consistent, realistic browser fingerprint**: DDG HTML selects one coherent header profile from a hash seed (Linux Chrome 159, Windows Firefox 147, macOS Safari 26), kept consistent across the `vqd` GET and HTML POST for an attempt, and rotated on retry. `Sec-CH-UA*` headers only appear for the Chromium profile. DDG Lite selects by attempt only (not query-seeded), and SearXNG uses a static `triweb/1.0` user agent.
- **Cookie/session continuity**: `Set-Cookie` headers from the `vqd` response are captured and sent as `Cookie` on the HTML POST (cleared per retry so stale challenge cookies are not reused). This mirrors a persistent browser profile at per-query scope; no cookie file is written to disk.
- **Consistent request origin**: HTML POST uses `Origin: https://html.duckduckgo.com` and `Referer: https://html.duckduckgo.com/`.
- **Challenge/block detection**: in addition to HTTP 202/403/429 mapping, HTTP-200 pages with Cloudflare-style block markers (`Attention Required`, `you have been blocked`, `cf-error-details`, `request blocked`) map to `BLOCKED` when no results parse.
- **Bring-your-own proxy**: set `TRIWEB_PROXY=http://host:port` (or a SOCKS URL supported by libcurl) and the transport shim sets `CURLOPT_PROXY`. Proxy credentials/rotation and a real residential proxy path were not tested here.

`triweb` does **not** ship CloakBrowser, a Chromium binary, license keys, CAPTCHA solvers, browser fingerprint C++ patches, or behavioral mouse/keyboard humanization. Those are out of scope for a keyless ~0.19 MiB CLI with a 5 s budget.

### Error codes

| Code | Meaning |
| --- | --- |
| `RATE_LIMITED` | HTTP 429 or equivalent rate limit |
| `BLOCKED` | HTTP 403 or blocked response |
| `CAPTCHA` | HTTP 202 human-verification page or CAPTCHA/challenge markers |
| `TIMEOUT` | Transport timeout or wall-clock budget exhausted |
| `NO_RESULTS` | Valid backend response with zero usable results |
| `BACKEND_UNAVAILABLE` | DNS/connect/TLS error, 5xx, malformed body, missing configuration, or other unavailable backend |
| `USAGE` | Invalid CLI/input arguments (exit 2, lean JSON error) |

Exit code is `0` when `ok=true`, `2` on error. Error responses are typed JSON on stdout. Backend errors include `error.retryable` plus the query/hops envelope; `USAGE` errors are leaner (`schema`, `ok`, `error{code,message}`, `results:[]`) and plugin-local errors (`TRIWEB_UNAVAILABLE`, `TRIWEB_OUTPUT_INVALID`) also omit `hops`/`retryable`. `BLOCKED` is retried but reports `retryable:false`; `TIMEOUT` reports `retryable:true` but is not retried. See [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

---

## Input and output contract

### Input options

| CLI option | Plugin field | Values | Default |
| --- | --- | --- | --- |
| query words or `--query TEXT` | `query` | 1..512 **bytes** (not characters), non-ASCII supported | required |
| `--top N` / `-n N` | `top` | integer 1..25 | 8 |
| `--domain D` | `domain` | hostname; matches domain and subdomains only | none |
| `--freshness F` | `freshness` | `any`, `day`, `week`, `month`, `year` | `any` |
| `--mode M` | `mode` | `balanced`, `primary`, `recent` | `balanced` |
| `--backends B` | `backends` | `auto`, `all`, or comma list of `searxng,ddg_html,ddg_lite` | `auto` |
| `--searxng-url URL` | `searxng_url` | base URL; overrides env/url file | discovered |
| `--retries N` | `retries` | integer 0..3 | 1 |
| `--max-time MS` | `max_time_ms` | integer 100..5000 (hard cap 5000; CLI rejects out-of-range, plugin clamps) | 5000 |
| `--format json\|jsonl` / `--jsonl` | n/a (CLI only) | output format | `json` |

SearXNG URL resolution order: `--searxng-url` -> `SEARXNG_URL` -> `TRIWEB_SEARXNG_URL` -> `~/.local/share/triweb/searxng.url` -> absent (skipped hop).

### Output fields

Top-level JSON: `schema: "triweb.result.v1"`, `ok`, `query`, `results`, `triangulation`, `hops`, `stats`; backend errors also include `error: {code, message, retryable}` (`USAGE` and plugin-local errors have the leaner shape noted above).

Each result includes at least:

- `rank`, `title`, `url`, `snippet`
- `engine`, `engines`, `backends`, `source_families`
- `score`, `confidence`, `confidence_label`, `corroborated`
- `coverage`, `grounding`, `missing_terms`, `published_year`
- `provenance`: `canonical_url`, `host`, `publisher`, `backend_count`, `family_count`, `evidence[]` with backend/engine/family/rank
- `components`: rank signal, coverage, title coverage, corroboration, freshness, source prior, anchor missing

`--format jsonl` emits a `{"type":"meta",...}` line followed by zero or more `{"type":"result",...}` lines; there is no final summary line. Error output in JSONL is a single `meta` line.

---

## Requirements

- **Goose v2026.6** compiler/toolchain on `PATH` to build (`goose build`, `goose check`).
- Runtime for the built `triweb` binary: Linux with glibc, `libm.so.6`, and `libcurl.so.4` for network queries. Network queries load libcurl lazily at run time via `dlopen`; no libcurl development headers are needed at build time. `triweb version`/`help` do not touch the network.
- Python 3.8+ for the test suite and benchmark scripts.
- Optional SearXNG companion: `git`, `curl`, Python 3 with pip available to your user; installed only under `~/.local/share/triweb` (no root, Docker or systemd).
- Optional OpenCode plugin: OpenCode v2.6.6 (tested).
- Tested platform: Linux aarch64 in the development sandbox. Other architectures/glibc systems are expected to work with Goose/libcurl but were not tested here.

---

## Build from source

```sh
cd goose-triweb
make check        # goose check triweb.goose
make build        # goose build triweb.goose -> ./triweb
make test         # builds and runs 27 deterministic tests against a local mock
```

Or directly:

```sh
goose build triweb.goose
```

The sidecar `triweb.build` compiles `net.c` with the program and names the output `triweb`.

---

## Install

```sh
make install
```

This touches only user paths:

- installs `triweb` to `~/.local/bin/triweb` (`PREFIX` overridable)
- installs the plugin to `~/.config/opencode/plugins/triweb.ts` (`PLUGIN_DIR` overridable)
- installs `LICENSE`, `THIRD_PARTY_NOTICES.md` and `licenses/` to `~/.local/share/doc/triweb` (`DOC_DIR` overridable) for binary/source redistribution notices
- creates `~/.local/share/triweb` (`DATA_DIR` overridable) for the optional companion
- does not install `scripts/searxng.sh`; run it from the repository checkout

No files under `/usr`, `/bin`, `/etc`, `/usr/local` are modified.

---

## Optional SearXNG companion setup

SearXNG is optional. To use it as the primary backend, run:

```sh
scripts/searxng.sh ensure
```

What it does, all under `${TRIWEB_DATA_DIR:-$HOME/.local/share/triweb}`:

1. Fetches a shallow, pinned SearXNG checkout (`3d7dbb6a3d56a70ee3126750a152168a9baca078`; falls back to shallow default branch if the pinned commit cannot be fetched, so the pin is not a hard guarantee).
2. Installs Python dependencies with `pip --target` into `searxng-deps` (no virtualenv required; no hash lock, so transitive versions can drift).
3. Writes local `settings.yml` with JSON output enabled, limiter off, random secret, bound to `127.0.0.1:8888`.
4. Starts SearXNG with `nohup`, waits for `/healthz`, verifies a JSON search, and writes `searxng.url` for discovery by `triweb`.

Lifecycle commands:

```sh
scripts/searxng.sh setup     # install files/settings only
scripts/searxng.sh start     # setup if needed, start and wait for health
scripts/searxng.sh ensure    # setup + start + verify JSON search
scripts/searxng.sh status    # print status/url/pid; exit 1 if stopped
scripts/searxng.sh url       # print discovery URL
scripts/searxng.sh stop      # stop managed process and remove searxng.url
```

Environment overrides: `TRIWEB_DATA_DIR`, `TRIWEB_SEARXNG_PORT` (default 8888), `TRIWEB_SEARXNG_COMMIT`, `TRIWEB_SEARXNG_REPO`, `PYTHON`.

Notes:

- `settings.yml` is only written if absent, so changing `TRIWEB_SEARXNG_PORT` after setup can leave settings and URL/PID files inconsistent. Health checks probe `/healthz` without verifying the managed PID or JSON search.
- `TRIWEB_DATA_DIR` controls where the script writes files, but the binary only auto-discovers `~/.local/share/triweb/searxng.url`; for a custom data dir pass `SEARXNG_URL`, `TRIWEB_SEARXNG_URL` or `--searxng-url`.
- SearXNG is a companion service, not part of the `triweb` binary. `triweb` itself is not a daemon.
- SearXNG is AGPL-3.0-or-later; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- If the companion is stopped or unavailable, `triweb` automatically falls through to DuckDuckGo HTML then DDG Lite. You can also point `triweb` at a trusted SearXNG instance with JSON enabled via `--searxng-url` or `SEARXNG_URL`; endpoint URLs are not scheme/host-validated and redirects are followed without protocol/host restrictions, so do not pass untrusted URLs.
- Upstream engines inside SearXNG can be slow or rate-limited; `triweb` logs each hop and enforces the overall 5000 ms network deadline (parsing/output work after responses is outside the deadline).

---

## CLI usage

```sh
# default cascade, top 8
triweb query "rust ownership borrow checker"

# options
triweb query "rust release notes" --top 5 --freshness month --mode recent

# domain filter (matches domain and subdomains)
triweb query "errors" --domain docs.python.org

# merge evidence across all backends (triangulation)
triweb query "searxng documentation" --backends all --top 5

# only DuckDuckGo Lite, JSONL output
triweb query "sqlite json1" --backends ddg_lite --format jsonl

# explicit SearXNG URL and tighter budget
triweb query "wikipedia ada lovelace" --searxng-url http://127.0.0.1:8888 --max-time 3500

triweb version
triweb help
```

`--` ends option parsing; remaining arguments are treated as query words. `search` is accepted as an alias for `query`; `-q`, `-n` and `-h` aliases also exist (some are omitted from `triweb help`). Options are space-separated (`--top 5`, not `--top=5`).

Optional transport proxy: `TRIWEB_PROXY=http://host:port triweb query "..."` (passed to libcurl globally, including local SearXNG requests; credentials must be embedded in the URL). When `TRIWEB_PROXY` is unset, libcurl's ambient `http_proxy`/`HTTPS_PROXY`/`ALL_PROXY`/`NO_PROXY` handling still applies, so a proxy may still be used from the environment.

---

## OpenCode integration

The plugin source is [opencode-plugin/index.ts](opencode-plugin/index.ts). `make install` copies it to `~/.config/opencode/plugins/triweb.ts`; OpenCode V2 auto-discovers plugin files in that directory. No configuration entry is required.

What it registers:

- plugin id: **`triweb`**
- namespace: **`triweb`**
- tool: **`tools.triweb.search`** (`triweb_search`)
- typed input schema (raw JSON Schema, not Zod): `query` (required, string 1..512 characters; CLI enforces 512 **bytes**), optional `top` 1..25, `domain`, `freshness`, `mode`, `backends` (unconstrained string), `searxng_url`, `retries` 0..3, `max_time_ms` 100..5000 (plugin clamps out-of-range values)
- typed JSON result with schema `triweb.result.v1`; backend errors are returned intact so the model can inspect `error.code`, `hops`, and `retryable`. Plugin-local errors (`TRIWEB_UNAVAILABLE`, `TRIWEB_OUTPUT_INVALID`) omit `hops`/`retryable`, and a killed/timed-out child with empty stdout reports `TRIWEB_OUTPUT_INVALID` rather than `TIMEOUT`.

The tool description states when to use it (“keyless, no API key, provenance-aware web search for public internet results”) and explicitly says **not** to use it for local repository/file/code search (use native grep/glob/read), and that it is **not** the built-in `websearch` tool and does not replace it.

Binary discovery precedence: `ctx.options.binary`, then `TRIWEB_BIN` environment variable, otherwise `~/.local/bin/triweb`.

Reload after install:

```sh
opencode reload
opencode plugin list   # should list: triweb  local  .../plugins/triweb.ts
```

Rollback / uninstall touches only user/project paths:

```sh
# stop and remove the optional SearXNG companion first, if you installed it
scripts/searxng.sh stop

# remove installed tool + plugin (user paths only)
rm -f ~/.local/bin/triweb ~/.config/opencode/plugins/triweb.ts

# optional: remove companion install/data
rm -rf ~/.local/share/triweb
```

If you copied the plugin into a project's `.opencode/plugins/triweb.ts` instead, delete only that file. `make uninstall` removes the binary and plugin and leaves data in place (printing a note). No system-wide paths are touched.

---

## Tests

The deterministic suite runs the compiled binary against a local mock server (`tests/mock_server.py`) that imitates SearXNG JSON, DuckDuckGo `vqd`/HTML and DDG Lite endpoints, including error statuses and slow responses.

```sh
make test
# 27/27 tests passed (requires the `goose` compiler on PATH)
```

Coverage includes core paths (not every branch; see [docs/LIMITATIONS.md](docs/LIMITATIONS.md) §10 for the explicit gap list):

- 12 known-answer queries with asserted top title/URL, non-ASCII queries (`東京 天気`, `café résumé guide`), default cap
- `NO_RESULTS`, malformed body, HTTP 202 human verification -> `CAPTCHA`, 403 -> `BLOCKED`, 429 -> `RATE_LIMITED`, 500 -> `BACKEND_UNAVAILABLE`, request timeout -> `TIMEOUT`
- hard wall cap <= 5s across a slow backend chain (mock sleep 6s)
- missing SearXNG configuration -> skipped hop + `BACKEND_UNAVAILABLE`
- DDG HTML `vqd` flow, redirect unwrapping, HTML entity cleanup, tracking parameter cleanup
- DDG Lite flow
- DDG HTML 202/CAPTCHA/empty/malformed/vqd failure variants
- cascade paths: no SearXNG -> DDG HTML; SearXNG 429 -> DDG HTML; SearXNG 429 -> DDG HTML 202 -> DDG Lite; exhausted cascade aggregate error priority
- retry with header-profile rotation (DDG HTML 202 then 200), SearXNG 429 retry then success
- vqd `Set-Cookie` capture, cookie forwarding, and `html.duckduckgo.com` Origin/Referer on the HTML POST (mock rejects the POST if missing)
- HTTP-200 Cloudflare-style block page => `BLOCKED` for DDG HTML and DDG Lite
- `TRIWEB_PROXY` transport path (invalid proxy => quick typed `BACKEND_UNAVAILABLE`)
- backend family merge/triangulation for the same canonical URL across all backends
- domain filter subdomain boundary
- publisher diversity cap (max 2 per host)
- JSONL meta + result lines (no summary line) and `--format` alias
- freshness/mode options and score reweighting
- CLI validation leans `USAGE` JSON and exit 2
- version/help without network

The initial `vqd` baseline tests were made to pass before the novelty/fusion layer was added; the current suite exercises both baseline and novelty paths together against a mock whose fixtures mirror parser expectations (not captured live pages). The suite does not cover redirects/TLS/body overflow, many URL/Unicode/scoring edge cases, companion pin fallback, or every CLI/plugin branch; see [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

---

## Benchmarks

Raw captured results are committed in [`bench/results/bench.json`](bench/results/bench.json) and [`bench/results/live_reliability.json`](bench/results/live_reliability.json). Re-run with:

```sh
scripts/searxng.sh ensure
python3 bench/run_bench.py
python3 bench/live_reliability.py
```

### Live 20-query reliability

Run on 2026-12-22 against the local SearXNG companion (`127.0.0.1:8888`); each query alternated execution order between `triweb auto` (top 10, max 5000 ms) and a direct `curl` request to the same SearXNG JSON endpoint (`-m 5`) as the closest trivial keyless path.

| Path | Success | Rate-limit hops | Blocked hops | CAPTCHA hops | Timeout hops | Median wall | p95 wall |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `triweb auto` (v1.1) | 20/20 (100.0%) | 0 | 0 | 0 | 0 | 1068.3 ms | 1619.9 ms |
| SearXNG JSON via `curl` | 19/20 (95.0%) | 0 | 0 | 0 | 0 | 1153.5 ms | 1340.7 ms |

- **Overhead gate:** median wall ratio `0.926` (`-85.2 ms` vs direct `curl`), i.e. median is **7.4% faster** in this run (well under the +10% worse gate).
- **Reliability:** 20/20 vs 19/20 in this snapshot. The one baseline miss was query 15 (`東京 天気`), where direct SearXNG returned empty; `triweb` cascaded to DDG HTML and succeeded at 3221.4 ms. No rate-limit, block, CAPTCHA or timeout hops were recorded in either path in this run.
- The earlier v1.0 run of the same script was 18/20 vs 18/20 (ratio 1.060, +6.0%); its raw snapshot is in git history (commit `ee7ae69`), while the committed `bench/results/live_reliability.json` holds the v1.1 capture. Keyless upstream behavior varies between runs. This is one real 20-query snapshot, not a guarantee. See `docs/REPORT.md` for detail.

### Resource and latency budgets

| Gate | Budget | Measured | Status |
| --- | --- | --- | --- |
| Goose core lines | <= 1500 | 1495 total (1481 non-comment) | pass |
| C shim lines | <= 300 | 273 | pass |
| Stripped binary | <= 5 MB | 199,088 bytes stripped copy (~0.19 MiB); installed unstripped 227,040 bytes | pass |
| Peak RSS (live 10-result query) | <= 20 MB | 18.93 MB in v1.1 run (17.42–18.93 MB across runs, `ru_maxrss`) | pass, close |
| Cold start, no network | <= 15 ms median | 14.27 ms historical best batch (not in current raw JSON); committed latest batch medians 16.59–16.97 ms (CPU median 5.3–5.4 ms; `/bin/true` 11.72 ms) | borderline on noisy shared host |
| Live tool overhead vs `curl` | <= +10% median | -7.4% median (live v1.1, ratio 0.926); +6.0% in v1.0 run; local mock ratio 0.94 (spawn-dominated) | pass either run |
| No API keys / no per-query billing | required | none used | pass |
| Runtime dependencies | libc/libcurl only | `libm.so.6`, `libc.so.6`; libcurl `.so.4` loaded via `dlopen` | pass |

Cold-start measurement uses `posix_spawn` + `wait4`, stdout to `/dev/null`, no network. The shared development sandbox has large process-start noise (`/bin/true` alone varied from ~10 to ~11 ms median, with p95 >20 ms), so the wall-clock cold-start is reported honestly as borderline rather than cherry-picked; CPU time median for `triweb version` is ~5.7 ms.

Direct comparisons against OpenCode's built-in `websearch` and `mcp-searxng` are not included: the OpenCode `opencode` provider returned `ServiceUnavailableError: Web search request failed: opencode` when called through `/api/websearch`, and `mcp-searxng`/`npx` are not installed in this environment.

---

## Limitations

The full audit of known limitations, implementation caveats and test gaps is in **[docs/LIMITATIONS.md](docs/LIMITATIONS.md)**. Highlights:

- **Keyless endpoints are not contractual.** DuckDuckGo HTML can return CAPTCHA/blocked pages or change markup; header rotation/cookies/retries improve odds but cannot guarantee availability, and CAPTCHA/block detection are bounded heuristics (valid HTML with changed markup can yield `NO_RESULTS`; CAPTCHA substring false positives are possible; common "Just a moment..." pages may not be detected). SearXNG upstream engines can time out, causing empty/slow results.
- **Budget and concurrency.** The wall deadline covers network requests and between-backend checks, not post-response parsing/scoring/serialization; `stats.elapsed_ms` is captured before output serialization. Low budgets can be exceeded by fixed overhead. Per-request caps are hardcoded (SearXNG 3400 ms; DDG vqd/HTML 2200 ms; Lite 1800 ms). `--backends all` executes **sequentially**, not concurrently. DNS can outlast nominal timeouts with libcurl's synchronous resolver.
- **Backend parsing and evidence.** SearXNG considers only the first 80 result items; missing-engine/invalid-URL items are silently dropped; numeric `publishedDate` is ignored; same-family engines on one item deduplicate to one evidence record. DDG parsing is marker/attribute-substring-based, entity support is small/case-sensitive, and DDG result parsing has no count cap beyond the 2 MB body limit. Cookies are per-query and DDG HTML-only; DDG Lite is not query-seeded from the profile hash; SearXNG uses a static UA; retries have no backoff/`Retry-After`.
- **Domain filter + publisher diversity cap.** Diversity limits selection to at most 2 results per exact host; subdomains/ports can bypass it, while a single-host `--domain github.com` filter caps output at 2 URLs and skipped candidates count in `triangulation.diversity_skipped`. `--domain` also appends `site:domain` to backend queries and post-filters; trailing-dot/IDN/IPv6 hosts are not handled well.
- **URL, encoding and scoring limitations.** Canonicalization forces `https://` in `provenance.canonical_url`, ignores scheme/merges wrong-scheme ports, strips GitHub `/tree/main` suffix blindly, ignores charset/UTF-8 validation (byte truncation can split code points), and caps URLs at 2048 bytes. Queries are capped at 512 **bytes** and 32 unique terms; tokenization/case folding is ASCII/English-centric; punctuation-only queries can look high-confidence. Source prior is a spoofable hostname heuristic; confidence labels are hand-weighted, not calibrated; freshness is a hint with crude year extraction; no pagination; language/safesearch are hardcoded (`en`/`us-en`, safesearch 0).
- **Security/transport.** SearXNG URLs are not scheme/host-validated and redirects (up to 5) are unrestricted (SSRF risk in untrusted setups); hidden `TRIWEB_DDG_*_URL` env hooks exist; proxy applies globally including local SearXNG and ambient proxy env is inherited when `TRIWEB_PROXY` is unset; TLS verification is fixed with no custom CA; body/header caps abort as generic `BACKEND_UNAVAILABLE`; `canonical_url` is not JSON-escaped; snippets are untrusted text; hop URLs expose query text/endpoint credentials.
- **Cold-start wall clock is borderline** on the noisy shared test host (historical 14.27 ms best; latest raw medians 16.59–16.97 ms vs <=15 ms target); **peak RSS** was 17.4–18.9 MB, close to 20 MB.
- **Output/plugin differences.** JSONL is `meta` + `result` lines with no summary; `USAGE` and plugin-local errors have lean envelopes; error `retryable` flags are inconsistent (`BLOCKED`/`TIMEOUT`); plugin uses raw JSON Schema, validates only non-empty query, clamps `max_time_ms`, can report `TRIWEB_OUTPUT_INVALID` on timeout, and schema character limit can exceed CLI byte limit.
- **No content fetching/crawling.** `triweb` returns search snippets/metadata only and does not summarize pages.
- **SearXNG companion is optional and AGPL.** The pin falls back to the default branch if fetch fails; pip installs without a hash lock; `settings.yml` is only written if absent; health checks only probe `/healthz`; fixed default port/PID/log assumptions; custom `TRIWEB_DATA_DIR` is not auto-discovered by the binary; `make install` does not install the script.
- **Tested on Linux aarch64 only.** Building needs Goose on `PATH`; `make check`/`build`/`test` fail without it (a prebuilt binary can still run). Anti-bot measures are plain HTTP, not a stealth browser; CloakBrowser itself was not executed/benchmarked.
- **OpenCode built-in websearch / `mcp-searxng` comparisons unavailable** in this environment; live `--backends all` multi-success triangulation was not captured; newly created repos may not be indexed upstream (searches report low confidence/`missing_terms` honestly).
- **Versioning/benchmark provenance.** Binary reports `triweb 1.1`; documentation tags `v1.1.1`–`v1.1.3` do not change the compiled version; SearXNG still sends `triweb/1.0` UA; benchmark JSON lacks git/binary hash linkage and historical values come from git history.

---

## Prior art and scope

A full Phase 0 survey is in [docs/REPORT.md](docs/REPORT.md). In short:

- **SearXNG** already aggregates multiple engines and returns a merged result list with engine fields. It does not produce `triweb`'s per-result grounding/confidence/corroboration/missing-terms contract, canonical URL clustering with publisher diversity, explicit hop/error ledger, or typed OpenCode tool.
- **mcp-searxng** wraps SearXNG over MCP; it is a different interface and does not implement this fusion/confidence contract in Goose.
- **OpenCode websearch providers** are cloud/API-key-backed (Exa, Firecrawl, OpenCode Web Search, Parallel, Tavily, TinyFish); `triweb` is keyless and adds independent evidence fusion.
- **`hec-ovi/websearch-skill`** is the closest conceptual fusion prior art found: it performs de-correlated weighted Reciprocal Rank Fusion over `ddgs` + SearXNG results with provenance. `triweb` does not claim to invent RRF, source-family de-correlation or provenance. Its narrower novelty claim is the specific combination of Goose-native implementation, canonical URL clustering + query-term grounding + corroboration-based confidence + missing-term reporting + per-hop typed error ledger + strict wall-budget retry/cascade + first-class typed OpenCode tool with `triweb.result.v1` contract.
- **`ddgs` / DuckDuckGo scraping libraries** cover keyless engine access; **CloakBrowser** (`CloakHQ/cloakbrowser`) was consulted as the anti-bot reference for v1.1. Concepts adapted to plain HTTP: coherent browser fingerprint profiles, session-cookie continuity, consistent Origin/Referer, block-page detection and optional proxy support. CloakBrowser itself (source-patched Chromium, license key, ~200 MB binary, humanization, CAPTCHA avoidance) is **not** embedded or executed; `triweb` remains a ~0.19 MiB keyless binary with typed retries.

No claim is made that the general ideas of RRF, evidence fusion or keyless search are new; the novelty gate is met by the non-pass-through fusion/confidence mechanism, the distinct typed output contract, and the typed OpenCode embedding together.

---

## Project structure

```
.
├── LICENSE
├── licenses/
│   ├── Apache-2.0.txt         # Goose runtime license text
│   ├── curl-LICENSE.txt       # libcurl notice
│   └── README.md
├── Makefile
├── README.md
├── THIRD_PARTY_NOTICES.md
├── net.c                      # 273-line libcurl dlopen transport shim
├── triweb.goose               # Goose core (CLI, parsing, ranking, output)
├── triweb.build               # Goose sidecar: c_sources/net.c, output triweb
├── opencode-plugin/
│   └── index.ts               # OpenCode V2 typed plugin (triweb.search)
├── scripts/
│   └── searxng.sh             # optional user-space SearXNG companion setup
├── tests/
│   ├── mock_server.py         # deterministic SearXNG/DDG mock server
│   └── run_tests.py           # 27-test correctness suite
├── bench/
│   ├── run_bench.py           # cold start, RSS, binary/source sizes
│   ├── live_reliability.py    # 20 live queries vs direct curl SearXNG
│   └── results/
│       ├── bench.json
│       └── live_reliability.json
└── docs/
    ├── LICENSE_REVIEW.md      # license review and redistribution checklist
    ├── LIMITATIONS.md         # full limitations, caveats and test-gap audit
    └── REPORT.md              # full phase report, measurements, verdict
```

Build artifact `triweb` and Python caches are ignored; build with `make build`.

---

## Uninstall / rollback

```sh
scripts/searxng.sh stop
make uninstall              # removes binary, plugin and ~/.local/share/doc/triweb notices
rm -rf ~/.local/share/triweb   # optional: remove companion checkout/deps/settings/logs
```

If you installed the plugin into a project `.opencode/plugins/triweb.ts`, remove that file only. Also remove `~/.local/share/doc/triweb` if installed outside `make uninstall`. No system-wide paths are modified by build, install, tests, or uninstall.

---

## License and third-party notices

- Project code: **MIT** — see [LICENSE](LICENSE). Copyright (c) 2026 ItsMebun.
- Third-party components and services (Goose, libcurl, SearXNG, DuckDuckGo endpoints, OpenCode, CloakBrowser reference): see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- **Full license review:** [docs/LICENSE_REVIEW.md](docs/LICENSE_REVIEW.md) — component-by-component audit, obligations, redistribution checklist and scope limitations (not legal advice).
- Attribution texts: [`licenses/Apache-2.0.txt`](licenses/Apache-2.0.txt) (Goose runtime), [`licenses/curl-LICENSE.txt`](licenses/curl-LICENSE.txt) (libcurl notice); `make install` copies `LICENSE`, `THIRD_PARTY_NOTICES.md` and `licenses/` to `~/.local/share/doc/triweb`.
- SearXNG is AGPL-3.0-or-later and is not bundled into the `triweb` binary; the optional companion script installs it under your home directory. If you redistribute a SearXNG checkout or expose a modified version over a network, comply with AGPL-3.0-or-later.
- Captured third-party search snippets in docs remain the property of their sources and are not relicensed under MIT.
