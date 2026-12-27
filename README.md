# triweb — goose-triweb

**Keyless, no-API-key, provenance-aware web search with triangulated evidence, written in Goose and embedded as a typed OpenCode tool.**

**Current release: `v1.6`** — compiled binary reports `triweb 1.6`. v1.6 adds **headless graph connections (HGC)**: browserless, daemonless, proof-carrying evidence-graph memory (schema `triweb.graph.v1`) stored as locked append-only JSONL under `<cache-dir>/graph/<space>/events.jsonl`. Opt in per workspace/query with `--graph on --graph-space NAME` (env `TRIWEB_GRAPH` / `TRIWEB_GRAPH_SPACE`); deterministic relation extraction mines exact-quote edges from titles/snippets and optionally extracted pages (`--extract`), deduplicating observations and never generating edges with an LLM. Graph commands cover `stats`, `entities`, `expand`, `path`, `explain`, `contradictions`, `diff`, `connect` (local-first proof-carrying path search with web fallback and TTL negative evidence), `export` (`jsonl`/`json`/`mermaid`) and `forget`; the OpenCode plugin adds `graph`/`graph_space` to `triweb_search` and a `triweb_graph` tool (capped to 25 nodes / 50 edges / 16 KiB). The v1.5 optional TLS/HTTP2 fingerprint impersonation (`libcurl-impersonate` with stock-libcurl fallback, `--tls-profile`, `stats.transport`) and optional local CAPTCHA/challenge companion (`triweb_captcha.py` with a dependency-free ArvanCloud decoder plus optional PyPasser/Patchright/Playwright solvers, cookie/UA/token replay and bounded timeouts) remain, as do the v1.4 DDG Lite warmup+POST flow, Mwmbl/Wikipedia fallbacks, split challenge/block classification, persistent health cooldown, bounded retry backoff and browser-like extraction; the v1.3 persistent per-profile DuckDuckGo cookie jars, direct YouTube backend and diversity-cap exemption; the v1.2 full-page extraction, persistent search cache, expanded source-family aliases and synthetic-dataset confidence calibration; and the v1.1 anti-bot/session hardening informed by [CloakBrowser](https://github.com/CloakHQ/cloakbrowser), [CamoFox](https://github.com/redf0x1/camofox-browser) and [Wigolo](https://github.com/KnockOutEZ/wigolo). See [docs/LIMITATIONS.md](docs/LIMITATIONS.md) for the full audit of known limitations and [bench/CALIBRATION.md](bench/CALIBRATION.md) for what the calibration does and does not claim.

`triweb` fuses independent search backends (optional self-hosted SearXNG, DuckDuckGo HTML with `vqd`, DuckDuckGo Lite warmup+POST, direct YouTube search, Mwmbl JSON and Wikipedia MediaWiki API), clusters duplicate URLs, grounds results against query terms, and attaches explicit confidence (raw + calibrated), missing terms, per-source evidence and a hop/error ledger. It can optionally extract readable text from the top result pages, cache successful JSON searches locally, and (v1.6, opt-in) ingest exact-quote relation evidence into a local headless graph for cross-query paths, contradiction/freshness ledgers, negative evidence and graph-planned retrieval. It is a single native binary compiled with `goose build` from `triweb.goose` (1,024 lines) plus an 801-line C transport/helper shim (`net.c`). All parsing, normalization, URL canonicalization, clustering, scoring, fusion, extraction, caching, calibration, graph extraction/query/storage orchestration, retry/fallback policy, health/cooldown state, CAPTCHA helper orchestration/replay and semantic typed error mapping are in Goose; `net.c` only dynamically loads libcurl/libcurl-impersonate, maps transport failures to numeric transport codes, enforces URL/byte/timeout limits, appends graph JSONL under an exclusive `flock` with a size cap, and runs the optional local CAPTCHA helper process with a hard timeout.

No API key, account, billing, Docker, root access, or background service is required for `triweb` itself. An optional user-space SearXNG companion can be installed under your home directory; without it, `triweb` falls back to DuckDuckGo HTML, DDG Lite, Mwmbl and Wikipedia (and direct YouTube search for youtube.com queries). TLS/HTTP2 impersonation (optional `libcurl-impersonate`) and automatic CAPTCHA/challenge solving (optional local `triweb_captcha.py` helper, with further optional PyPasser/Patchright/Playwright packages) are opt-in enhancements on top of the stock-libcurl/keyless baseline.

Historical v1.1 live CLI capture from the 2026-12-22 verification run (`--format jsonl`, one result requested; abbreviated only where marked). This predates v1.2: current output adds `confidence_raw`, reports calibrated `confidence`/labels, and includes `stats.cached`, `cache_ttl`, `extract_requested`, `pages_ok`, `pages_failed`, plus an optional `page` object when `--extract` is used. The `confidence: 0.7500 high` shown here was the pre-calibration v1.1 heuristic value, not the v1.2 calibrated value:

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
| [CamoFox](https://github.com/redf0x1/camofox-browser) | Browser-automation project with persistent profiles and site-search macros | Consulted as v1.3 design reference for per-profile cookie persistence and direct YouTube search; no code or browser runtime used |
| [Wigolo](https://github.com/KnockOutEZ/wigolo) | Keyless multi-engine search/retrieval reference implementation | Consulted as v1.4 design reference for DDG Lite warmup+POST sessions, Mwmbl/Wikipedia fallback parsing, challenge classification with content-wins precedence and browser-like extraction; no code or runtime embedded |
| [PyPasser](https://github.com/xHossein/PyPasser) | Python CAPTCHA/anti-bot solving library (MIT) | Main v1.5 reference for automatic CAPTCHA solving; its ArvanCloud JSFuck decoder is adapted into the optional `triweb_captcha.py` helper, and optional PyPasser HTTP/browser solvers can be dispatched if the user installs the package; not required by default tests or bundled |
| [libcurl-impersonate](https://github.com/lwthiker/curl-impersonate) | Patched libcurl builds matching browser TLS/HTTP2 fingerprints (MIT repo; shared libs bundle other components) | Optional dynamically loaded transport for v1.5 `--tls-profile`; downloaded on demand by `scripts/install-curl-impersonate.sh` or supplied via env/system path; stock libcurl remains the fallback |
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

- **Keyless backends**: optional SearXNG JSON, DuckDuckGo HTML (`vqd` token + HTML POST), DuckDuckGo Lite (warmup GET + form POST), direct YouTube search (v1.3), Mwmbl JSON and Wikipedia MediaWiki API (v1.4).
- **Headless graph connections (HGC, v1.6, opt-in)**: `query --graph on --graph-space NAME` bypasses the response cache and deterministically extracts supported relations (`acquired`, `founded`, `works_at`, `ceo_of`, `partnered_with`, `invested_in`, `released`, `located_in`, `born_in`, `published`, `cites`, `developed`, `owns`, `operates`, `member_of`, `same_as` aliases) from titles, snippets and optionally extracted pages. Every graph edge is proof-carrying: exact quote, source URL/host/family, backend, origin (`snippet`/`page`), query, observed-at time, publication year, confidence (`single_source`/`corroborated`/`contested`) and status (`supported`/`contradicted`); there are no LLM-generated edges. State is compact JSONL under `<cache-dir>/graph/<space>/events.jsonl` (mode 0600, locked appends, dedup by edge+observation, compaction cap), with no daemon, browser, SQLite, Python or server. Commands: `graph stats|entities|expand|path|explain|contradictions|diff|connect|export|forget`; `graph connect FROM TO` is local-first, falls back to one web search (optionally `--extract`) when disconnected, and records TTL-bound `no_evidence` receipts (default 24 h, `TRIWEB_GRAPH_NEGATIVE_TTL`) so repeated dead-end lookups avoid the network. Cross-query paths can traverse `same_as` aliases and return full receipts with `--evidence`.
- **TLS/HTTP2 fingerprint impersonation (v1.5)**: `--tls-profile auto|off|chrome|safari|firefox|<target>` (env `TRIWEB_TLS_PROFILE`) selects a browser-aligned TLS/HTTP2 fingerprint when the optional `libcurl-impersonate` shared library is available (`chrome` -> `chrome116`, `safari` -> `safari15_5`, `firefox`/`ff` -> `ff117`; `auto` follows the selected browser header profile). The library is loaded at runtime from `TRIWEB_IMPERSONATE_LIB`/`TRIWEB_IMPERSONATE_DIR`, `TRIWEB_DATA_DIR/tls`, `~/.local/share/triweb/tls`, binary-relative dirs or system paths; `TRIWEB_IMPERSONATE=0/off/none/system/false` disables it. Unsupported targets fall back to a supported target and stock-libcurl fallback records the reason in `stats.transport`, so behavior is transparent.
- **Automatic CAPTCHA/challenge solving (v1.5, optional helper)**: `--captcha off|auto|http` (env `TRIWEB_CAPTCHA`) and `--captcha-timeout MS` (100..60000, default 12000, env `TRIWEB_CAPTCHA_TIMEOUT`) invoke a local `triweb_captcha.py` helper when a backend returns a CAPTCHA/challenge. Modes: `off` disables; `auto` allows pure-HTTP and optional browser solvers; `http` restricts to pure-HTTP. The helper has a dependency-free built-in ArvanCloud JSFuck `values()` decoder (adapted from PyPasser) returning `__arcsjs`/`__arcsjsc` cookies, and, when the optional `pypasser` package is installed, dispatches reCAPTCHA V3/GeeTest V4/Lemin/ARCaptcha HTTP solvers plus optional Patchright/Playwright browser solvers for Turnstile/Cloudflare/reCAPTCHA V2/V3. Returned cookies, user-agent and DDG form `g-recaptcha-response` tokens are replayed on an immediate same-attempt retry (up to 2 solves per invocation, within the wall budget); helper failures/timeouts log a stage-`captcha` error hop and solving is never guaranteed.
- **Cascade or fan-out**: `auto` cascades `SearXNG -> [YouTube when --domain is youtube.com/www.youtube.com/m.youtube.com] -> DDG HTML -> DDG Lite -> Mwmbl -> Wikipedia` and stops at the first backend with results; `all` (or an explicit list, which accepts `youtube`, `mwmbl` and `wikipedia`) merges evidence from multiple backends for cross-family corroboration.
- **Typed errors and hop ledger**: each backend attempt reports stage, HTTP status, transport/error code, outcome, results, elapsed time, URL and message. v1.4 adds stages `warmup`, `mwmbl`, `wikipedia` and `health`; a backend skipped by cooldown logs a `health` hop with `outcome:"skipped"` and `error:"RATE_LIMITED"`. v1.5 adds stage `captcha` hops for helper solve attempts (`outcome:"ok"` with solver name, or `outcome:"error"` with the helper/transport error).
- **Smart retries, rotation and backoff**: retryable errors (CAPTCHA / blocked / rate-limited / unavailable) get `retries` extra attempts with three browser header profiles and bounded backoff (80–250 ms base by error, × failed attempt, capped at 600 ms, only slept if the remaining budget exceeds delay + 130 ms); `TIMEOUT` and `NO_RESULTS` return immediately so the cascade can try the next backend.
- **Persistent backend health (v1.4)**: in the `auto` cascade, backend failures record a cooldown file `health_<backend>.txt` in the cache directory (default 8 s; `RATE_LIMITED` 25 s, `CAPTCHA` 45 s, `BLOCKED` 90 s, `TIMEOUT` 15 s) and later invocations skip that backend until expiry, logging a `health` hop; a successful backend deletes its stale health file. Disable with `TRIWEB_HEALTH=0`. Health state is not used by `all`/explicit backend lists.
- **Mwmbl and Wikipedia fallback backends (v1.4)**: `--backends mwmbl` queries `https://api.mwmbl.org/api/v1/search/?s=...` (3200 ms cap, JSON array of items with `title`/`extract` segment arrays, family `smallweb`); `--backends wikipedia` queries the English Wikipedia MediaWiki search API (2800 ms cap, `query.search[]`, family `wikimedia`). Both parse up to 80 items, use rotating browser profiles with `Accept: application/json`, map HTTP/challenge/block/malformed/empty errors through the shared error contract, and support endpoint overrides `TRIWEB_MWMBL_URL` / `TRIWEB_WIKIPEDIA_URL`.
- **Hard wall budget**: default and hard cap 5000 ms; per-request timeouts are clamped to remaining budget; no hang tests verify the cap.
- **Triangulated ranking**: RRF-style rank signal + query-term grounding + distinct-source corroboration + freshness + source prior, with a publisher diversity cap (at most 2 results per host). Since v1.3 the cap is bypassed when `--domain` is set or when `--backends youtube` is the only selected backend, so single-site queries can return more than 2 results and `triangulation.diversity_skipped` is 0.
- **Explicit output contract**: `triweb.result.v1`, JSON or JSONL, `top` 1..25 (default 8), domain filter, freshness hint (`any|day|week|month|year`), scoring mode (`balanced|primary|recent`).
- **Full-page extraction (v1.2, hardened v1.4)**: `--extract N` (0..25, env `TRIWEB_EXTRACT`) fetches the top N selected result URLs within the wall budget and extracts basic readable HTML text into an optional `result.page` object (`ok`, `status`, `url`, `text`, `truncated`, `words`, `content_type`, `cached`, `elapsed_ms`, `error`). Successful/failed pages are counted in `stats.pages_ok` / `stats.pages_failed` and logged as hops with backend `page`, stage `extract`. v1.4 sends browser-like headers, strips `nav`/`footer`/`aside`/`form`/`svg` as well as `script`/`style`/`noscript`/`template`, prefers an `<article>` (then `<main>`) region of at least 200 bytes, and rejects challenge/block interstitials (headers or body markers) as `CAPTCHA`/`BLOCKED` instead of returning challenge text. It is still a simple HTML text stripper, not a JavaScript renderer or PDF extractor.
- **Persistent search cache (v1.2)**: successful JSON responses are cached by default for 300 seconds under `TRIWEB_CACHE_DIR` or `~/.cache/triweb`; control with `--cache-ttl` (0..86400), `--no-cache`, `--refresh-cache`, `--cache-dir` and env `TRIWEB_CACHE_TTL` / `TRIWEB_CACHE_DIR`. Cache hits replay the prior response without backend requests, setting only `stats.cached` to `true` (including with `--extract`); JSONL bypasses the cache.
- **Source-family independence mapping (v1.2)**: expanded engine-family aliases (`duckduckgo`/`ddg`, Google/Startpage, Bing/Yahoo/Ecosia/Qwant, Brave, Mojeek, Wikimedia/Wikipedia/Wikidata, Marginalia, Yandex, Baidu, Seznam, Naver, Presearch, Kagi, Stract, smallweb Wiby/Mwmbl, unknown hash) with deduplication per backend+family so syndicated engines do not fake independent corroboration.
- **Calibrated confidence (v1.2)**: heuristic confidence retained as `confidence_raw` (and `components.confidence_raw`); calibrated `confidence` is a piecewise-linear isotonic lookup fit on a synthetic deterministic local dataset, with labels high ≥0.75 / medium ≥0.50 / low on the calibrated value. This is dataset calibration, not broad live-web validation — see [bench/CALIBRATION.md](bench/CALIBRATION.md).
- **Persistent DDG cookie jars (v1.3, extended v1.4)**: three profile cookie jars per DuckDuckGo backend (`ddg_html_cookie_0..2.txt`, `ddg_lite_cookie_0..2.txt`) are stored as plain local files in the cache directory (`--cache-dir` > `TRIWEB_CACHE_DIR` > `$HOME/.cache/triweb`). Each attempt selects profile `(attempt - 1 + qhash % 3) % 3`, loads that jar before its request, merges `Set-Cookie` pairs and saves on success, and deletes the jar on HTTP 202/403 `CAPTCHA`/`BLOCKED` status or challenge/block page markers. Since v1.4 DDG Lite first GETs the Lite form page (stage `warmup`, 1500 ms cap), persists its `Set-Cookie` values, then POSTs `q`/`kl`/`df` (stage `lite`, 2000 ms cap) with `Origin: https://lite.duckduckgo.com` and `Referer: https://lite.duckduckgo.com/lite/`, forwarding the cookie jar to both requests. Cookie jars are not governed by the response-cache TTL or `--no-cache`; remove them manually to reset sessions.
- **Direct YouTube backend (v1.3)**: `--backends youtube` (or automatic inclusion for `--domain youtube.com`/`www.youtube.com`/`m.youtube.com` in `auto`/`all`) fetches the YouTube results HTML, parses the embedded `ytInitialData` JSON and returns `videoRenderer` entries as title plus `channel | length | views | age` snippet, engine `youtube`, source family `google`. It ignores `--freshness`, uses a 3000 ms request timeout and no cookie jar. Query override: `TRIWEB_YOUTUBE_URL`.
- **OpenCode typed tools**: plugin id `triweb`, namespace `triweb`, tools `search` (`triweb_search`) and `graph` (`triweb_graph`), JSON Schema-typed arguments and typed JSON return, distinct from `websearch` (the plugin manually validates non-empty query/output shape; CLI validates the rest). `triweb_search` fields include `extract`, `cache_ttl`, `no_cache`, `refresh_cache`, `tls_profile`, `captcha`, `captcha_timeout_ms`, and v1.6 `graph` (`on|off`) and `graph_space`; `backends` accepts `youtube`, `mwmbl` and `wikipedia`. `triweb_graph` exposes actions `path|expand|connect|diff|contradictions|explain` with graph-space/evidence/relations/depth/max-hops/since/limit/connect options, returns `triweb.graph.v1` JSON, and enforces a 25-node / 50-edge / 16 KiB output cap with `output_truncated` metadata when it trims.
- **Anti-bot/session hardening (v1.1, extended v1.3/v1.4/v1.5)**: seeded coherent browser header profiles aligned to impersonation targets (Chrome/116 Windows, Safari/15.5 macOS, Firefox/117 Windows) that rotate on retry, `vqd` and Lite warmup `Set-Cookie` capture merged into persistent per-profile DDG cookie jars, consistent `Origin`/`Referer`, challenge-aware block detection with content-wins precedence (`CAPTCHA` for challenge interstitials, `BLOCKED` for access-denied interstitials; parsed results win over block markers), bounded retry backoff, persistent per-backend health cooldown, optional `TRIWEB_PROXY` proxy support in the transport shim, and v1.5 optional TLS/HTTP2 impersonation and local CAPTCHA helper with cookie/UA/token replay.
- **Small and dependency-light**: 1,024-line Goose core (23 full-line `//` comments), 801-line C transport/process/graph-append shim, stripped copy ~0.44 MiB (461,336 bytes; unstripped build ~0.49 MiB, 511,920 bytes on the v1.6 test host), runtime linkage only `libc` + `libm`; stock `libcurl` is loaded lazily via `dlopen`, with optional `libcurl-impersonate` loaded the same way.
- **No daemon for the tool**: `triweb` is a short-lived CLI/one-shot tool invocation. The optional search cache is plain local files; SearXNG is an optional separately managed companion.

---

## How it works

```
OpenCode typed tool / CLI
          |
          v
+---------------------------------------------------------------+
| Goose core (triweb.goose)                                     |
|  CLI parse + validation -> backend query builders             |
|  SearXNG JSON parse | DDG vqd/HTML parse | DDG Lite warmup+POST parse |
|  YouTube parse      | Mwmbl JSON parse   | Wikipedia API parse        |
|  YouTube ytInitialData parse + DDG cookie-jar profiles        |
|  canonicalize + cluster URLs                                  |
|  score / confidence / diversity / evidence + hop ledger       |
|  JSON / JSONL writer + typed error mapping                    |
|  v1.6 HGC: exact-quote extraction -> JSONL event log ->       |
|  proof paths/expand/contradictions/diff/connect/export        |
+---------------------------------------------------------------+
          |
          | extern fn triweb_net_http(...) / triweb_proc_run(...) / triweb_graph_append(...)
          v
+---------------------------------------------------------------+
| net.c transport/process/storage shim (801 lines, C)           |
|  dlopen libcurl (+ optional libcurl-impersonate profile),     |
|  one HTTP(S) GET/POST, timeout, byte cap, optional proxy,     |
|  bounded stdin/stdout local CAPTCHA helper process,           |
|  flock + O_APPEND graph JSONL append under a byte cap         |
+---------------------------------------------------------------+
          |
          v
libcurl/libcurl-impersonate -> SearXNG (local optional) / DDG HTML / DDG Lite / YouTube / Mwmbl / Wikipedia
optional triweb_captcha.py helper (ArvanCloud built-in; optional PyPasser/browser solvers)
```

### Headless graph connections (HGC, v1.6)

HGC is an in-binary evidence graph for agent searches, deliberately **not** a graph database, headless browser or static-crawl graph: there is no daemon, server, SQLite, Python or browser, and persistence is off unless `--graph on` (or `TRIWEB_GRAPH=on`) is passed for a workspace/space.

- **Model**: nodes are entities, sources, queries and spaces inferred from events; edges are `claimed_relation` observations plus `mentions`/`supports`/`contradicts`/`same_as` semantics and TTL-bound `no_evidence` receipts. Relations are extracted only by deterministic high-precision cue matching over retrieved text (abbreviation/decimal-aware sentence splitting, passive-voice handling for `acquired`/`founded`, entity trimming and key normalization, title/snippet/page separated) — never by an LLM.
- **Receipt rule**: no edge exists without a receipt. Each JSONL event stores `id`, `obs`, `kind`, `subject`/`object` (+ lowercase keys), `predicate`, exact `quote`, `source_url`, `host`, `backend`, `family`, `query`, `origin` (`snippet`/`page`/`negative`), `observed_at`, `expires_at` and `pub_year`. `graph explain EDGE_ID --evidence` and `--evidence` on path/expand/contradictions return the receipts.
- **Storage and locking**: `<cache-dir>/graph/<space>/events.jsonl` (space 1..32 `[A-Za-z0-9._-]`, default `default`; 0600 file). Appends go through `triweb_graph_append` in `net.c` using `flock(LOCK_EX)` + `O_APPEND` with a 512 KiB default cap; when full, Goose compacts/rewrites the log atomically and retries. Malformed lines are counted (`corrupt_lines`) and skipped. `graph forget` deletes only that space's log.
- **Confidence/contradictions/freshness**: an edge with >=2 distinct source hosts is `corroborated`; otherwise `single_source`. Reverse acquisitions and functional/inverse-functional conflicts (`ceo_of`, `born_in`, `located_in`) mark competing edges `contested`/`contradicted` in the ledger (`graph contradictions`). Freshness/age and publication year are computed from `observed_at`/`pub_year`; `graph diff --since` reports changed observations (deduped per edge within the window).
- **Graph-planned retrieval and negative memory**: `graph connect FROM TO` first searches the local graph (including alias edges). If no path exists and no unexpired `no_evidence` receipt matches the pair, it runs one regular search for `FROM TO`, extracts receipts (with optional `--extract N`) and re-plans; a still-disconnected pair writes a `no_evidence` event with TTL (default 86400 s, env `TRIWEB_GRAPH_NEGATIVE_TTL` 60..2592000) and the next call replays `source:"negative_cache"` without network requests. Expired receipts are excluded from stats/export and trigger a fresh web attempt.
- **Query integration**: with `--graph on`, response-cache reads/writes are bypassed so fresh evidence is mined on every call; JSON/JSONL meta gains a compact `graph` summary (`enabled`, `space`, `events_added`, `nodes`, `edges`, `new_edges` up to 8 with id/subject/predicate/object/source_url/source_family/backend/confidence) while `triweb.result.v1` remains compatible. With graph off (default), no `graph` field is added and no graph directory is created.
- **CLI/plugin**: `triweb graph stats|entities|expand|path|explain|contradictions|diff|connect|export|forget` returns `triweb.graph.v1` (`ok`, action-specific fields, typed USAGE/NOT_FOUND errors as JSON with exit 2). The OpenCode `triweb_search` tool passes `graph`/`graph_space`; `triweb_graph` wraps the read/plan actions with a 25-node/50-edge/16 KiB cap.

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

Confidence separates ranking from evidence quality. The raw heuristic is:

`confidence_raw = clamp(0.40*grounding + 0.25*corr + 0.20*rank_sig + 0.15*anchor_factor, 0, 1)` where `anchor_factor` is `0.25` if a missing anchor term exists, otherwise `1.0`.

v1.2 retains this as `confidence_raw` and `components.confidence_raw`, then maps it through an embedded 9-knot monotonic piecewise-linear isotonic lookup table (fit from `bench/calibration.json`) to produce `confidence`. Labels use calibrated thresholds: `high >= 0.75`, `medium >= 0.50`, otherwise `low`. The table was fit on a synthetic deterministic local known-answer dataset (59 queries, 633 labeled returned rows), top confidence is plateaued at 0.754, and it is **not** a claim of broad live-web calibration; recalibrate on live labeled data before relying on probabilities. See [bench/CALIBRATION.md](bench/CALIBRATION.md).

Engine names are mapped to independent **source families** (v1.2 expanded; v1.3 adds exact `youtube` to the Google family): DuckDuckGo/`ddg` = 0; Google/Google CSE/Startpage/YouTube = 1; Bing/Yahoo/Ecosia/Qwant = 2; Brave = 3; Mojeek = 4; Wikimedia/Wikipedia/Wikidata = 5; Marginalia = 7; Yandex = 8; Baidu = 9; Seznam = 10; Naver = 11; Presearch = 12; Kagi = 13; Stract = 14; smallweb (Wiby/Mwmbl) = 15; unknown engines hash into 100..799 with a fallback label. SearXNG result items that list multiple engines contribute evidence per engine family per backend; evidence is deduplicated per `(cluster, backend, family)`, so same-family engines do not count as independent corroboration.

### Page extraction and cache

- **Extraction**: `--extract N` fetches up to N selected results sequentially (same transport, 1800 ms per-page timeout clamped to the remaining wall budget, 512 KiB page-body cap that truncates larger bodies to the capped prefix, 2000-byte extracted-text cap). Basic HTML stripping removes comments, `script`/`style`/`noscript`/`template`/`nav`/`footer`/`aside`/`form`/`svg` blocks and tags, decodes a small named/numeric entity set, collapses whitespace, rejects bodies containing NUL bytes as binary, and reports `truncated`/`words`. Since v1.4 it prefers an `<article>` region (then `<main>`) of at least 200 normalized bytes before falling back to the full cleaned page; it sends browser profile 0 headers, and rejects challenge/block interstitials (`cf-mitigated`/`x-ddg-captcha`/`x-captcha` headers or body challenge/access-denied markers) as page failures with `CAPTCHA`/`BLOCKED`; generic marker checks apply only when cleaned text is under 600 bytes, so ordinary articles mentioning “captcha” are not rejected. Page failures do not fail the search; they set `page.ok=false` with an error and increment `stats.pages_failed`. No JavaScript execution, PDF parsing or content summarization is performed.
- **Cache**: successful JSON response bodies are stored as `TRIWEB_CACHE_V1 <expiry_epoch>\n<body>` in `<cache-dir>/<fnv1a64-hex>.json`, where the key covers version, lowercased query text, domain, selected backends, SearXNG URL, top, retries, extract count, freshness, mode, `TRIWEB_DDG_*_URL`, `TRIWEB_YOUTUBE_URL`, `TRIWEB_MWMBL_URL` and `TRIWEB_WIKIPEDIA_URL` endpoint overrides, `TRIWEB_PROXY` when set, the selected TLS profile, CAPTCHA mode, and `TRIWEB_IMPERSONATE`/`TRIWEB_IMPERSONATE_PROFILE` when set. Cache directory precedence is `--cache-dir`, `TRIWEB_CACHE_DIR`, then `$HOME/.cache/triweb`; files are written via an atomic-write helper without cross-process locking. A valid unexpired entry is replayed with its prior `stats.elapsed_ms` and hops, without contacting backends, and the unique stats fragment `"cached":false,"cache_ttl"` is replaced by `"cached":true ,"cache_ttl"` (same byte length), so `stats.cached` becomes `true` while any `page.cached` fields remain unchanged, including with `--extract`. TTL is wall-clock since write; `--refresh-cache` bypasses reads and stores fresh results when TTL > 0, `--no-cache`/`--cache-ttl 0` disables reads and writes, JSONL output bypasses the cache, and `max_time_ms` is not part of the key. Query `--graph on` also bypasses the response cache (no reads or writes) so fresh evidence can be ingested.
- **DDG cookie jars (v1.3/v1.4)**: DDG HTML and DDG Lite use six separate plaintext cookie files (`ddg_html_cookie_0..2.txt`, `ddg_lite_cookie_0..2.txt`) in the same cache directory. Each file is loaded before the request for the selected profile, `Set-Cookie` name=value pairs from successful responses are merged by name (first `name=value` segment before `;`; attributes ignored; a later value replaces the earlier one for the same name; 4096-byte cap) and atomically saved, and CAPTCHA/BLOCKED responses delete that profile's jar. DDG Lite saves warmup cookies after the GET and response cookies after a successful POST; HTML saves `vqd` cookies after token extraction and merges POST cookies on success. The files are independent of the response cache: `--cache-ttl 0`, `--no-cache`, `--refresh-cache` and JSONL do not stop cookie loading/saving. They are local plaintext session data; delete them (or the cache directory) to clear sessions.
- **Health/cooldown files (v1.4)**: the cache directory also holds `health_<backend>.txt` files (plain integer epoch expiry) written by the `auto` cascade on failure and deleted by a successful backend (including explicit/`all` runs) or manually; expired files are ignored and left until overwritten/deleted. See [Retries and fallback](#retries-and-fallback). They are independent of the response cache and `--no-cache`; disable them with `TRIWEB_HEALTH=0` or remove the files to reset.

### Retries and fallback

- `auto` cascade order: **SearXNG -> YouTube (only when `--domain` is `youtube.com`, `www.youtube.com` or `m.youtube.com`) -> DDG HTML -> DDG Lite -> Mwmbl -> Wikipedia**. In `auto`, a backend with an active `health_<backend>.txt` cooldown is skipped before any request and logs a `health` hop (`outcome:"skipped"`, `error:"RATE_LIMITED"`, message with remaining seconds).
- `all` or an explicit comma list (for example `searxng,ddg_lite,youtube,mwmbl,wikipedia`) queries each selected backend sequentially and merges all evidence before clustering/scoring (no concurrent fan-out). `all` includes YouTube only for the youtube.com domains above; explicit `--backends youtube` always selects it. Health cooldown state is not consulted or recorded for `all`/explicit lists, though a successful backend still deletes a stale `health_<backend>.txt`.
- When a CAPTCHA/challenge is recorded and the local helper succeeds (mode != `off`, helper exists, budget > 250 ms, fewer than 2 solves so far in the invocation), `run_with_retries` immediately retries the same attempt up to 2 times without consuming `--retries` or sleeping; the returned cookies/user-agent are merged into the next request and any token is injected into DDG HTML/Lite `g-recaptcha-response` form fields. Retry is still capped by the wall budget; failed/timed-out helper calls log a stage-`captcha` error hop and fall through to normal typed retries/fallback.
- Per-backend retryable errors (`CAPTCHA`, `BLOCKED`, `RATE_LIMITED`, `BACKEND_UNAVAILABLE`) retry up to `--retries` extra times if at least 250 ms of budget remains. Retries use bounded backoff (100 ms default, 250 ms `RATE_LIMITED`, 150 ms `CAPTCHA`/`BLOCKED`; multiplied by the failed attempt number and capped at 600 ms; slept only when remaining budget > delay + 130 ms) and rotate browser header profiles (`(attempt - 1 + qhash % 3) % 3`); SearXNG uses a static user agent. `TIMEOUT` and `NO_RESULTS` break before backoff. There is no jitter or `Retry-After` handling.
- In the `auto` cascade, a failed backend (anything except `NO_RESULTS`) records a cooldown expiry in `<cache-dir>/health_<backend>.txt`: 8 s default, 25 s `RATE_LIMITED`, 45 s `CAPTCHA`, 90 s `BLOCKED`, 15 s `TIMEOUT`. A successful backend deletes its health file; expired files are ignored and left until overwritten/deleted. `TRIWEB_HEALTH=0` disables reading, writing and clearing health state. Health files are plain local files, not governed by the response-cache TTL or `--no-cache`.
- YouTube ignores `--freshness`, does not append `site:` to its query, and post-filters parsed results through the normal `--domain` host check; its only results are watch URLs on youtube.com. Mwmbl and Wikipedia do not append `site:` either and are subject to the same `--domain` post-filter; both use `Accept: application/json` browser headers and rotate profiles on retry.
- `TIMEOUT` and `NO_RESULTS` are not retried on the same backend; the cascade moves on.
- On overall failure, the aggregate error uses priority order `CAPTCHA > RATE_LIMITED > BLOCKED > TIMEOUT > BACKEND_UNAVAILABLE > NO_RESULTS`.
- Every hop logs whether a backend was skipped (for example, no SearXNG URL configured, or cooldown `health` skip).

### Transport hardening (CloakBrowser/CamoFox/Wigolo-informed)

[CloakBrowser](https://github.com/CloakHQ/cloakbrowser) is a source-patched stealth Chromium for anti-bot work, [CamoFox](https://github.com/redf0x1/camofox-browser) is a browser-automation project with persistent profile/session handling and direct-site search macros, and [Wigolo](https://github.com/KnockOutEZ/wigolo) is a keyless multi-engine search/retrieval reference. Their design principles were used as references for the plain-HTTP layer, without embedding or executing a browser or copying their code (which would violate the ~5 MB binary / no extra runtime constraints):

- **Consistent, realistic browser fingerprint + TLS/HTTP2 impersonation (v1.5)**: DDG HTML, DDG Lite, YouTube, Mwmbl and Wikipedia select one coherent header profile `(attempt - 1 + qhash % 3) % 3` (profile 0: Windows Chrome 116 with `Sec-CH-UA*`; profile 1: macOS Safari 15.5; profile 2: Windows Firefox 117), kept consistent across the `vqd` GET and HTML POST, or the Lite warmup GET and POST, for an attempt, and rotated on retry. `--tls-profile` selects the matching `libcurl-impersonate` target (`chrome116`/`safari15_5`/`ff117`) or an explicit target; `auto` follows the attempt's header profile. SearXNG uses a static `triweb/1.6` user agent. v1.4 page extraction sends browser profile 0 headers (Chrome UA, `Accept`, `Accept-Language`, `Sec-Fetch-*`), not a `triweb/` UA. Mwmbl/Wikipedia use `Accept: application/json` with browser JSON fetch headers. If impersonation is unavailable or disabled, stock libcurl is used and `stats.transport` states the fallback and reason.
- **Optional CAPTCHA/challenge helper (v1.5)**: on challenge detection/HTTP 202, the challenge URL/status/headers/HTML/UA/cookie/proxy and timeout/mode are sent as JSON on stdin to a local helper (`TRIWEB_CAPTCHA_HELPER`, or `~/.local/share/triweb/triweb_captcha.py`, `/usr/local/share/triweb/...`, `/usr/share/triweb/...`; interpreter `TRIWEB_PYTHON` or `python3`). The helper returns JSON `{ok, solver, cookie, user_agent, token, error}`. Built-in ArvanCloud solving is pure Python standard library (`__arcsjs`/`__arcsjsc` cookies); other challenge kinds require optional `pypasser` and, for browser solving, Patchright/Playwright. Returned cookies are merged/replayed with profile cookies, user-agent overrides, and tokens are added to DDG HTML/Lite form posts. Helper input is bounded (triweb sends challenge URL/headers/HTML caps of 2 KiB/16 KiB/256 KiB; the helper reads up to 4 MiB stdin, with its own 1 MiB HTML cap), stdout is capped at 256 KiB, and the helper is killed by process group on timeout.
- **Cookie/session continuity (v1.3/v1.4 persistent profiles)**: `Set-Cookie` headers from `vqd`, HTML, Lite warmup and Lite POST responses are merged by cookie name (first `name=value` segment before `;`, attributes ignored, a later value replaces the earlier one for the same name, 4096-byte cap) into the selected profile's jar and saved under the cache directory (`ddg_html_cookie_0..2.txt`, `ddg_lite_cookie_0..2.txt`). The jar is loaded before the next request for that profile, so sessions survive across invocations; CAPTCHA/blocked HTTP status or challenge/block page markers delete that profile's jar. Cookies are sent to the `vqd` GET, HTML POST, and both Lite warmup GET and POST. YouTube, SearXNG, Mwmbl and Wikipedia do not use these jars.
- **Consistent request origin**: HTML POST uses `Origin: https://html.duckduckgo.com` and `Referer: https://html.duckduckgo.com/`; Lite warmup GET uses normal document headers and Lite POST uses `Origin: https://lite.duckduckgo.com` and `Referer: https://lite.duckduckgo.com/lite/`; YouTube uses `Referer: https://www.youtube.com/`.
- **Warmup/session flow (v1.4, Wigolo-informed)**: DDG Lite first performs a GET of the Lite form page (stage `warmup`), records cookies, then submits the search as a form POST (`q`, `kl=us-en`, optional `df`) to the same endpoint (stage `lite`), preserving cookies across both requests.
- **Challenge/block detection**: in addition to HTTP 202/403/429 mapping, response headers `cf-mitigated: challenge` / `managed_challenge`, `x-ddg-captcha:` and `x-captcha:` are challenge signals. HTTP-200 body classification is split: challenge interstitials (titles `Just a moment`, `Checking your browser`, `Verifying you are human`; markers `cf-browser-verification`, `_cfchlopt`, `id="cmsg"`, `px-captcha`, `robot or human?` and DDG/Cloudflare challenge markers) map to `CAPTCHA`; blocked interstitials (titles `Attention Required`, `Access to this page has been denied`, `Access denied`; markers `you have been blocked`, `request blocked`, `cf-error-details`, `error 1020`, short-page `access denied`/`request unsuccessful`) map to `BLOCKED`. **Parsed results win** for DDG HTML/Lite, Mwmbl and Wikipedia: challenge/block classification applies only when zero results parsed. YouTube checks challenge markers before parsing and treats missing `ytInitialData` with block markers as `BLOCKED`.
- **Mwmbl/Wikipedia keyless fallbacks (v1.4, Wigolo-informed)**: after DDG Lite, `auto` tries Mwmbl's public JSON API then the Wikipedia MediaWiki search API; both are independent keyless indexes (source families `smallweb` and `wikimedia`) and can be selected explicitly or included in `all` for corroboration.
- **Direct-site fallback (CamoFox `@youtube_search` concept)**: for youtube.com domains `auto` tries direct YouTube search before DDG. It parses the embedded `ytInitialData` JSON (`videoRenderer` entries only) and joins channel, length, views and published age with ` | ` in the snippet.
- **Bring-your-own proxy**: set `TRIWEB_PROXY=http://host:port` (or a SOCKS URL supported by libcurl) and the transport shim sets `CURLOPT_PROXY`. Proxy credentials/rotation and a real residential proxy path were not tested here.

`triweb` does **not** ship CloakBrowser, CamoFox or Wigolo code, a Chromium binary, license keys, browser fingerprint C++ patches, browser macros, or behavioral mouse/keyboard humanization. v1.5 adds optional, separately loaded/installed TLS impersonation libraries and a local CAPTCHA helper (with a built-in ArvanCloud decoder adapted from MIT PyPasser); the core binary remains a ~0.44 MiB stripped CLI with a 5 s default wall budget. Automatic solving is best-effort, requires consent/authorization under target-site terms and law, and does not guarantee bypass or access.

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
| `--backends B` | `backends` | `auto`, `all`, or comma list of `searxng,ddg_html,ddg_lite,youtube,mwmbl,wikipedia` | `auto` |
| `--searxng-url URL` | `searxng_url` | base URL; overrides env/url file | discovered |
| `--retries N` | `retries` | integer 0..3 | 1 |
| `--max-time MS` | `max_time_ms` | integer 100..5000 (hard cap 5000; CLI rejects out-of-range, plugin clamps) | 5000 |
| `--extract N` | `extract` | integer 0..25; fetch/extract readable text for top N results (env `TRIWEB_EXTRACT`) | 0 |
| `--cache-ttl SECONDS` | `cache_ttl` | integer 0..86400; persistent JSON cache TTL, 0 disables (env `TRIWEB_CACHE_TTL`) | 300 |
| `--no-cache` | `no_cache` | boolean; disable cache read/write for this call | false |
| `--refresh-cache` | `refresh_cache` | boolean; bypass cache read and overwrite the entry with fresh results | false |
| `--cache-dir DIR` | n/a (CLI/env only) | cache directory for response cache, DDG cookie jars and health cooldown files (env `TRIWEB_CACHE_DIR`; else `~/.cache/triweb`) | `~/.cache/triweb` |
| `--format json\|jsonl` / `--jsonl` | n/a (CLI only) | output format (JSONL bypasses the cache) | `json` |
| `--tls-profile P` | `tls_profile` | `auto`, `off`/`none`/`system`, `chrome`, `safari`, `firefox`/`ff`, or an explicit target such as `chrome116`/`safari15_5`/`ff117` (env `TRIWEB_TLS_PROFILE`) | `auto` |
| `--captcha MODE` | `captcha` | `off`, `auto`, `http` (env `TRIWEB_CAPTCHA`) | `auto` |
| `--captcha-timeout MS` | `captcha_timeout_ms` | integer 100..60000; per-solve helper timeout, clamped to remaining budget (env `TRIWEB_CAPTCHA_TIMEOUT`) | 12000 |
| `--graph on\|off` | `graph` | opt-in graph ingestion for this query; `on` bypasses the response cache and adds a `graph` summary (env `TRIWEB_GRAPH`) | `off` |
| `--graph-space NAME` | `graph_space` | 1..32 chars from letters, digits, `.`, `_`, `-`; isolates graph JSONL per workspace/project (env `TRIWEB_GRAPH_SPACE`) | `default` |
| `--graph-space`/`--space` + `--cache-dir` (graph CLI) | `graph_space` (graph tool) | shared by all `triweb graph` actions; graph log is `<cache-dir>/graph/<space>/events.jsonl`; `TRIWEB_GRAPH_NEGATIVE_TTL` sets negative-receipt TTL seconds 60..2592000 (default 86400) | `default` / 86400 |

SearXNG URL resolution order: `--searxng-url` -> `SEARXNG_URL` -> `TRIWEB_SEARXNG_URL` -> `~/.local/share/triweb/searxng.url` -> absent (skipped hop).

Environment variables relevant to the new features: `TRIWEB_TLS_PROFILE`, `TRIWEB_IMPERSONATE` (`0`/`off`/`none`/`system`/`false` disables impersonation; another non-`auto` value is treated as a profile), `TRIWEB_IMPERSONATE_PROFILE`, `TRIWEB_IMPERSONATE_LIB`, `TRIWEB_IMPERSONATE_DIR`, `TRIWEB_DATA_DIR`, `TRIWEB_CAPTCHA`, `TRIWEB_CAPTCHA_TIMEOUT`, `TRIWEB_CAPTCHA_HELPER`, `TRIWEB_PYTHON`, `TRIWEB_CAPTCHA_HEADLESS` (`0`/false for browser solvers), `TRIWEB_CAINFO`/`CURL_CA_BUNDLE`/`SSL_CERT_FILE` (custom CA bundle; certificate verification remains enabled), `TRIWEB_EXTRACT` (valid 0..25; invalid/out-of-range values are ignored and leave the default), `TRIWEB_CACHE_TTL` (valid 0..86400; invalid/out-of-range ignored), `TRIWEB_CACHE_DIR`, `TRIWEB_YOUTUBE_URL`, `TRIWEB_MWMBL_URL` and `TRIWEB_WIKIPEDIA_URL` (hidden endpoint overrides for tests/self-hosting), and `TRIWEB_HEALTH=0` (disable persistent backend health cooldown in the auto cascade), and v1.6 `TRIWEB_GRAPH` (`on`/`off`), `TRIWEB_GRAPH_SPACE` and `TRIWEB_GRAPH_NEGATIVE_TTL` (60..2592000; invalid values in the graph CLI env are currently ignored except `TRIWEB_GRAPH_SPACE`, which fails as `USAGE` when invalid). CLI flags take precedence over environment defaults; invalid `TRIWEB_TLS_PROFILE`/`TRIWEB_CAPTCHA`/`TRIWEB_CAPTCHA_TIMEOUT` values fail as typed `USAGE` errors. The response cache is enabled by default for successful JSON responses; use `--cache-ttl 0` or `--no-cache` (or `TRIWEB_CACHE_TTL=0`) to disable it. Cookies and health files are controlled separately by real requests, CAPTCHA/block clears and cooldown expiry, not by response-cache TTL/no-cache; tests/benchmarks set an isolated `HOME`, `TRIWEB_CACHE_DIR` and `TRIWEB_CACHE_TTL=0` as appropriate.

### Output fields

Top-level JSON: `schema: "triweb.result.v1"`, `ok`, `query`, `results`, `triangulation`, `hops`, `stats`; backend errors also include `error: {code, message, retryable}` (`USAGE` and plugin-local errors have the leaner shape noted above).

`stats` includes `elapsed_ms`, `max_time_ms`, `returned`, `candidate_evidence`, v1.2 fields `cached` (boolean; true on a cache replay), `cache_ttl`, `extract_requested`, `pages_ok`, `pages_failed`, and v1.5 fields `transport` (loaded libcurl/impersonation library and target, or stock-libcurl fallback reason), `tls_profile`, `captcha_mode`, `captcha_solved`, `captcha_timeout_ms`. On a cache hit the cached response is replayed with its prior `stats.elapsed_ms` and no new backend/page hops; only the unique stats marker is replaced so `stats.cached` becomes true while `page.cached` fields remain unchanged.

Each result includes at least:

- `rank`, `title`, `url`, `snippet`
- `engine`, `engines`, `backends`, `source_families`
- `score`, `confidence` (calibrated), `confidence_raw` (heuristic), `confidence_label`, `corroborated`
- `coverage`, `grounding`, `missing_terms`, `published_year`
- `provenance`: `canonical_url`, `host`, `publisher`, `backend_count`, `family_count`, `evidence[]` with backend/engine/family/rank
- `components`: rank signal, coverage, title coverage, corroboration, freshness, source prior, anchor missing, and `confidence_raw`
- optional `page` (present when `--extract N` covers that result; failures also produce a page object with `ok:false`): `{ok, status, url, text, truncated, words, content_type, cached, elapsed_ms, error}`

When `--graph on`, query JSON (and the JSONL `meta` line) gains a compact optional `graph` object: `{enabled, space, events_added, nodes, edges, new_edges[≤8]}` where each new edge carries `id`, `subject`, `predicate`, `object`, `source_url`, `source_family`, `backend` and `confidence` (`single_source`/`corroborated`/`contested`); with graph off (the default) the field is absent and the existing `triweb.result.v1` contract is unchanged. Graph CLI/tool calls use a separate schema `triweb.graph.v1` (`ok`, `space`, `action`, plus action-specific `stats`/`result`/`paths`/`found`/`connected`/`source`; errors are `{schema, ok:false, error:{code,message}, paths:[]}` with exit 2). See [Headless graph connections](#headless-graph-connections-hgc-v16) and [CLI usage](#cli-usage) for fields and proof rules; graph `export --format jsonl` emits one full receipt event per line, `--format json` wraps them in an envelope, and `--format mermaid` renders an edge list.

Hops normally use backend `searxng`, `ddg_html`, `ddg_lite`, `youtube`, `mwmbl` or `wikipedia`; extraction adds hops with backend `"page"` and stage `"extract"` (outside the backend enum). Backend hops use stages `json`, `vqd`, `html`, `warmup`, `lite`, `youtube`, `mwmbl`, `wikipedia`, `captcha` (helper solve attempt; outcome `ok`/`error`) and `health` (for cooldown skips). The cache does not emit a hop on hit; it short-circuits before backends run. YouTube results carry engine `"youtube"`, backend `"youtube"`, and source family `"google"`; Mwmbl results carry engine/backend `"mwmbl"` and family `"smallweb"`; Wikipedia results carry engine/backend `"wikipedia"` and family `"wikimedia"`.

`--format jsonl` emits a `{"type":"meta",...}` line followed by zero or more `{"type":"result",...}` lines; there is no final summary line. Error output in JSONL is a single `meta` line.

---

## Requirements

- **Goose v2026.6** compiler/toolchain on `PATH` to build (`goose build`, `goose check`).
- Runtime for the built `triweb` binary: Linux with glibc, `libm.so.6`, and `libcurl.so.4` for network queries. Network queries load libcurl lazily at run time via `dlopen`; no libcurl development headers are needed at build time. `triweb version`/`help` do not touch the network.
- Python 3.8+ for the test suite and benchmark scripts.
- Optional SearXNG companion: `git`, `curl`, Python 3 with pip available to your user; installed only under `~/.local/share/triweb` (no root, Docker or systemd).
- Optional v1.5 TLS/HTTP2 impersonation: `curl` or `wget` and `tar` to run `scripts/install-curl-impersonate.sh`, plus a glibc `libcurl-impersonate` build matching your architecture (`aarch64`/`x86_64`/`arm` auto-detected); installed only under `~/.local/share/triweb/tls` (no root/system paths).
- Optional v1.5 CAPTCHA helper: Python 3.8+ (`make install` installs `triweb_captcha.py` under `~/.local/share/triweb`). The built-in ArvanCloud solver uses only the standard library. Non-ArvanCloud solvers additionally require a user-installed `pypasser` Python package (and `patchright` or `playwright` for browser-based Turnstile/Cloudflare/reCAPTCHA V2/V3 challenges).
- Optional OpenCode plugin: OpenCode v2.6.6 (tested).
- Tested platform: Linux aarch64 in the development sandbox. Other architectures/glibc systems are expected to work with Goose/libcurl but were not tested here.

---

## Build from source

```sh
cd goose-triweb
make check        # goose check triweb.goose
make build        # goose build triweb.goose -> ./triweb
make test         # builds and runs 45 deterministic tests against a local mock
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
- creates `~/.local/share/triweb` (`DATA_DIR` overridable) for the optional companions
- installs the optional CAPTCHA helper `triweb_captcha.py` to `~/.local/share/triweb/triweb_captcha.py`
- does not install `scripts/searxng.sh` or `scripts/install-curl-impersonate.sh`; run them from the repository checkout
- does not install `libcurl-impersonate` or PyPasser/Patchright/Playwright; run `scripts/install-curl-impersonate.sh` and/or install those Python packages separately if wanted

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

## Optional TLS/HTTP2 impersonation and CAPTCHA helper setup

### TLS/HTTP2 impersonation (v1.5)

```sh
scripts/install-curl-impersonate.sh
```

This downloads the upstream `libcurl-impersonate` v0.6.1 release archive for your architecture and extracts only the runtime `libcurl-impersonate-chrome.so*` and `libcurl-impersonate-ff.so*` files into `${TRIWEB_DATA_DIR:-~/.local/share/triweb}/tls` (user paths only; no root). `triweb` discovers that directory automatically; alternatively set `TRIWEB_IMPERSONATE_DIR`, `TRIWEB_IMPERSONATE_LIB`, or place the libraries on the system library path. Profiles are mapped as `chrome -> chrome116`, `safari -> safari15_5`, `firefox`/`ff -> ff117`; `--tls-profile auto` follows the attempt's rotating header profile. If the library is missing or a target is unsupported, `triweb` falls back to stock libcurl (or a supported target) and records the exact transport/fallback reason in `stats.transport`. Disable impersonation with `--tls-profile off` or `TRIWEB_IMPERSONATE=0`.

### CAPTCHA/challenge helper (v1.5)

`make install` places `triweb_captcha.py` at `~/.local/share/triweb/triweb_captcha.py`; `triweb` also accepts an explicit helper path via `TRIWEB_CAPTCHA_HELPER` and looks in `/usr/local/share/triweb` and `/usr/share/triweb`. The helper uses Python 3 (`TRIWEB_PYTHON` overrides the interpreter). It is only invoked when a challenge is detected, `--captcha` is not `off`, and enough wall budget remains.

- **Built-in ArvanCloud pure-HTTP solver**: dependency-free; decodes the challenge page's JSFuck `values()` payload into `__arcsjs`/`__arcsjsc` clearance cookies (decoder adapted from [PyPasser](https://github.com/xHossein/PyPasser), MIT). Works in both `auto` and `http` modes.
- **Optional PyPasser HTTP solvers**: if `pypasser` is installed for the helper's Python, `auto`/`http` also dispatch reCAPTCHA V3, GeeTest V4, Lemin and ARCaptcha when the challenge page exposes the required anchor/site-key/id; returned tokens are replayed into DDG HTML/Lite forms or cookies are replayed.
- **Optional browser solvers**: in `auto` mode only, if `patchright` or `playwright` and `pypasser` are installed, Cloudflare/Cloudflare Turnstile/reCAPTCHA V2/V3 challenges can use a headless browser (`TRIWEB_CAPTCHA_HEADLESS=0` to show the window if a display is available). `http` mode never launches a browser.
- Failures, timeouts, invalid helper JSON and empty results are bounded by `--captcha-timeout` and the remaining wall budget, logged as stage-`captcha` error hops, and surfaced as the usual typed `CAPTCHA` error if no retry recovers. Installing these optional packages is up to the user; `triweb` does not install them or call paid solving services. Automatic CAPTCHA solving may violate target-site terms and is not guaranteed to work; use only where authorized and consider `--captcha off`.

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

# v1.2: extract readable text from the top 2 result pages
triweb query "sqlite json1" --top 2 --extract 2

# v1.2: persistent cache controls (default TTL 300s; cache-dir defaults to
# TRIWEB_CACHE_DIR or ~/.cache/triweb)
triweb query "rust ownership borrow checker" --cache-ttl 600 --cache-dir .triweb-cache
triweb query "rust ownership borrow checker" --cache-dir .triweb-cache --refresh-cache
triweb query "rust ownership borrow checker" --no-cache
TRIWEB_CACHE_TTL=0 TRIWEB_EXTRACT=1 triweb query "sqlite json1"

# v1.3: direct YouTube search and persistent DDG cookie jars
triweb query "anime recaps 5 hours" --domain youtube.com --backends youtube --top 5 --no-cache
triweb query "anime recap full series 5 hour" --backends ddg_html,ddg_lite --retries 1
# clear persistent DDG session jars in a custom cache dir
rm -f .triweb-cache/ddg_html_cookie_*.txt .triweb-cache/ddg_lite_cookie_*.txt

# v1.4: DDG Lite warmup+POST, Mwmbl/Wikipedia fallbacks and health cooldown controls
triweb query "sqlite json1" --backends ddg_lite --retries 0
triweb query "goose programming language aardappel" --backends mwmbl,wikipedia --top 5
TRIWEB_HEALTH=0 triweb query "rust ownership borrow checker" --backends auto
rm -f .triweb-cache/health_*.txt

# v1.5: TLS/HTTP2 profile and optional automatic CAPTCHA solving
triweb query "rust ownership borrow checker" --tls-profile chrome
TRIWEB_IMPERSONATE=0 triweb query "rust ownership borrow checker" --tls-profile off
triweb query "rust ownership borrow checker" --captcha off
triweb query "rust ownership borrow checker" --captcha auto --captcha-timeout 5000
TRIWEB_TLS_PROFILE=safari TRIWEB_CAPTCHA=http triweb query "goose programming language aardappel" --backends ddg_html

# v1.6: opt-in headless graph memory per workspace/space
triweb query "alpha beta acquisition" --graph on --graph-space work --cache-dir .triweb-cache
triweb query "beta epsilon partnership" --graph on --graph-space work --extract 1 --cache-dir .triweb-cache
triweb graph stats --graph-space work --cache-dir .triweb-cache
triweb graph entities --graph-space work --limit 20 --cache-dir .triweb-cache
triweb graph expand "Alpha Corp" --graph-space work --depth 2 --evidence --cache-dir .triweb-cache
triweb graph path "Alpha Corp" "Epsilon AI" --graph-space work --evidence --cache-dir .triweb-cache
triweb graph connect "Alpha Corp" "Epsilon AI" --graph-space work --evidence --cache-dir .triweb-cache
triweb graph explain EDGE_ID --graph-space work --cache-dir .triweb-cache
triweb graph contradictions --graph-space work --evidence --cache-dir .triweb-cache
triweb graph diff --graph-space work --since 2026-12-01 --limit 20 --cache-dir .triweb-cache
triweb graph export --graph-space work --format mermaid --cache-dir .triweb-cache
triweb graph forget --graph-space work --cache-dir .triweb-cache

triweb version
triweb help
```

Graph options: `--graph-space/--space NAME`, `--cache-dir DIR`, `--evidence`, `--depth 1..3` (`expand`), `--max-hops 1..5` (`path`/`connect`), `--relations r1,r2`, `--since EPOCH|YYYY-MM-DD` (`diff`, default last 24 h), `--limit 1..200`, `--format jsonl|json|mermaid` (`export`), `--budget-ms/--max-time MS`, `--backends LIST`, `--searxng-url URL`, `--retries 0..3`, `--extract N`, `--no-cache`, `--tls-profile`, `--captcha`, `--captcha-timeout` (connect web fallback). Positional arguments: none for `stats`/`entities`/`contradictions`/`diff`/`forget`/`export`, one for `expand`/`explain`, two (`FROM TO`) for `path`/`connect`. Graph errors are typed JSON (`USAGE`, `NOT_FOUND`, etc.) with exit 2. `triweb help` lists the v1.6 options and commands.

`--` ends option parsing; remaining arguments are treated as query words. `search` is accepted as an alias for `query`; `-q`, `-n` and `-h` aliases also exist (some are omitted from `triweb help`). Options are space-separated (`--top 5`, not `--top=5`).

Optional transport proxy: `TRIWEB_PROXY=http://host:port triweb query "..."` (passed to libcurl via `CURLOPT_PROXY`; credentials must be embedded in the URL). libcurl also honors ambient `NO_PROXY`/`no_proxy`, so a local SearXNG URL listed in `NO_PROXY` (typical loopback setups list `127.0.0.1,localhost,::1`) is bypassed while direct DDG backends and `--extract` page requests use the proxy. SearXNG fetches its upstream engines server-side from the SearXNG host's region, so geographic proxy tests should use direct DDG backends or a remotely hosted SearXNG instance. When `TRIWEB_PROXY` is unset, libcurl's ambient `http_proxy`/`HTTPS_PROXY`/`ALL_PROXY`/`NO_PROXY` handling still applies, so a proxy may still be used from the environment.

---

## OpenCode integration

The plugin source is [opencode-plugin/index.ts](opencode-plugin/index.ts). `make install` copies it to `~/.config/opencode/plugins/triweb.ts`; OpenCode V2 auto-discovers plugin files in that directory. No configuration entry is required.

What it registers:

- plugin id: **`triweb`**
- namespace: **`triweb`**
- tool: **`tools.triweb.search`** (`triweb_search`)
- tool: **`tools.triweb.graph`** (`triweb_graph`)
- `triweb_search` typed input schema (raw JSON Schema, not Zod): `query` (required, string 1..512 characters; CLI enforces 512 **bytes**), optional `top` 1..25, `domain`, `freshness`, `mode`, `backends` (unconstrained string), `searxng_url`, `retries` 0..3, `max_time_ms` 100..5000 (plugin clamps out-of-range values), `extract` 0..25, `cache_ttl` 0..86400, `no_cache` boolean, `refresh_cache` boolean, `tls_profile` string, `captcha` enum `off|auto|http`, `captcha_timeout_ms` 100..60000 (plugin clamps), and v1.6 `graph` enum `on|off` plus `graph_space` (pattern `^[A-Za-z0-9._-]{1,32}$`). The plugin passes `extract`/`cache_ttl`/`no_cache`/`refresh_cache`/`tls_profile`/`captcha`/`captcha_timeout_ms`/`graph`/`graph_space` to the CLI; `cache_dir` and helper/impersonation library paths are CLI/env-only.
- `triweb_graph` typed input schema: `action` enum `path|expand|connect|diff|contradictions|explain` (required), `from`/`to` (path/connect), `entity` (expand), `edge_id` (explain), `graph_space`, `depth` 1..3, `max_hops` 1..5, `relations`, `since`, `limit` 1..200, `evidence` boolean, `extract` 0..25, `backends`, `searxng_url`, `retries` 0..3, `budget_ms` 100..5000 (connect), `tls_profile`, `captcha`, `captcha_timeout_ms`, `no_cache`. It validates required positionals locally (typed `USAGE` errors), spawns `triweb graph ...`, and bounds `triweb.graph.v1` output to **25 nodes, 50 edges and 16 KiB** (`caps` metadata, `output_truncated: true` when trimmed, one evidence receipt per edge after the byte cap, and a typed `OUTPUT_TRUNCATED` fallback if still too large).
- typed JSON results: `triweb_search` returns schema `triweb.result.v1`; backend errors are returned intact so the model can inspect `error.code`, `hops`, and `retryable`. Results may include `confidence_raw`, an optional `page` object, and the optional v1.6 `graph` summary; `stats` includes cache/extraction counters. `triweb_graph` returns schema `triweb.graph.v1` (errors keep `error.code`/`error.message` and `paths: []`). Plugin-local errors (`TRIWEB_UNAVAILABLE`, `TRIWEB_OUTPUT_INVALID`, and graph `OUTPUT_TRUNCATED`) are bounded JSON; a killed/timed-out child with empty stdout reports `TRIWEB_OUTPUT_INVALID` rather than `TIMEOUT`.

The search tool description states when to use it (“keyless, no API key, provenance-aware web search for public internet results”), documents graph ingestion, and explicitly says **not** to use it for local repository/file/code search (use native grep/glob/read), and that it is **not** the built-in `websearch` tool and does not replace it. The graph tool is for remembered entities/relations, cross-query proof paths, contradictions/freshness and local-first/negative-evidence `connect`; persistence is opt-in via `graph: "on"` on searches or `connect` web fallback, and spaces should be used to isolate projects.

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

# optional: remove persistent cache and companion install/data
rm -rf ~/.cache/triweb ~/.local/share/triweb
```

If you copied the plugin into a project's `.opencode/plugins/triweb.ts` instead, delete only that file. `make uninstall` removes the binary, plugin and installed `triweb_captcha.py` helper and leaves cache/other data in place (printing a note). No system-wide paths are touched.

---

## Tests

The deterministic suite runs the compiled binary against a local mock server (`tests/mock_server.py`) that imitates SearXNG JSON, DuckDuckGo `vqd`/HTML, DDG Lite warmup+POST, YouTube `ytInitialData`, Mwmbl JSON and Wikipedia MediaWiki API endpoints, including error statuses, challenge/block markers, slow responses and recorded request headers/cookies.

```sh
make test
# or, against the existing binary:
TRIWEB=$PWD/triweb python3 tests/run_tests.py
# 50/50 tests passed (make test builds first and requires `goose` on PATH)
```

Coverage includes core paths (not every branch; see [docs/LIMITATIONS.md](docs/LIMITATIONS.md) §11 for the explicit gap list):

- 12 known-answer queries with asserted top title/URL, non-ASCII queries (`東京 天気`, `café résumé guide`), default cap
- `NO_RESULTS`, malformed body, HTTP 202 human verification -> `CAPTCHA`, 403 -> `BLOCKED`, 429 -> `RATE_LIMITED`, 500 -> `BACKEND_UNAVAILABLE`, request timeout -> `TIMEOUT`
- hard wall cap <= 5s across a slow backend chain (mock sleep 6s)
- missing SearXNG configuration -> skipped hop + `BACKEND_UNAVAILABLE`
- DDG HTML `vqd` flow, redirect unwrapping, HTML entity cleanup, tracking parameter cleanup
- DDG Lite warmup GET + POST form/session flow (mock requires the warmup cookie plus exact `Origin`/`Referer`), redirect/tracking cleanup
- DDG HTML 202/CAPTCHA/empty/malformed/vqd failure variants
- cascade paths: no SearXNG -> DDG HTML; SearXNG 429 -> DDG HTML; SearXNG 429 -> DDG HTML 202 -> DDG Lite; exhausted cascade aggregate error priority; v1.4 fallback to Mwmbl then Wikipedia
- v1.4 persistent backend health cooldown: `health_searxng.txt` created on failure, skipped with stage `health`/outcome `skipped`/error `RATE_LIMITED` without contacting the backend, expiry, `TRIWEB_HEALTH=0` bypass, and stale health deletion on success
- v1.4 Mwmbl and Wikipedia explicit backend tests (parsed results, families/stages, browser UA + `Accept: application/json`, HTTP/challenge/block/empty/malformed error mappings)
- retry with header-profile rotation (DDG HTML 202 then 200), SearXNG 429 retry then success
- vqd `Set-Cookie` capture, cookie forwarding, and `html.duckduckgo.com` Origin/Referer on the HTML POST (mock rejects the POST if missing)
- HTTP-200 Cloudflare-style block page => `BLOCKED` for DDG HTML and DDG Lite; challenge interstitial => `CAPTCHA`; parsed results win over block markers
- `TRIWEB_PROXY` transport path (invalid proxy => quick typed `BACKEND_UNAVAILABLE`)
- backend family merge/triangulation for the same canonical URL across all backends, including Mwmbl/Wikipedia evidence in `all`
- domain filter subdomain boundary
- publisher diversity cap (max 2 per host) and v1.3 exemption for domain-filtered searches
- JSONL meta + result lines (no summary line) and `--format` alias
- freshness/mode options and score reweighting
- CLI validation leans `USAGE` JSON and exit 2
- full-page extraction (`--extract`): extracted text, truncation, per-page failure, challenge-page rejection as `CAPTCHA`, browser headers, and `page`/`extract` hop ledger
- persistent search cache: hit without backend request, `--extract` cache replay sets only `stats.cached` (`page.cached` stays false; no backend/page refetch), `--no-cache`, `--refresh-cache`, TTL expiry, and TTL 0 writes nothing
- source-family independence aliases and syndication deduplication (`Startpage` -> Google family, `Yahoo` -> Bing family, Brave/Mojeek kept distinct)
- calibrated confidence matches the embedded lookup table and label thresholds against `bench/calibration.json`
- v1.3 DDG profile cookie jar persistence, reload into the next request, merge/save, and deletion of the selected profile jar on CAPTCHA
- v1.3 YouTube backend parsing (`ytInitialData` titles/channel/length/views/age), error mapping (HTTP 202 CAPTCHA, 200 CAPTCHA marker, Cloudflare block, malformed/missing initial data, empty results), Referer/search_query, family `google`, and host-cap bypass
- v1.3 YouTube cascade after SearXNG failure, and retry profile rotation on YouTube 202 then 200
- v1.5 TLS/HTTP2 profile options (default/explicit/env validation) and transport stats; deterministic tests isolate `TRIWEB_IMPERSONATE=0` and a nonexistent CAPTCHA helper by default
- v1.5 CAPTCHA helper success on SearXNG HTTP 202 (cookie + user-agent replay, `S_CAPTCHA` ok hop, same-attempt retry even with `--retries 0`, input JSON/mode/timeout passed), built-in ArvanCloud pure-HTTP helper decoding/replaying `__arcsjs`/`__arcsjsc`, DDG HTML `g-recaptcha-response` token replay, helper failure/timeout bounds (`--captcha off` does not invoke helper), and `--captcha http` mode
- v1.6 HGC: opt-in persistence (graph off default creates no directory), JSONL locking/mode/fields, dedup and cache bypass, cross-query memory, aliases (`same_as`), page-extraction evidence, proof-carrying `path`/`expand`/`explain`, `relations`/`depth`/`limit` filters, contradictions (`ceo_of` functional conflict, `acquired` reverse conflict), `diff` dedup/since parsing, `no_evidence` TTL replay/expiry/refresh, `connect` local-first zero-request behavior and web fallback, `export` jsonl/json/mermaid, `forget` space isolation, corrupt-line tolerance, env options, and typed graph `USAGE`/`NOT_FOUND` errors
- version/help without network (help lists `youtube`, `mwmbl`, `wikipedia`, `--tls-profile`, `--captcha`, `--captcha-timeout`, `--graph`, `--graph-space`, `graph connect` and `graph contradictions`)

The initial `vqd` baseline tests were made to pass before the novelty/fusion layer was added; the current suite exercises baseline, fusion, v1.2 extraction/cache/family/calibration, v1.3 cookie/YouTube, v1.4 warmup/fallback/health/challenge, v1.5 TLS-profile/CAPTCHA-helper and v1.6 HGC graph paths together against a mock whose fixtures mirror parser expectations (not captured live pages). The default test environment disables impersonation and helper discovery so tests do not depend on system-installed libraries or Python packages; TLS/CAPTCHA tests opt in explicitly with fake helper scripts or the shipped ArvanCloud decoder. The suite does not cover live TLS fingerprint verification, real internet CAPTCHAs, optional PyPasser/browser solver packages, redirects/TLS failures, header-cap overflow/body-cap truncation, many URL/Unicode/scoring edge cases, companion pin fallback, live extraction of arbitrary real pages, cache/cookie/health corruption/permission edge cases, YouTube localization/pagination, live Mwmbl/Wikipedia behavior, large multi-writer graph contention, non-English relation extraction, or every CLI/plugin branch; see [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

---

## Benchmarks

Raw captured results are committed in [`bench/results/graph_bench.json`](bench/results/graph_bench.json), [`bench/results/v13_live_probe.json`](bench/results/v13_live_probe.json), [`bench/results/v13_offline_checks.json`](bench/results/v13_offline_checks.json), [`bench/results/bench.json`](bench/results/bench.json), [`bench/results/live_reliability.json`](bench/results/live_reliability.json) and [`bench/results/advanced_bench.json`](bench/results/advanced_bench.json). Re-run the historical live captures or the v1.3 live probe with:

```sh
scripts/searxng.sh ensure
python3 bench/run_bench.py
python3 bench/live_reliability.py
python3 bench/live_v13_probe.py --output bench/results/v13_live_probe.json
```

Offline v1.3 benchmarks and calibration reproduce with:

```sh
python3 bench/bench_suite.py --quick --output bench/results/v13_offline_checks.json
python3 bench/calibrate.py --dataset bench/calibration_dataset.json --json-out bench/calibration.json
python3 bench/graph_bench.py --rounds 15   # v1.6 deterministic graph vs flat-search benchmark
```

### Headless graph benchmark (v1.6, deterministic loopback)

`bench/graph_bench.py` runs the real binary against `tests/mock_server.py` in an isolated temp HOME/cache with no internet, ingesting three fixtures (`alpha beta acquisition`, `beta epsilon partnership`, `gamma holdings alias acquisition`) into space `bench`, then comparing local graph queries with fresh flat-search refetches (`--no-cache`). Latest committed capture in [`bench/results/graph_bench.json`](bench/results/graph_bench.json) (15 rounds, 2 warmups; absolute ms vary on this noisy host, request counts and proof checks are deterministic):

| Case | Median | p95 | HTTP requests/call | Proof/output |
| --- | --- | --- | --- | --- |
| `graph path "Alpha Corp" "Epsilon AI" --evidence` (2 hops) | **49.96 ms** | 69.41 ms | **0** | 2/2 edges with quote+URL+family+backend+origin+obs receipts; 2,606 B |
| flat two-query refetch of the same source facts | 298.40 ms | 489.50 ms | 2 | isolated result lists, no cross-query path/receipts; 4,810 B |
| `graph connect "Alpha Corp" "Epsilon AI" --evidence` (local-first) | **42.79 ms** | 62.38 ms | **0** | 2-hop path, `source:"graph"`; 2,673 B |
| `graph connect "Novel One" "Unseen Two"` negative receipt replay | **33.23 ms** | 50.95 ms | **0** | `source:"negative_cache"`, TTL expiry preserved; 254 B |
| flat refetch of the same negative query | 161.27 ms | 264.93 ms | 1 | no negative memory; 1,942 B |

Ingest produced 6 nodes, 4 edges (1 corroborated, 3 single-source), 7 relation observations and 5 sources from 3 queries; all deterministic checks passed (zero HTTP for local path/connect/negative replay, every path edge receipt-bearing, expected graph shape). Measured speedups in that capture: path **5.97×** and negative replay **4.85×** versus flat refetch; HTTP requests per call dropped from 2→0 and 1→0. This benchmark measures local cross-query memory and network avoidance on a mock, not live-web search quality or graph-database performance.

**v1.3 live probe (2026-12-23):** `bench/live_v13_probe.py` ran two opt-in live probes against the v1.3 binary (version and SHA-256 recorded in the raw capture `bench/results/v13_live_probe.json`) with SearXNG stopped/closed-loopback:

- direct YouTube (`--domain youtube.com --backends youtube --top 5 --retries 0 --no-cache`): **ok**, 5 results from 18 candidate `videoRenderer` entries, 1 hop status 200, wall 2423.24 ms, no cookie files created;
- auto cascade with unreachable SearXNG (`--backends auto --searxng-url http://127.0.0.1:1 --top 5 --retries 1 --no-cache`): **ok**, 5 results via `ddg_html`, SearXNG failed with `BACKEND_UNAVAILABLE` (2 attempts), DDG `vqd` 200 + HTML 200, wall 2411.67 ms, and one per-profile jar (`ddg_html_cookie_1.txt`) persisted in the isolated cache dir.

These are two single-query smoke probes, not a replacement for the v1.2 20-query/240-row live captures below (which were not re-run for v1.3).

### Live 20-query reliability (v1.2 capture; historical v1.1 below)

Run on 2026-12-23 against the local SearXNG companion (`127.0.0.1:8888`), after enabling additional SearXNG engines (`bing`, `brave`, `qwant`, `yahoo`). Each query alternated execution order between `triweb auto` (top 10, max 5000 ms, `--no-cache`) and a direct `curl` request to the same SearXNG JSON endpoint (`-m 5`) as the closest trivial keyless path. Raw results: `bench/results/live_reliability.json` (generated `2026-12-23T01:05:44Z`, binary SHA-256 `d46ca8fc4162...`).

| Path | Success | Rate-limit hops | Blocked hops | CAPTCHA hops | Timeout hops | Median wall | p95 wall |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `triweb auto` (v1.2) | 20/20 (100.0%) | 0 | 0 | 0 | 0 | 1378.9 ms | 3231.9 ms |
| SearXNG JSON via `curl` | 20/20 (100.0%) | 0 | 0 | 0 | 0 | 1579.3 ms | 2644.2 ms |

- **Overhead gate:** median wall ratio `0.873` (`-200.4 ms` vs direct `curl`), i.e. median is **12.7% faster** in this run (well under the +10% worse gate). p95 was higher for triweb (3231.9 vs 2644.2 ms) due to run-to-run upstream variance.
- **Reliability:** 20/20 vs 20/20 in this snapshot. An earlier same-day v1.2 run before the SearXNG engine expansion was also 20/20 vs 20/20 with ratio 0.996 (`-6.6 ms`); upstream engine selection and host load move these numbers run to run.
- Historical v1.1 capture (2026-12-22, same script/queries): `triweb auto` 20/20 vs `curl` 19/20; ratio 0.926 (`-85.2 ms`), p95 1619.9 vs 1340.7 ms. The earlier v1.0 run was 18/20 vs 18/20 (ratio 1.060, +6.0%); its raw snapshot is in git history (commit `ee7ae69`). Keyless upstream behavior varies between runs. These are real 20-query snapshots, not guarantees. See `docs/REPORT.md` for detail.

### Live multi-query captures (v1.2, 2026-12-23)

Opt-in live scripts beyond the 20-query comparison are documented in [`bench/ADVANCED_BENCHMARKS.md`](bench/ADVANCED_BENCHMARKS.md) §"Live captures (2026-12-23)", with raw results under `bench/results/`:

- **Live longitudinal (single UTC day):** 240 queries in two 120-query batches against local SearXNG `auto`; combined **232/240 ok (96.7%)** (batch 1 112/120 with `CAPTCHA: 7`, `TIMEOUT: 1`; batch 2 after engine expansion 120/120); wall p50 1600.37 ms, p95 3203.52 ms, p99 5028.00 ms. **Days observed: 1** (`2026-12-23`); `multi_day_observed: false`. The recorder is resumable JSONL; no multi-day claim is made until later calendar days are actually captured.
- **Live concurrency/memory/failure/extraction suite:** concurrency 0 errors at levels 1–8 and 3 `TIMEOUT` errors at level 16 (24 requests each); live memory RSS medians 8.615–8.735 MB across `--top` 1..25 (minimal launcher); injected unavailable-SearXNG fallback 9/10 ok (1 query failed with `CAPTCHA` on both DDG backends); live `--extract 2` extracted 5 pages and failed 5 with `TIMEOUT` in the full-suite run, including two 5.16/5.39 s page timeouts that **violated the intended 5 s hard cap** in that capture. An immediate extract-only retest (`bench/results/live_extract_retest.json`) recorded 5/5 queries ok in 3464–4758 ms wall with 8 pages ok and 2 page timeouts; the outlier cause was not isolated.
- **Live geographic proxy capture:** public-proxy egress checks and direct-DDG region results are in `bench/results/geo_live_summary.json`; because libcurl honors ambient `NO_PROXY`, local SearXNG queries bypass `TRIWEB_PROXY` and upstream SearXNG fetches come from the SearXNG host's region, so geographic runs use direct DDG backends (`ddg_html,ddg_lite`) and record only the regions actually measured.

### Advanced offline benchmarks and calibration (v1.3 quick run; v1.2 capture retained)

[`bench/ADVANCED_BENCHMARKS.md`](bench/ADVANCED_BENCHMARKS.md) documents six offline loopback suites (longitudinal recorder, geo/proxy self-test, fault injection/recovery, source-family independence, concurrent subprocess latency, memory by `--top`). A fresh quick run on 2026-12-23 against `triweb 1.3` is saved in `bench/results/v13_offline_checks.json` (generated `2026-12-23T08:00:45Z`); the earlier v1.2 capture remains `bench/results/advanced_bench.json`.

- **Fault injection/recovery**: 15/15 scenario expectations met, 12/12 recoverable scenarios recovered, fallback 6/15 faulted scenarios (40.0%), retry recovery 5/5, median time-to-recovery 116.13 ms.
- **Independence**: **19/19** labelled cases pass (100% family-count, corroboration, exact-label and backend-count accuracy), including the former `ddg` ↔ DuckDuckGo gap.
- **Concurrency**: 0 errors across levels 1–16 (16 requests each); p50 wall 84.48–655.7 ms (spawn- and loopback-dominated; shared-host jitter affects higher levels).
- **Memory**: RSS median **9.986 MB** at `--top 1` and **10.008 MB** at `--top 25` (reported medians 9.984–10.008 MB across `--top` 1..25) using a minimal `python3 -S` launcher; all runs returned the requested counts. The v1.2 capture reported 8.684/8.715 MB (8.594–8.715 MB across `--top`); both are well under the 20 MB budget and host/load dependent.
- All suite requests use isolated `HOME`, unique `TRIWEB_CACHE_DIR` and `TRIWEB_CACHE_TTL=0` so the persistent response cache cannot alter results; DDG cookie jars and v1.4 health cooldown files are isolated in the same temporary cache directory and are not exercised by the benchmark loopback fixtures (DDG warmup/cookie/YouTube/health behavior is covered by the deterministic test suite and v1.3 live probe).

[`bench/CALIBRATION.md`](bench/CALIBRATION.md) documents calibration on the synthetic deterministic dataset (`bench/calibration_dataset.json`: 59 queries, 218 fixture results, 633 labeled returned rows, 205 correct, base rate 0.3239; 15 strong-distractor queries; no internet):

- Raw heuristic confidence: Brier **0.3237**, ECE **0.35239** (base-rate Brier baseline 0.21897; raw is overconfident).
- Embedded lookup table in-sample: Brier **0.16473**, ECE **0.0089**; grouped 5-fold out-of-fold Brier **0.17031**, ECE **0.05652**.
- Platt baseline out-of-fold: Brier **0.20053**, ECE **0.11986**.
- Calibrated labels use high ≥0.75 / medium ≥0.50; the table plateaus at 0.754. **This is synthetic dataset calibration, not broad live-web validation**; recalibrate on live labeled data before trusting probabilities.

### Resource and latency budgets

| Gate | Budget | Measured | Status |
| --- | --- | --- | --- |
| Goose core lines | <= 1500 | 1,024 total (23 full-line comments) | pass |
| C shim lines | <= 1500 (v1.5 raised from 300 for process runner) | 801 total (~737 non-comment) | pass under revised v1.5 budget; exceeds old 300-line cap |
| Stripped binary | <= 5 MB | v1.6: 461,336 bytes stripped copy (~0.44 MiB); unstripped build 511,920 bytes (~0.49 MiB); v1.5 was 330,264/367,696 bytes | pass |
| Peak RSS (offline `--top` memory benchmark) | <= 20 MB | v1.3 quick run: 9.984–10.008 MB reported medians across `--top` 1..25 (9.986 MB at `--top` 1, 10.008 MB at `--top` 25; minimal `python3 -S` launcher); v1.2 quick run: 8.594–8.715 MB; historical live v1.1 reading 18.93 MB came from the older parent-inflated `wait4` method | pass on the offline benchmark; historical live value shown for provenance |
| Cold start, no network | <= 15 ms median | historical v1.1: 14.27 ms best batch (not in current raw JSON); committed latest v1.1 batch medians 16.59–16.97 ms (CPU median 5.3–5.4 ms; `/bin/true` 11.72 ms); not re-run for v1.2–v1.6 | borderline on noisy shared host |
| Live tool overhead vs `curl` | <= +10% median | v1.2 (2026-12-23): -12.7% median (ratio 0.873); historical v1.1: -7.4% (ratio 0.926); v1.0: +6.0%; not re-run for v1.3–v1.6 | pass in v1.2 and v1.1 runs |
| No API keys / no per-query billing | required | none used | pass |
| Runtime dependencies | libc/libcurl only | `libm.so.6`, `libc.so.6`; stock libcurl `.so.4` loaded via `dlopen`, with optional `libcurl-impersonate` `.so` loaded the same way; optional Python CAPTCHA helper is a separate local process | pass |

Cold-start measurement uses `posix_spawn` + `wait4`, stdout to `/dev/null`, no network. The shared development sandbox has large process-start noise (`/bin/true` alone varied from ~10 to ~11 ms median, with p95 >20 ms), so the wall-clock cold-start is reported honestly as borderline rather than cherry-picked; CPU time median for `triweb version` is ~5.7 ms. The older 17.4–18.9 MB live RSS figures were measured with `wait4` from the heavy benchmark parent process, whose resident set inflated child `ru_maxrss`; the new minimal-launcher offline memory suite avoids that inflation, and its numbers do not measure live page extraction.

Direct comparisons against OpenCode's built-in `websearch` and `mcp-searxng` are not included: the OpenCode `opencode` provider returned `ServiceUnavailableError: Web search request failed: opencode` when called through `/api/websearch`, and `mcp-searxng`/`npx` are not installed in this environment.

---

## Limitations

The full audit of known limitations, implementation caveats and test gaps is in **[docs/LIMITATIONS.md](docs/LIMITATIONS.md)**. Highlights:

- **Keyless endpoints are not contractual.** DuckDuckGo HTML/Lite, YouTube, Mwmbl and Wikipedia can return CAPTCHA/blocked pages or change markup/JSON structure; header rotation, persistent cookies, warmup POST, retries, health cooldown, optional TLS impersonation, optional CAPTCHA solving and fallback backends improve odds but cannot guarantee availability, and CAPTCHA/block detection are bounded heuristics (valid HTML with changed markup can yield `NO_RESULTS`; CAPTCHA substring false positives are possible; YouTube checks challenge markers before parsing and its parser only recognizes `videoRenderer` in the current nested `ytInitialData` shape with no pagination; Mwmbl/Wikipedia parse at most the first 80 items). SearXNG upstream engines can time out, causing empty/slow results.
- **TLS impersonation is optional and best-effort (v1.5).** It applies only when `libcurl-impersonate` is installed and loadable; otherwise stock libcurl is used and `stats.transport` records the fallback reason. Mapped targets (`chrome116`, `safari15_5`, `ff117`) depend on the installed library version; unsupported targets fall back to a supported target with a note. Impersonation is not a guarantee against bot detection and was tested with a local mock plus an ad-hoc live DDG check, not a broad fingerprint-validation study.
- **Automatic CAPTCHA solving is optional, best-effort and has legal/reliability caveats (v1.5).** The helper requires Python 3 and a discoverable `triweb_captcha.py`; only the ArvanCloud pure-HTTP decoder works with the standard library alone. Other challenge kinds require optional `pypasser` and, for browser-backed solving, Patchright/Playwright; no paid API is used. Helper runs are bounded by `--captcha-timeout` and the remaining wall budget, limited to 2 solves per invocation, and can fail/timeout or be rejected by the target; challenges are detected heuristically and replay is limited to cookies, user-agent and `g-recaptcha-response` on DDG HTML/Lite forms. Automated CAPTCHA solving can violate target-site terms or law and is not guaranteed; use `--captcha off` (or `TRIWEB_CAPTCHA=off`) where not authorized.
- **Budget and concurrency.** The wall deadline covers network requests, backoff sleeps and between-backend checks, not post-response parsing/scoring/serialization; `stats.elapsed_ms` is captured before output serialization. Low budgets can be exceeded by fixed overhead. Per-request caps are hardcoded (SearXNG 3400 ms; DDG vqd/HTML 2200 ms; DDG Lite warmup 1500 ms + POST 2000 ms; YouTube 3000 ms; Mwmbl 3200 ms; Wikipedia 2800 ms). `--backends all` executes **sequentially**, not concurrently. DNS can outlast nominal timeouts with libcurl's synchronous resolver.
- **Backend parsing and evidence.** SearXNG considers only the first 80 result items; missing-engine/invalid-URL items are silently dropped; numeric `publishedDate` is ignored; same-family engines on one item deduplicate to one evidence record. DDG parsing is marker/attribute-substring-based, entity support is small/case-sensitive, and DDG result parsing has no count cap beyond the 2 MB body limit. v1.4 DDG cookie jars store only printable ASCII (no cookie attributes/expiry/domain/path handling), are plaintext under the cache directory, and are not cleared by TTL/no-cache; DDG HTML, DDG Lite, YouTube, Mwmbl and Wikipedia share the three-profile selection/hash rule; SearXNG uses a static `triweb/1.6` UA; page extraction sends browser profile 0 headers; Mwmbl and Wikipedia parse at most 80 items (Wikipedia requests `srlimit=10`) and do not paginate; YouTube results are labelled with the Google source family and YouTube ignores `--freshness`, has a 3000 ms request cap, ignores non-`videoRenderer` content and does not paginate; retries use bounded backoff with no jitter/`Retry-After`; persistent health cooldown applies only to the `auto` cascade and is stored as plaintext `health_<backend>.txt` expiry epochs.
- **Domain filter + publisher diversity cap.** Normally diversity limits selection to at most 2 results per exact host, and subdomains/ports can bypass it. Since v1.3 the cap is disabled for **all** `--domain` searches (not only a single filtered host) and for youtube-only backend selection; skipped candidates are 0 in those modes. `--domain` appends `site:domain` to SearXNG/DDG queries (not YouTube, Mwmbl or Wikipedia) and post-filters all results; trailing-dot/IDN/IPv6 hosts are not handled well.
- **URL, encoding and scoring limitations.** Canonicalization forces `https://` in `provenance.canonical_url`, ignores scheme/merges wrong-scheme ports, strips GitHub `/tree/main` suffix blindly, ignores charset/UTF-8 validation (byte truncation can split code points), and caps URLs at 2048 bytes. Queries are capped at 512 **bytes** and 32 unique terms; tokenization/case folding is ASCII/English-centric; punctuation-only queries can look high-confidence. Source prior is a spoofable hostname heuristic; freshness is a hint with crude year extraction; no pagination; language/safesearch are hardcoded (`en`/`us-en`, safesearch 0).
- **Confidence calibration is synthetic and bounded.** `confidence_raw` is still a heuristic; calibrated `confidence` comes from a lookup table fit on 59 synthetic deterministic fixtures (633 labeled returned rows) with 15 deliberately strong-distractor queries, not live-web labels. The table plateaus at 0.754, labels are thresholded (high ≥0.75, medium ≥0.50, low below), and out-of-fold label ordering is noisy. Recalibrate on live labeled data before treating probabilities as real-world correctness rates; see [bench/CALIBRATION.md](bench/CALIBRATION.md).
- **No JavaScript/PDF extraction; page fetching has limits.** `--extract N` performs a basic HTML text strip (removes script/style/noscript/template/nav/footer/aside/form/svg/comments/tags, small entity set, whitespace collapse, 2000-byte text cap, 512 KiB page-body cap that truncates larger bodies, 1800 ms per-page timeout within the wall budget), prefers an `<article>`/`<main>` region of at least 200 bytes, rejects challenge/block interstitials as `CAPTCHA`/`BLOCKED`, and rejects NUL-containing/binary pages. It does not execute JavaScript, parse PDFs, follow pagination, summarize, or respect robots.txt; page failures increment `pages_failed`, and extraction hops use backend `"page"`/stage `"extract"`, outside the normal backend enum. Extracted page text is untrusted third-party content (prompt-injection hygiene is the caller's responsibility).
- **Cache and cookie-jar caveats.** Only successful JSON responses are cached (JSONL bypasses; failures are not cached). TTL is wall-clock from write, so results can be stale within TTL. The cache key includes lowercased query text, domain, backends, SearXNG URL, options, `TRIWEB_DDG_*_URL`/`TRIWEB_YOUTUBE_URL`/`TRIWEB_PROXY` values, the selected TLS profile, CAPTCHA mode and `TRIWEB_IMPERSONATE`/`TRIWEB_IMPERSONATE_PROFILE` values, but not `max_time_ms`, `captcha_timeout`, helper path, TTL, cache directory or ambient proxy env; query-case variants share an entry and replay the cached response's original query text/options. Cache hits replay the prior `stats.elapsed_ms`, metadata and hops, replacing only the unique stats marker so `stats.cached` becomes true without changing `page.cached` fields. Cache files and the six DDG cookie jars under `~/.cache/triweb` (or configured dir) are plain local files that may contain queries, results, extracted page text and session cookies; treat them as private local data. CAPTCHA-returned cookies/user-agent/tokens live only in process memory and are not written to the jars or cache; cache hits skip challenges/backends. Cookie jars persist regardless of cache TTL/`--no-cache`/JSONL and are deleted only on CAPTCHA/BLOCKED responses or manual removal; cookie attributes (`Domain`/`Path`/`Secure`/`Expires`) are ignored and names are merged case-sensitively (a later value for the same name replaces the earlier one). Directory creation is single-level (with `~/.cache` fallback); corruption/expiry is handled by falling back to a fresh query; there is no locking between concurrent writers.
- **Source-family mapping is a heuristic alias table.** Expanded aliases improve independence accuracy to 19/19 on the synthetic benchmark, but engine names are matched by lowercase substring (`google` also matches `google cse`, etc.; `ddg` and `youtube` are exact-only and `youtube` maps to the Google family 1), unknown engines hash into a synthetic family (100..799, collisions possible), and new/renamed engines can be misclassified. See [docs/LIMITATIONS.md](docs/LIMITATIONS.md) §10.4.
- **Security/transport.** SearXNG URLs are not scheme/host-validated and redirects (up to 5) are unrestricted (SSRF risk in untrusted setups); `--extract` fetches result URLs through the same transport and proxy, so extraction of untrusted search results can reach loopback/private endpoints reachable by libcurl. Hidden `TRIWEB_DDG_*_URL`, `TRIWEB_YOUTUBE_URL`, `TRIWEB_MWMBL_URL`, `TRIWEB_WIKIPEDIA_URL`, `TRIWEB_IMPERSONATE_LIB`/`TRIWEB_IMPERSONATE_DIR` and `TRIWEB_CAPTCHA_HELPER`/`TRIWEB_PYTHON` env hooks exist; `TRIWEB_HEALTH=0` disables health state. The CAPTCHA helper runs as a local subprocess through `/bin/sh -c` with shell-quoted helper/interpreter paths, receives page HTML/cookies on stdin and returns output; only point it at trusted helper code. `TRIWEB_PROXY` sets `CURLOPT_PROXY` for every request but libcurl honors ambient `NO_PROXY`/`no_proxy` (so loopback SearXNG is usually bypassed), and SearXNG's own upstream fetches are not proxied by triweb; ambient proxy env is inherited when `TRIWEB_PROXY` is unset; TLS verification remains enabled, with custom CA bundle support via `TRIWEB_CAINFO`/`CURL_CA_BUNDLE`/`SSL_CERT_FILE`; body caps truncate and preserve the partial prefix/status while header-cap overflow aborts as `BACKEND_UNAVAILABLE`; `canonical_url` is not JSON-escaped; snippets and extracted page text are untrusted.
- **Cold-start wall clock is borderline** on the noisy shared test host (historical v1.1 14.27 ms best; latest v1.1 raw medians 16.59–16.97 ms vs <=15 ms target; not re-run for v1.2–v1.5). The current v1.3 minimal-launcher offline memory benchmark reports 9.984–10.008 MB reported median RSS across `--top` 1..25 (v1.2 quick capture: 8.594–8.715 MB; historical live v1.1 17.4–18.9 MB used the older parent-inflated `ru_maxrss` method and is not directly comparable); v1.4/v1.5 have not been re-benchmarked.
- **Output/plugin differences.** JSONL is `meta` + `result` lines with no summary; `USAGE` and plugin-local errors have lean envelopes; error `retryable` flags are inconsistent (`BLOCKED`/`TIMEOUT`); plugin uses raw JSON Schema, validates only non-empty query (and graph-tool action/required positionals), clamps `max_time_ms`, `captcha_timeout_ms` and graph-tool numeric options, passes `extract`/`cache_ttl`/`no_cache`/`refresh_cache`/`tls_profile`/`captcha` without range validation beyond schema and CLI validation, does not expose `cache_dir`, can report `TRIWEB_OUTPUT_INVALID` on timeout, and schema character limit can exceed CLI byte limit. The `triweb_graph` tool caps responses to 25 nodes, 50 edges and 16 KiB (with `caps`/`output_truncated`; trims extra evidence and oversized arrays, and falls back to a bounded `OUTPUT_TRUNCATED` error).
- **SearXNG companion is optional and AGPL.** The pin falls back to the default branch if fetch fails; pip installs without a hash lock; `settings.yml` is only written if absent; health checks only probe `/healthz`; fixed default port/PID/log assumptions; custom `TRIWEB_DATA_DIR` is not auto-discovered by the binary; `make install` does not install the script.
- **Tested on Linux aarch64 only.** Building needs Goose on `PATH`; `make check`/`build`/`test` fail without it (a prebuilt binary can still run). Anti-bot measures are plain HTTP plus optional TLS impersonation and an optional local solver helper, not a stealth browser; CloakBrowser and CamoFox themselves were not executed/benchmarked.
- **OpenCode built-in websearch / `mcp-searxng` comparisons unavailable** in this environment; live `--backends all` multi-success triangulation was not captured; newly created repos may not be indexed upstream (searches report low confidence/`missing_terms` honestly). The offline advanced benchmark suite is loopback/self-test only; separate live captures exist for 2026-12-23 (single UTC day, public proxy egress) but no multi-day or broad-geography claim is made. Calibration uses synthetic fixtures.
- **Live capture anomalies.** In the 2026-12-23 live suite, two `--extract` page timeouts took 5162.5 ms and 5391.2 ms despite the 1800 ms per-page setting and the 5 s wall cap; two query invocations then exceeded 8 s. The local slow-page test and an immediate extract-only retest did not reproduce this; the cause was not isolated. The live longitudinal capture covers one UTC day (240 rows), not multiple days.
- **Headless graph memory (v1.6) is opt-in, local, heuristic and not a knowledge base guarantee.** Relation extraction uses a small English-oriented cue list and simple sentence/entity heuristics over untrusted titles/snippets/page text; it can miss relations, mis-split sentences, attach the wrong subject/object, or merge entities that merely share a normalized lowercase key (no entity resolution beyond exact normalized names and explicit `same_as` alias edges). Alias cues (`same_as`) are traversed but not canonicalized/merged into a single node. Confidence is source-host/source-family corroboration and a small contradiction ledger (reverse `acquired`; functional `ceo_of`/`born_in`/`located_in`), not truth; `contested`/`contradicted` edges remain visible. Graph JSONL under `<cache-dir>/graph/<space>/events.jsonl` stores queries, quotes, URLs and hosts in plaintext (mode 0600, directory permissions inherited from the cache dir), is not encrypted, has no cross-space access control, and `graph forget` deletes only that space's log (use `rm -rf` on the cache dir for all spaces/cache). Graph appends are locked per space via `flock` but reads/loads and compaction are not a multi-writer transaction; very large spaces are bounded by the 512 KiB append cap (compaction keeps the last 600 events), a 24-event per-query ingestion cap, and capped stored fields (80-byte entity names, 240-byte quotes, 420-byte URLs), and there is no index/query engine beyond linear scans. `connect` negative evidence is a TTL cache of one search's observed absence (not proof of non-existence), can be stale until TTL expiry, and is bypassed if the pair is later found in the graph; web fallback is bounded by the normal search budget and may fail/record no evidence. `query --graph on` bypasses the response cache by design. Graph output is not an LLM and never generates edges; extracted page/snippet text is untrusted input and should be treated accordingly. Automated `connect` fallback performs network requests when disconnected; review privacy/egress needs before using it on sensitive entity names.
- **Versioning/benchmark provenance.** Binary reports `triweb 1.6`; SearXNG search requests send `triweb/1.6`; page extraction sends browser profile 0 headers; committed `bench/results/live_reliability.json` remains the 2026-12-23 v1.2 capture (not re-run for v1.3–v1.6), while `bench/results/bench.json` remains a v1.1 capture; `bench/results/advanced_bench.json` and `bench/calibration.json` are v1.2 offline captures; v1.3 has a two-probe live capture (`bench/results/v13_live_probe.json`, binary SHA-256 recorded) and an offline quick check capture (`bench/results/v13_offline_checks.json`); v1.6 adds a deterministic loopback graph-vs-flat capture (`bench/results/graph_bench.json`, binary SHA-256 recorded); no v1.4 or v1.5 benchmark/live capture files are committed (v1.4/v1.5 had only ad-hoc live spot checks), and there is still no committed v1.5/v1.6 live capture or real-internet CAPTCHA-solver study. Live longitudinal/suite/geo results record timestamps and binary metadata where applicable. The old v1.0 raw snapshot is only in git history. Benchmark latencies vary on this noisy host.

---

## Prior art and scope

A full Phase 0 survey is in [docs/REPORT.md](docs/REPORT.md). In short:

- **SearXNG** already aggregates multiple engines and returns a merged result list with engine fields. It does not produce `triweb`'s per-result grounding/confidence/corroboration/missing-terms contract, canonical URL clustering with publisher diversity, explicit hop/error ledger, or typed OpenCode tool.
- **mcp-searxng** wraps SearXNG over MCP; it is a different interface and does not implement this fusion/confidence contract in Goose.
- **OpenCode websearch providers** are cloud/API-key-backed (Exa, Firecrawl, OpenCode Web Search, Parallel, Tavily, TinyFish); `triweb` is keyless and adds independent evidence fusion.
- **`hec-ovi/websearch-skill`** is the closest conceptual fusion prior art found: it performs de-correlated weighted Reciprocal Rank Fusion over `ddgs` + SearXNG results with provenance. `triweb` does not claim to invent RRF, source-family de-correlation or provenance. Its narrower novelty claim is the specific combination of Goose-native implementation, canonical URL clustering + query-term grounding + corroboration-based confidence + missing-term reporting + per-hop typed error ledger + strict wall-budget retry/cascade + first-class typed OpenCode tool with `triweb.result.v1` contract.
- **`ddgs` / DuckDuckGo scraping libraries** cover keyless engine access; **CloakBrowser** (`CloakHQ/cloakbrowser`) was consulted as the anti-bot reference for v1.1, **CamoFox** (`redf0x1/camofox-browser`) as a v1.3 reference for persistent per-profile cookie jars and direct-site (`@youtube_search`) fallback, **Wigolo** (`KnockOutEZ/wigolo`) as a v1.4 reference for DDG Lite warmup+POST sessions, Mwmbl/Wikipedia parsing, challenge classification and browser-like extraction, and **PyPasser** (`xHossein/PyPasser`) as the main v1.5 reference for automatic CAPTCHA/challenge solving (MIT-licensed ArvanCloud decoder adapted into the helper, optional Python dispatch to PyPasser solvers) alongside optional **libcurl-impersonate** (`lwthiker/curl-impersonate`) shared libraries for TLS/HTTP2 fingerprint alignment. Concepts adapted to plain HTTP: coherent browser fingerprint profiles, persistent per-profile session cookies, consistent Origin/Referer, warmup/POST form sessions, block/challenge classification, persistent health cooldown, bounded retry backoff, browser-like extraction headers, optional proxy support, optional TLS impersonation and optional local CAPTCHA-helper replay. None of CloakBrowser (source-patched Chromium, license key, ~200 MB binary, humanization), CamoFox (browser runtime/macros) or Wigolo (search/retrieval runtime) is **embedded or executed**; `triweb` remains a ~0.44 MiB stripped keyless binary with typed retries, with optional separately loaded/installed impersonation libraries and CAPTCHA companion.

No claim is made that the general ideas of RRF, evidence fusion, extraction, caching, calibration, keyless search, knowledge graphs or evidence graphs are new. v1.6 HGC is not a graph database (no Neo4j/SQLite/server), headless-browser crawler or LLM-extracted knowledge graph; its narrower contribution is a browserless/daemonless, proof-carrying, exact-quote memory embedded in the same keyless search binary and OpenCode tools, with TTL negative evidence and local-first `connect` planning. The novelty gate is met by the non-pass-through fusion/confidence mechanism, the distinct typed output contracts (`triweb.result.v1` + `triweb.graph.v1`), and the typed OpenCode embeddings together.

---

## Project structure

```
.
├── LICENSE
├── licenses/
│   ├── Apache-2.0.txt         # Goose runtime license text
│   ├── curl-LICENSE.txt       # libcurl notice
│   ├── PyPasser-LICENSE.txt   # PyPasser MIT notice (adapted ArvanCloud decoder)
│   ├── libcurl-impersonate-LICENSE.txt # upstream MIT notice
│   └── README.md
├── Makefile
├── README.md
├── THIRD_PARTY_NOTICES.md
├── net.c                      # 801-line libcurl/libcurl-impersonate dlopen + helper process + locked graph-append shim
├── triweb.goose               # Goose core (CLI, parsing, ranking, extraction, cache, calibration, HGC graph, output)
├── triweb.build               # Goose sidecar: c_sources/net.c, output triweb
├── triweb_captcha.py          # optional local CAPTCHA helper (built-in ArvanCloud; optional PyPasser/browser solvers)
├── opencode-plugin/
│   └── index.ts               # OpenCode V2 typed plugin (triweb.search + triweb.graph)
├── scripts/
│   ├── searxng.sh             # optional user-space SearXNG companion setup
│   └── install-curl-impersonate.sh # optional user-space libcurl-impersonate download
├── tests/
│   ├── mock_server.py         # deterministic SearXNG/DDG/YouTube/Mwmbl/Wikipedia mock server
│   └── run_tests.py           # 50-test correctness suite (incl. v1.6 HGC)
├── bench/
│   ├── run_bench.py           # cold start, RSS, binary/source sizes
│   ├── live_reliability.py    # 20 live queries vs direct curl SearXNG
│   ├── live_v13_probe.py      # opt-in v1.3 YouTube + cookie-jar live probe
│   ├── bench_suite.py         # six offline advanced benchmark sections
│   ├── bench_mock.py          # deterministic mock/fault/proxy fixtures
│   ├── longitudinal_bench.py  # resumable longitudinal runner/self-test
│   ├── geo_bench.py           # region/proxy runner/self-test
│   ├── run_advanced.sh        # wrapper around bench_suite.py
│   ├── queries_120.json       # 120 categorized benchmark queries
│   ├── independence_labels.json # external source-family labels
│   ├── regions.template.json  # placeholder region/proxy config
│   ├── calibrate.py           # confidence calibration fit/evaluation
│   ├── calibration_dataset.json # 59 synthetic known-answer fixtures
│   ├── calibration.json       # generated calibration metrics/table
│   ├── CALIBRATION.md         # calibration methodology and limitations
│   ├── ADVANCED_BENCHMARKS.md # advanced suite methodology/results
│   ├── graph_bench.py         # v1.6 deterministic graph-memory vs flat-search benchmark
│   └── results/
│       ├── bench.json
│       ├── live_reliability.json
│       ├── advanced_bench.json
│       ├── v13_live_probe.json
│       ├── v13_offline_checks.json
│       └── graph_bench.json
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
make uninstall              # removes binary, plugin, helper and ~/.local/share/doc/triweb notices
rm -rf ~/.local/share/triweb   # optional: remove helper, tls libs, companion checkout/deps/settings/logs
```

If you installed the plugin into a project `.opencode/plugins/triweb.ts`, remove that file only. Also remove `~/.local/share/doc/triweb` if installed outside `make uninstall`. No system-wide paths are modified by build, install, tests, or uninstall.

---

## License and third-party notices

- Project code: **MIT** — see [LICENSE](LICENSE). Copyright (c) 2026 ItsMebun.
- Third-party components and services (Goose, libcurl, optional libcurl-impersonate, SearXNG, optional PyPasser/Patchright/Playwright, DuckDuckGo/YouTube endpoints, OpenCode, CloakBrowser/CamoFox/Wigolo references): see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- **Full license review:** [docs/LICENSE_REVIEW.md](docs/LICENSE_REVIEW.md) — component-by-component audit, obligations, redistribution checklist and scope limitations (not legal advice).
- Attribution texts: [`licenses/Apache-2.0.txt`](licenses/Apache-2.0.txt) (Goose runtime), [`licenses/curl-LICENSE.txt`](licenses/curl-LICENSE.txt) (libcurl notice), [`licenses/PyPasser-LICENSE.txt`](licenses/PyPasser-LICENSE.txt) (MIT notice for the adapted ArvanCloud decoder), and [`licenses/libcurl-impersonate-LICENSE.txt`](licenses/libcurl-impersonate-LICENSE.txt) (upstream MIT notice); `make install` copies `LICENSE`, `THIRD_PARTY_NOTICES.md` and `licenses/` to `~/.local/share/doc/triweb`.
- v1.6 HGC adds no third-party dependencies, SQLite, graph database, browser runtime or LLM service; graph storage is plain JSONL written by original MIT code in `triweb.goose`/`net.c`. SearXNG is AGPL-3.0-or-later and is not bundled into the `triweb` binary; the optional companion script installs it under your home directory. If you redistribute a SearXNG checkout or expose a modified version over a network, comply with AGPL-3.0-or-later.
- Captured third-party search snippets in docs remain the property of their sources and are not relicensed under MIT.
