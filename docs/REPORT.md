# triweb — Keyless, Provenance-Aware Triangulated Web Search in Goose

**Deliverable:** native Goose tool `triweb` (binary reports `triweb 1.2`) + 273-line C transport shim + typed OpenCode V2 tool + optional self-hosted SearXNG companion
**Date:** 2026-12-23 (v1.2 additions; v1.0/v1.1 history retained)
**Source tree:** repository root (this report is `docs/REPORT.md`)
**Installed artifacts:** `~/.local/bin/triweb`, `~/.config/opencode/plugins/triweb.ts`, optional companion data under `~/.local/share/triweb`, optional cache under `~/.cache/triweb`
**Toolchain tested:** Goose v2026.6, OpenCode v2.6.6, gcc 13.3.0, Python 3.12.3, curl 8.5.0, Linux aarch64 (glibc, Android/proot sandbox)
**Verdict:** **SHIP** — correctness 31/31; v1.2 offline advanced benchmarks 19/19 independence and 8.59–8.72 MB memory; confidence calibrated on a synthetic deterministic dataset (not a live-web calibration claim); historical v1.1 live reliability 20/20 vs 19/20 for the closest keyless baseline, live median overhead -7.4% (ratio 0.926; earlier v1.0 run +6.0%), resource budgets met except cold-start wall-clock which is borderline on the noisy shared host and reported honestly.

---

## 1. Executive summary

`triweb` is a keyless, no-API-key web search tool that fuses evidence from independent backends (optional self-hosted SearXNG, DuckDuckGo HTML with `vqd`, DuckDuckGo Lite). It canonicalizes and clusters duplicate URLs, scores results with query-term grounding, distinct-source corroboration, RRF-style rank signal, freshness and source prior, and emits explicit confidence (raw heuristic + calibrated), missing terms, per-result provenance and a per-hop error/ledger. v1.2 adds optional full-page text extraction (`--extract`), persistent JSON search cache, expanded source-family aliases and calibrated confidence.

All logic except byte transport is written in Goose (`triweb.goose`, 487 physical lines / 351 non-comment lines / 363 non-blank lines, within the 1500-line cap; lines are densely packed with multiple statements). The only C is `net.c` (273 lines, 226 non-comment; within the 300-line cap): it `dlopen`s `libcurl.so.4` because libcurl development headers are unavailable in this environment, performs one HTTP(S) request with timeout/byte cap and optional `TRIWEB_PROXY` proxy, and returns raw body/headers/status. It contains no parsing, ranking, fusion, URL handling, extraction, caching or retry policy; it only maps libcurl transport failures to numeric transport codes and validates/clamps URL/byte/timeout limits. Semantic typed backend error mapping is in Goose. Known limitations are audited in [`LIMITATIONS.md`](LIMITATIONS.md); calibration methodology and limits are in [`../bench/CALIBRATION.md`](../bench/CALIBRATION.md).

**v1.1 anti-bot/session hardening (CloakBrowser-informed):** after v1.0 was shipped, the transport was improved using [CloakBrowser](https://github.com/CloakHQ/cloakbrowser) as the reference for anti-bot design principles: per-query seeded coherent browser profiles (Chrome 159 / Firefox 147 / Safari 26) that rotate on retry, `vqd` `Set-Cookie` capture forwarded to the DDG HTML POST (cleared per retry), correct `html.duckduckgo.com` Origin/Referer, HTTP-200 block/challenge page detection to `BLOCKED`, and optional `TRIWEB_PROXY` support in `net.c`. No CloakBrowser code, Chromium binary, license key, CAPTCHA solver or behavioral humanization was added; those would break the keyless/size/budget constraints. See section 3.2a.

**v1.2 feature additions (2026-12-23):** optional page extraction with basic HTML text stripping (`--extract N`, 0..25, `result.page`, `page`/`extract` hops), persistent search cache for successful JSON (`--cache-ttl`, `--no-cache`, `--refresh-cache`, `--cache-dir`, default 300 s), expanded engine-family aliases and per-backend+family evidence dedup (19/19 independence benchmark cases), and calibrated `confidence` from a 9-knot piecewise-linear isotonic table fit on the synthetic local calibration dataset (`confidence_raw` retained). See section 12 for details and caveats; the table is **not** a broad live-web calibration.

Measured results:

- **Correctness:** **31/31** deterministic tests pass against a mock SearXNG/DDG server, including 12 known-answer queries (two non-ASCII), every typed error, malformed bodies, 202/403/429/500, HTTP-200 Cloudflare-style block pages -> `BLOCKED`, a 6-second slow backend under the 5-second hard cap, retries with header-profile rotation, vqd session-cookie forwarding and Origin/Referer consistency, optional `TRIWEB_PROXY` transport path, cascade exhaustion, cross-backend triangulation, domain boundary, publisher diversity cap, JSONL, CLI validation, plus v1.2 coverage for extraction (text/truncation/failure/hops), cache (hit/no-cache/refresh/expiry and cache replay with `--extract` flipping only `stats.cached`), source-family aliases/syndication dedup, and calibrated confidence/lookup thresholds.
- **Live reliability (20 queries, v1.2 on 2026-12-23):** `triweb auto` **20/20 (100.0%)** vs direct SearXNG JSON via `curl` **20/20 (100.0%)**; zero rate-limit/block/CAPTCHA/timeout hops in both. Historical v1.1 (2026-12-22) was 20/20 vs 19/20 (the baseline miss `東京 天気` was recovered by triweb via DDG HTML at 3221.4 ms); v1.0 was 18/20 vs 18/20. Upstream behavior varies between runs.
- **Live latency/overhead (v1.2, 2026-12-23):** median wall **1378.9 ms** (`triweb auto`) vs **1579.3 ms** (`curl` SearXNG), ratio **0.873** (-200.4 ms, 12.7% faster median; p95 3231.9 vs 2644.2 ms). Historical v1.1: 1068.3 vs 1153.5 ms, ratio 0.926; v1.0: 2212.0 vs 2086.4 ms, ratio 1.060 / +6.0%.
- **Live longitudinal (single UTC day, 2026-12-23):** 240 queries (two 120-query batches) against local SearXNG `auto`, combined **232/240 ok (96.7%)**; batch 1 112/120 with `CAPTCHA: 7`/`TIMEOUT: 1`, batch 2 after enabling extra SearXNG engines 120/120. Wall p50 1600.37 ms, p95 3203.52 ms, p99 5028.00 ms. **Days observed: 1** (`multi_day_observed: false`).
- **Live concurrency/memory/fault/extraction suite (2026-12-23):** concurrency 0 errors at levels 1–8 and 3 `TIMEOUT` errors at level 16; live memory RSS medians 8.615–8.735 MB across `--top` 1..25 (minimal launcher); injected unavailable-SearXNG fallback 9/10 ok; live `--extract 2` full-suite capture had 5 pages ok / 5 timed out including two page timeouts (5162.5/5391.2 ms) that exceeded the intended 5 s wall cap (not reproduced in the local test or immediate extract-only retest 5/5 queries ok, 8 pages ok / 2 timeouts).
- **v1.2 offline benchmarks (quick run, 2026-12-23):** independence **19/19 (100%)**; fault injection 15/15 expectations and 12/12 recoveries; memory 8.594–8.715 MB reported median RSS across `--top` 1..25 (8.684 MB at `--top 1`, 8.715 MB at `--top 25`) via minimal `python3 -S` launcher (longitudinal/geo/concurrency also captured offline); see [`../bench/ADVANCED_BENCHMARKS.md`](../bench/ADVANCED_BENCHMARKS.md). Separate live captures are reported above and in that document; single-day and public-proxy observations are not generalized to multi-day or broad geography.
- **v1.2 synthetic calibration:** raw Brier 0.3237 / ECE 0.35239; embedded lookup table in-sample Brier 0.16473 / ECE 0.0089; grouped 5-fold OOF Brier 0.17031 / ECE 0.05652; Platt OOF Brier 0.20053 / ECE 0.11986. Dataset: 59 synthetic queries, 218 fixture results, 633 labeled returned rows, base rate 0.3239, 15 strong-distractor queries. Not live-web validated; table plateaus at 0.754.
- **Resources:** stripped copy **264,624 bytes** (~0.25 MiB ≤5 MB; installed unstripped build 295,104 bytes, ~0.28 MiB); v1.2 offline memory benchmark **8.594–8.715 MB** reported median (`ru_maxrss`, minimal launcher); historical v1.1 live RSS **18.93 MB** (17.42–18.93 MB across runs) used the older parent-inflated `wait4` method and is retained as history; runtime dependencies `libm.so.6` and `libc.so.6`, with `libcurl.so.4` loaded via `dlopen`.
- **Cold start (no network, historical v1.1; not re-run for v1.2):** historical best 120-run batch median **14.27 ms** (from development history, not in the committed raw JSON); committed latest interleaved 150-run batch medians **16.59 ms** unstripped / **16.97 ms** stripped (CPU 5.32 ms; `/bin/true` 11.72 ms). Earlier report mentions of 17.20 ms are historical. This is **borderline** against the ≤15 ms median target on this noisy shared sandbox and is reported as a limitation rather than hidden.
- **OpenCode embedding:** plugin loads (`triweb local`), registers typed tool `tools.triweb.search` with schema `triweb.result.v1`, and was invoked live after reload in v1.1. The v1.2 plugin source adds `extract`, `cache_ttl`, `no_cache` and `refresh_cache` fields; the v1.2 plugin was not live-reloaded/invoked during this documentation pass. The built-in OpenCode `websearch` provider was unavailable in this environment (`ServiceUnavailableError`), and `mcp-searxng`/`npx` are not installed; those two comparisons are explicitly untested.

---

## 2. Phase 0 — Prior art and novelty

### 2.1 Existing tools and capabilities

| Existing tool / project | Mechanism | What it does not provide for this problem |
| --- | --- | --- |
| [SearXNG](https://github.com/searxng/searxng) | Self-hosted metasearch aggregator with optional JSON output | Merged result list, not a typed confidence/grounding/corroboration contract; no per-result missing-term report, canonical URL family clustering with publisher diversity cap, unless the caller adds it; no typed OpenCode tool; trivial usage is a pass-through (`curl` + print JSON). |
| `mcp-searxng` | MCP server wrapping SearXNG | Different integration (MCP), not a Goose-native binary or typed OpenCode namespace tool; pass-through of SearXNG results. Not installed in this environment, so untested here. |
| OpenCode built-in `websearch` | Host tool backed by configured provider; provider catalog lists Exa, Firecrawl, OpenCode Web Search, Parallel, Tavily, TinyFish | API-key/cloud-provider-backed rather than keyless; different interface and output contract; in this environment the configured `opencode` provider returned `ServiceUnavailableError: Web search request failed: opencode` when called via `/api/websearch`, so no benchmark was possible. |
| `ddgs` / DuckDuckGo scraping libraries | Query DuckDuckGo and other engines from Python/library code | Keyless engine access and multi-engine querying exist as prior art; not a native Goose binary with typed output contract and OpenCode tool embedding. |
| `hec-ovi/websearch-skill` | De-correlated weighted Reciprocal Rank Fusion over `ddgs` + SearXNG results with provenance | **Closest conceptual fusion prior art.** Already performs de-correlated RRF across keyless sources with provenance. `triweb` does not claim to invent RRF, source-family de-correlation or provenance. It differs in the specific Goose implementation, canonical URL clustering + grounding/corroboration confidence + missing terms + per-hop typed error ledger + strict wall budget + typed OpenCode embedding and `triweb.result.v1` interface. |
| [CloakBrowser](https://github.com/CloakHQ/cloakbrowser) | Source-patched stealth Chromium (108 C++ fingerprint patches, humanize, persistent profiles, proxy/geoip reference; license key, ~200 MB binary) | Consulted as the anti-bot reference for v1.1. Adapted principles to plain HTTP: coherent browser fingerprint profiles, per-query session-cookie continuity, consistent Origin/Referer, block-page detection and optional proxy. Not embedded or executed; no browser runtime, license key, CAPTCHA solver or humanization. |
| Direct `curl` to SearXNG JSON | Trivial keyless baseline (`curl -sS -m 5 '.../search?...&format=json'`) | No ranking beyond backend order, no canonical clustering, no confidence/provenance contract, no fallback cascade, no typed errors/ledger. Used as the closest keyless latency/reliability baseline. |

### 2.2 Three-part uniqueness gate

| Gate | Requirement | How `triweb` meets it | Honest boundary |
| --- | --- | --- | --- |
| **Novel mechanism** (not pass-through) | Must not reduce to “call SearXNG, print JSON” | Goose layer parses three backend formats, canonicalizes tracking/redirects, clusters duplicate URLs, merges per-engine evidence into source families, computes RRF rank signal + weighted term grounding + title coverage + corroboration + freshness/host-source prior + anchor penalty, retains raw heuristic confidence and derives calibrated confidence labels via an embedded lookup table (synthetic dataset calibration, not live-web validated), enforces publisher diversity, aggregates typed errors with priority, logs every hop, and optionally extracts page text and caches successful JSON. | RRF, evidence fusion, provenance and source de-correlation have prior art (notably `hec-ovi/websearch-skill`); extraction/caching/calibration are standard techniques. Novelty is the specific combination and implementation, not the invention of those primitives. |
| **Novel interface / output contract** | Distinct typed input and output contract | CLI + `triweb.result.v1` schema: query/options input (now including extract/cache options); results with score, confidence, confidence_raw, confidence_label, corroborated, coverage, grounding, missing_terms, source_families, provenance.evidence, components, optional page; query-level triangulation; hops ledger; stats with cache/extraction counters; JSON/JSONL; typed error codes `RATE_LIMITED`, `BLOCKED`, `CAPTCHA`, `TIMEOUT`, `NO_RESULTS`, `BACKEND_UNAVAILABLE`, `USAGE`. | JSON search APIs exist; the specific evidence/confidence/ledger contract and semantics are this project's design. |
| **Novel embedding** | Registered OpenCode typed tool, not shell wrapper/MCP shell-out | OpenCode V2 plugin (`Plugin.define`, `ctx.tool.transform`) registers namespace `triweb`, tool `search` with raw JSON Schema-typed input and typed JSON return; never shadows native `websearch`; description states when to use/not use. | The plugin process invokes the compiled native binary once per call (typed adapter around a native tool, not a persistent daemon); the binary is not a shell script or MCP server. |

**Verdict on uniqueness gate:** PASS with the prior-art caveat stated above. The design does not reduce to “call SearXNG, print JSON”; it adds measurable ranking, evidence fusion, confidence and error-contract behavior (verified by 31 tests, including cross-backend triangulation, cascade paths, extraction, cache, family aliases and calibration contract) and is embedded as a typed OpenCode tool.

---

## 3. Phase 1 — Architecture

### 3.1 Two-layer design

1. **Goose core (`triweb.goose`)** — CLI parsing and validation, query analysis, backend request construction, response parsing/normalization, URL canonicalization, clustering, scoring/confidence, diversity selection, triangulation/hop ledger, JSON/JSONL output, retry/fallback/error mapping. All data structures and strings are Goose `u8`/structs; `json::parse` handles SearXNG JSON; `clock_ns()` provides deadlines; `env`/`read_file` resolve SearXNG discovery.
2. **Transport shim (`net.c`)** — 273 lines. Declares only the stable libcurl ABI constants/types locally, loads `libcurl.so.4` (fallback `libcurl-gnutls.so.4`) with `dlopen`/`dlsym`, sends one GET/POST with `CURLOPT_TIMEOUT_MS`, connect timeout, redirect limit, TLS verification, header/body byte caps, optional `TRIWEB_PROXY` -> `CURLOPT_PROXY`, and returns raw body, raw headers, HTTP status, and transport error codes. It performs no parsing/ranking/fusion/retry/semantic-error mapping; libcurl-to-transport-code classification and limit checks are its only error handling. It links only libc (and uses libdl symbols resolved through glibc); the final binary's only `DT_NEEDED` entries are `libm.so.6` and `libc.so.6`.

`triweb.build`:

```
c_sources = ["net.c"];
output = "triweb";
```

### 3.2 Backend pipeline and fallback

- **SearXNG:** `GET {base}/search?q=...&format=json&language=en&safesearch=0[&time_range=...]`; JSON parse; each result's `engines` array contributes one evidence record per engine (or `engine` fallback); `publishedDate` parsed to year. Per-request timeout 3400 ms. URL discovery: `--searxng-url` > `SEARXNG_URL` > `TRIWEB_SEARXNG_URL` > `$HOME/.local/share/triweb/searxng.url` > absent.
- **DuckDuckGo HTML:** GET `https://duckduckgo.com/?q=...&ia=web` to extract `vqd`, then POST `https://html.duckduckgo.com/html/` with form `q`, `vqd`, `kl=us-en`, optional `df`; parse result links/snippets, unwrap `uddg` redirects and decode entities/tracking params. Per-request timeout 2200 ms (vqd and HTML each).
- **DuckDuckGo Lite:** GET `https://lite.duckduckgo.com/lite/?q=...&kl=us-en[&df=...]`; parse Lite table results. Per-request timeout 1800 ms.
- **Cascade (`--backends auto`, default):** `searxng -> ddg_html -> ddg_lite`, stopping at the first backend returning `E_OK`; if SearXNG is not configured its hop is logged as skipped and the cascade moves on.
- **Fan-out (`--backends all` or explicit list):** query every listed backend, merge evidence, cluster/score once.
### 3.2a Transport/session hardening (v1.1, CloakBrowser-informed)

- **Coherent seeded browser profiles:** `profile = (attempt - 1 + (qhash % 3)) % 3` selects one of three coherent profiles per query/attempt: Linux Chrome 159 (`Sec-CH-UA*` present), Windows Firefox 147, macOS Safari 26. The same profile is used for the `vqd` GET and HTML POST, and rotates on retry. This avoids always presenting the same fingerprint while keeping headers internally consistent.
- **vqd cookie continuity:** response headers are scanned for `Set-Cookie:`; the first `name=value` pair is appended to a per-query cookie jar and sent as `Cookie:` on the HTML POST. The jar is cleared at the start of each `run_ddg_html` attempt so stale challenge cookies are not reused.
- **Consistent Origin/Referer:** HTML POST sends `Origin: https://html.duckduckgo.com` and `Referer: https://html.duckduckgo.com/` (matching the endpoint target rather than `duckduckgo.com`).
- **HTTP-200 block detection:** when no results parse, Cloudflare-style markers (`Attention Required`, `you have been blocked`, `request blocked`, `cf-error-details`) map to `BLOCKED` in both DDG HTML and DDG Lite parsers.
- **Optional proxy:** `TRIWEB_PROXY` is read by `net.c` and passed to `CURLOPT_PROXY`; libcurl still honors ambient `NO_PROXY`/`no_proxy` (so loopback SearXNG is typically bypassed), and SearXNG's upstream engine fetches use the SearXNG host's region rather than triweb's proxy. When unset libcurl's normal proxy environment behavior applies. The invalid-proxy failure path is fixture-tested; live testing used public free HTTP proxies (see the geographic live capture) and no authenticated/residential proxy was tested.
- **Scope:** CloakBrowser's source-level C++ patches, humanized mouse/keyboard/scroll behavior, license-key binary and ~200 MB download are intentionally not used. `triweb` remains a keyless short-lived CLI with a 5 s budget and typed challenge errors.

- **Retries:** `attempts = retries + 1` (default retries=1 -> 2 attempts) per backend; retry only `CAPTCHA`, `BLOCKED`, `RATE_LIMITED`, `BACKEND_UNAVAILABLE`; retry requires >=250 ms remaining; DDG header profiles rotate by attempt (SearXNG uses a static UA; DDG Lite is attempt-based rather than query-hash seeded). Retries have no backoff/`Retry-After` and silently stop under 250 ms without a skipped-retry hop. `TIMEOUT` and `NO_RESULTS` return immediately so the outer cascade can try the next backend. `SearXNG` invalid/404 responses map to `BACKEND_UNAVAILABLE` and retry; 404 mapping is not separately fixture-tested.
- **Hard wall cap:** CLI validates `--max-time` to 100..5000 ms (out-of-range -> `USAGE`; plugin clamps), default 5000; deadline = start + (`max_ms - safety`) where `safety = min(80 ms, max_ms/10)`; every request timeout is clamped to remaining budget and requests with <=25 ms remaining fail immediately with `TIMEOUT`. The deadline covers network requests/between-backend checks, not post-response parsing/scoring/output; low budgets can exceed by fixed overhead and `stats.elapsed_ms` is captured before serialization. Per-request caps are hardcoded (SearXNG 3400 ms, DDG vqd/HTML 2200 ms, Lite 1800 ms). Tests assert <=5 s wall even when a backend sleeps 6 s.
- **Aggregation priority on exhausted cascade:** `CAPTCHA > RATE_LIMITED > BLOCKED > TIMEOUT > BACKEND_UNAVAILABLE > NO_RESULTS`.

### 3.3 Scoring and confidence

For each canonical URL cluster:

```
rank_sig  = clamp(61 * sum_family 1/(60 + best_rank_family), 0, 1)
grounding = 0.65 * coverage + 0.35 * title_coverage
            # anchor terms weight 1.6; title hit 1.0; snippet-only 0.85
corr      = 0                                              if n_family <= 1
            clamp(1 - 1/(2*(n_family - 1)), 0, 1)          otherwise
fresh     = freshness component (0.45 baseline; boosted by recent year)
sprior    = host/source prior in [0,1]  (hostname pattern heuristic, not engine family)
anchor_penalty = 0.08 if anchor term missing else 0
score     = clamp(0.48*rank_sig + 0.30*grounding + 0.14*corr
                  + fw*fresh + pw*sprior - anchor_penalty, 0, 1)
```

| Mode | `fw` (freshness) | `pw` (source prior) |
| --- | --- | --- |
| `balanced` (default) | 0.04 | 0.04 |
| `primary` | 0.02 | 0.10 |
| `recent` | 0.14 | 0.02 |

```
confidence_raw = clamp(0.40*grounding + 0.25*corr + 0.20*rank_sig
                       + 0.15*(0.25 if anchor_missing else 1.0), 0, 1)
confidence     = piecewise_linear_lookup(confidence_raw)   # v1.2 embedded table
label: high >= 0.75, medium >= 0.50, otherwise low         # on calibrated confidence
```

The embedded lookup table is fit on the synthetic local calibration dataset
(`bench/calibration_dataset.json`, 59 queries / 633 labeled returned rows) and
is documented with all metrics and limitations in
[`../bench/CALIBRATION.md`](../bench/CALIBRATION.md). It is not a claim about
broad live-web calibration; raw heuristic confidence remains available as
`confidence_raw` and `components.confidence_raw`.

Canonicalization removes fragments, tracking params (`utm_*`, etc.), `www.`, trailing slash on non-root paths, default ports, decodes DDG `uddg` wrappers, normalizes scheme/host case, and trims GitHub `/tree/master`/`/tree/main` suffixes (observed to improve real clustering). Canonical keys ignore scheme and force `https://` in `provenance.canonical_url`; IPv6/IDN hosts are dropped; some edge canonicalization details are documented in [`LIMITATIONS.md`](LIMITATIONS.md). Publisher diversity limits selection to at most 2 results per exact host; skipped count is reported in `triangulation.diversity_skipped`.

Engine families (v1.2 expanded) map familiar engines to integer families: DuckDuckGo/`ddg`=0, Google/Google CSE/Startpage=1, Bing/Yahoo/Ecosia/Qwant=2, Brave=3, Mojeek=4, Wikimedia/Wikipedia/Wikidata=5, Marginalia=7, Yandex=8, Baidu=9, Seznam=10, Naver=11, Presearch=12, Kagi=13, Stract=14, smallweb (Wiby/Mwmbl)=15, unknown hash into 100..799. Evidence is deduplicated per `(cluster, backend, family)` so two engines from the same family do not count as independent corroboration; family labels are included in output. The mapping is an alias/substring heuristic (see [`LIMITATIONS.md`](LIMITATIONS.md)).

### 3.4 Input/output contract

- Inputs: query text 1..512 bytes (non-ASCII verbatim), `top` 1..25 default 8, optional `domain` (subdomain boundary match), `freshness` (`any|day|week|month|year`), `mode` (`balanced|primary|recent`), `backends` (`auto|all|...`), `searxng_url`, `retries` 0..3, `max_time_ms` 100..5000, `extract` 0..25 (env `TRIWEB_EXTRACT`), `cache_ttl` 0..86400 default 300 (env `TRIWEB_CACHE_TTL`), `no_cache`, `refresh_cache`, `cache_dir` (env `TRIWEB_CACHE_DIR`), `--format json|jsonl`.
- Output: `triweb.result.v1` JSON (or JSONL `meta` + `result` lines, no summary line) containing results with title, url, snippet, engine(s), backends, source families, score, calibrated `confidence`, `confidence_raw`, label, corroborated, coverage, grounding, missing_terms, provenance evidence, components (including `confidence_raw`), optional `page` object, plus triangulation, hops, stats (`cached`, `cache_ttl`, `extract_requested`, `pages_ok`, `pages_failed`, elapsed/returned/candidate counts). Cache hits replay the cached JSON and prior `stats.elapsed_ms`, flipping only `stats.cached` to `true` via the unique `"cached":false,"cache_ttl"` stats marker (so `page.cached` fields remain unchanged, including with `--extract`). Extraction hops use backend `page`, stage `extract`. Backend errors are typed JSON `ok:false` with `error.code`, `message`, `retryable`; `USAGE` errors are leaner (no retryable/query/hops/stats).

---

## 4. Phase 2 — Goose feasibility findings

Verified against Goose v2026.6 and its docs/reference before and during implementation:

| Question | Answer / evidence |
| --- | --- |
| Can Goose declare an `extern fn` with byte slices and output params? | Yes: `extern fn triweb_net_http(method: const u8[:], url: const u8[:], headers: const u8[:], body: const u8[:], timeout_ms: i64, max_bytes: i64, follow: i32, resp: u8[>..]&, resp_headers: u8[>..]&, status_out: i32&, transport_out: i32&, err: u8[>..]&) -> i32;` compiles and links with `c_sources` in the sidecar. |
| Can the C shim be built without curl headers? | Yes: `net.c` declares stable libcurl ABI constants and uses `dlopen`/`dlsym` on `libcurl.so.4`; only libc/libm are linked (`ldd`, `readelf -d`). |
| JSON parsing? | `import json; json::parse`, `json::Node`, `json::member`, `json::each`, `json::as_string`, `json::as_i64` work. Removing `format_flt` calls was tested to see if libm could be dropped; `json::parse` still references float helpers (`frexp/ldexp/fmod`), so libm remains required. |
| Time, env, file access? | `clock_ns()` drives wall deadline; `env(name, out)` and `read_file(path, out) -> bool` discover SearXNG URL file; `MIN`/`MAX` builtins and `.len`, `.push`, `.pop`, `.clear` on `u8[>..]` work. |
| Output formatting? | `format_flt` exists, but a small Goose `json_num` fixed-decimal formatter was added to remove one stdlib path and keep JSON decimals stable (e.g. `0.8520`) without improving libm dependency. |
| Multi-return / error handling? | Multiple returns like `let a, b = fn()` work; builder `.pop()`/`.clear()` used; local helper names avoid stdlib collisions (`is_ws_byte`, `bytes_ends_with`, `bytes_starts_with`). |
| `goose check` sufficiency? | `goose check`/build can miss type errors in uninstantiated branches until built/executed; core paths were exercised by the 31-test suite and live backend runs, but not every branch (see [`LIMITATIONS.md`](LIMITATIONS.md) §11). |
| Line/size budgets? | `triweb.goose` 487 physical lines / 351 non-comment / 363 non-blank; `net.c` 273 lines (226 non-comment); stripped copy 264,624 bytes (unstripped build 295,104 bytes); `goose build` succeeds with one benign warning about `v` copied on return. |
| Concurrency/daemon? | No Goose threads used; `triweb` is a short-lived CLI; a single query is sequential cascade/fan-out. Optional SearXNG companion is external and user-managed. |

---

## 5. Phase 3 — Milestones

### M0 — Transport proof (C shim + extern fn)

- `net.c` implemented as a 273-line transport-only wrapper (270 lines in v1.0; +3 lines for optional `TRIWEB_PROXY`); loaded `libcurl.so.4` via `dlopen` because no libcurl headers exist and `/lib/aarch64-linux-gnu/libcurl.so.4` is present.
- A temporary `net_probe` binary exercised the extern fn/FFI transport and was removed from the deliverable tree.
- Verified `ldd triweb`: only `libm.so.6`, `libc.so.6`; libcurl is not a link-time dependency. M0 completed before core ranking logic.

### M1 — DuckDuckGo HTML `vqd` baseline

- Implemented `vqd` GET extraction + POST HTML search, redirect unwrapping/entity cleanup, DDG Lite GET.
- Correctness was established against deterministic fixtures (vqd flow, 202/CAPTCHA retry, parse cleanup, malformed/empty handling) and live calls before the novelty fusion layer was added; current tests retain all baseline assertions. v1.1 adds mock assertions that the HTML POST carries the `vqd` session cookie and consistent `html.duckduckgo.com` Origin/Referer (the mock returns 403 otherwise).

### M2 — Novelty layer

- Implemented canonical URL clustering, source-family evidence merge, weighted grounding/title coverage with anchor weights, RRF rank signal, corroboration, freshness/source-prior modes, confidence/labels, publisher diversity cap, triangulation summary, and per-hop ledger.
- Deterministic tests cover cross-backend merging for the same canonical URL (families/backends combined) and retry/cascade error aggregation.

### M3 — Optional SearXNG companion

- `scripts/searxng.sh` implements `setup|start|ensure|stop|status|url`, pinned commit `3d7dbb6a3d56a70ee3126750a152168a9baca078`, shallow git checkout, pip `--target` dependencies, JSON-enabled local `settings.yml` (random secret, limiter false, 127.0.0.1:8888), pid/log/url files, directory mode 700.
- Fresh temp setup test on port 8899 completed with exit 0; production companion was installed under `~/.local/share/triweb` on port 8888, health and JSON search verified, and used for live tests.
- Real live SearXNG response captured (see section 7). Companion logs show upstream engine timeouts (wikidata, duckduckgo, google cse) that explain live latency variance.

---

## 6. Phase 4 — Tests, reliability and measurements

### 6.1 Deterministic correctness suite

Command: `python3 tests/run_tests.py` (build output `triweb` + `tests/mock_server.py`).

Result (v1.2, 2026-12-23): **31/31 tests passed.**

```
PASS 12 known-answer queries (title/url top result, JSON contract, cap)
PASS empty results => NO_RESULTS
PASS malformed body => BACKEND_UNAVAILABLE
PASS HTTP 202 human verification => CAPTCHA
PASS HTTP 403 => BLOCKED
PASS HTTP 429 => RATE_LIMITED
PASS HTTP 500 => BACKEND_UNAVAILABLE
PASS request timeout => TIMEOUT quickly
PASS hard wall cap <= 5s across slow backend chain
PASS missing SearXNG configuration => BACKEND_UNAVAILABLE (skipped hop)
PASS DDG HTML vqd flow + session cookie/Origin + redirect/entity/tracking cleanup
PASS DDG Lite flow
PASS DDG HTML 202, 200 CAPTCHA, 200 block, empty, malformed, vqd CAPTCHA and DDG Lite block
PASS cascade: no SearXNG -> DDG HTML
PASS cascade: SearXNG 429 -> DDG HTML succeeds
PASS cascade: SearXNG 429 -> DDG HTML 202 -> DDG Lite succeeds
PASS cascade exhausted => typed aggregate error (CAPTCHA priority)
PASS retry with header-profile rotation on DDG HTML 202 then 200
PASS retry on SearXNG 429 once then success
PASS triangulation across all backends merges families/backends for same canonical URL
PASS domain filter respects subdomain boundary
PASS publisher diversity cap (at most 2 per host)
PASS JSONL contract and --format alias
PASS freshness/mode options and score reweighting
PASS CLI validation returns typed USAGE JSON and exit 2
PASS TRIWEB_PROXY is honoured by the transport shim
PASS full-page extraction (--extract): text, truncation, failure, hops
PASS persistent search cache (hit, no-cache, refresh-cache, expiry)
PASS source-family independence aliases and syndication deduplication
PASS calibrated confidence matches embedded lookup table and label thresholds
PASS version and help do not require network
```

(Command outputs in this section are from the v1.2 run; earlier v1.1 runs had 27/27 before the four v1.2 feature tests were added.)

Notable assertions: non-ASCII queries `東京 天気` and `café résumé guide`; DDG redirect/tracking normalization; domain boundary; max two results per host; JSONL meta/result lines (no summary line); error priority; the slow mock sleeps 6 s while the tool returns within the 5 s wall cap. v1.2 assertions cover extracted text/truncation/`page.ok=false` failure/hop ledger, cache hit with zero new backend requests (including `--extract`, where only `stats.cached` flips and `page.cached` stays false)/`--no-cache`/`--refresh-cache`/TTL expiry/TTL=0 writing nothing, Startpage→Google / Yahoo→Bing / Brave+Mojeek distinct source families, and every returned `confidence`/label matching the embedded lookup table from `bench/calibration.json`. The suite covers core paths, not every branch/edge case; explicit gaps are in [`LIMITATIONS.md`](LIMITATIONS.md) §11.

### 6.2 Live 20-query reliability and latency (v1.2 capture 2026-12-23 + historical v1.1/v1.0)

Script: `bench/live_reliability.py`; raw results: `bench/results/live_reliability.json` (latest v1.2 capture, generated `2026-12-23T01:05:44Z`, binary SHA-256 `d46ca8fc416250ce2db2d28f640e76b8227697800c0983d009b18db367e2a304`). Queries (20 diverse, including two non-ASCII):

```
python official documentation
rust ownership borrow checker
goose programming language aardappel
sqlite json1 functions
postgresql vacuum documentation
linux kernel official website
searxng documentation
opencode plugin documentation
rfc 9110 http semantics
wikipedia ada lovelace
duckduckgo html search
systemd journalctl vacuum
git rebase interactive documentation
curl error 28 timeout
東京 天気
café résumé guide
machine learning overfitting regularization
nginx reverse proxy websocket configuration
docker compose healthcheck example
python asyncio task group documentation
```

Order alternated per query (even: curl then triweb; odd: triweb then curl) to limit ordering bias. Both paths used `-m 5` / `--max-time 5000`, top 10; baseline was direct `/bin/curl` to the same SearXNG JSON endpoint (`?q=...&format=json&language=en&safesearch=0`). Baseline JSON parsing was done before CAPTCHA heuristics so a result mentioning "captcha" could not be misclassified.

**v1.2 capture (2026-12-23, local SearXNG with `bing`/`brave`/`qwant`/`yahoo` enabled):**

| Metric | `triweb auto` (v1.2) | SearXNG JSON `curl` baseline |
| --- | --- | --- |
| Queries | 20 | 20 |
| Success (ok, >=1 result) | **20 (100.0%)** | **20 (100.0%)** |
| Errors | none | none |
| Rate-limit / blocked / CAPTCHA / timeout hops | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| Median wall | **1378.9 ms** | **1579.3 ms** |
| p95 wall | 3231.9 ms | 2644.2 ms |
| Mean wall | 1600.4 ms | 1714.4 ms |

Median wall ratio **0.873** (`-200.4 ms`, 12.7% faster median; under the +10% worse gate). An earlier same-day v1.2 run before the SearXNG engine expansion was also 20/20 vs 20/20 with ratio 0.996 (`-6.6 ms`). Because pass rate saturates at 20/20, the larger 240-query longitudinal capture below is the more useful reliability sample for this day.

**Historical v1.1 capture (2026-12-22):**

| Metric | `triweb auto` (v1.1) | SearXNG JSON `curl` baseline |
| --- | --- | --- |
| Queries | 20 | 20 |
| Success (ok, >=1 result) | **20 (100.0%)** | **19 (95.0%)** |
| Errors | none | `NO_RESULTS`: 1 |
| Rate-limit hops/errors | 0 | 0 |
| Blocked hops/errors | 0 | 0 |
| CAPTCHA hops/errors | 0 | 0 |
| Timeout hops | 0 | 0 |
| Median wall | **1068.3 ms** | **1153.5 ms** |
| p95 wall | 1619.9 ms | 1340.7 ms |
| Mean wall | 1241.5 ms | 1140.2 ms |

Overhead gate: median wall ratio **0.926** (`-85.2 ms`, 7.4% faster median in this v1.1 run; well below the +10% worse gate). p95 is slightly higher because `triweb` runs additional fusion/HTTP overhead and on query 15 (`東京 天気`) fell back from empty SearXNG to DDG HTML, succeeding at 3221.4 ms while the direct-SearXNG baseline returned `NO_RESULTS`.

Historical v1.0 snapshot (same script and 20 queries, captured earlier on 2026-12-22): `triweb auto` 18/20 (90.0%) vs baseline 18/20 (90.0%); 0 rate-limit/block/CAPTCHA; 4 timeout hops; median 2212.0 ms vs 2086.4 ms (ratio 1.060, +6.0%, still under the gate); p95 4955.8 ms vs 3182.8 ms. All snapshots are honest captures of a flaky keyless upstream; the v1.1 run reflects both upstream health and the new cookie/header/fallback path, and the v1.2 capture ran after the local SearXNG companion enabled additional engines. The committed JSON file `bench/results/live_reliability.json` is the v1.2 run and records binary version/SHA-256 and timestamp; the historical v1.0 raw snapshot is only in git history at commit `ee7ae69`, and historical v1.1 results are tied to git history.

Observed v1.1 query-15 recovery detail: SearXNG returned empty for `東京 天気`; the DDG HTML fallback then succeeded at 3221.39 ms and was recorded as `backends_used: ["ddg_html"]`. SearXNG companion logs continue to show intermittent upstream engine timeouts (wikidata, duckduckgo, google cse), so run-to-run variance remains.

Reliability verdict: success rate is **at least as good** as the closest keyless path (20/20 vs 20/20 in v1.2; 20/20 vs 19/20 in v1.1; equal 18/20 vs 18/20 in v1.0), satisfying the Go/No-Go gate on these snapshots; variance and upstream flakiness are documented rather than concealed.

**Live longitudinal capture (2026-12-23, single UTC day, resumable JSONL):** `bench/longitudinal_bench.py` against local SearXNG `auto` (`--top 10 --retries 1 --max-time 5000 --no-cache`), two batches of the 120-query list. Batch 1 (`run-20261223T004846Z`) was **112/120 ok (93.3%)** with errors `CAPTCHA: 7`, `TIMEOUT: 1`, 24 failed hops and 13 retry hops during an upstream CAPTCHA episode. Batch 2 (`run-20261223T010052Z`), run after enabling `bing`, `brave`, `qwant`, `yahoo` in the local SearXNG companion (`scripts/searxng.sh` template), was **120/120 ok (100%)** with 0 failed hops. Combined **232/240 ok (96.7%)**; wall p50 1600.37 ms, p95 3203.52 ms, p99 5028.00 ms, max 5619.52 ms; `triweb` elapsed p50 1554.68 ms, p95 3151.09 ms, p99 4935.99 ms. Rows: `bench/results/longitudinal_live.jsonl`; summary: `bench/results/longitudinal_live_summary.json`. **Days observed: 1 (`2026-12-23`), `multi_day_observed: false`.** Re-running the resumable recorder daily appends rows; no claim is made for unobserved days.

**Live suite capture (2026-12-23):** `bench/live_suite.py --full` produced `bench/results/live_suite.json`: concurrency 24 requests/level at levels 1/2/4/8/16 with errors 0/0/0/0/3 (`TIMEOUT`, all `searxng` at level 16), p50 wall 1624.64/1382.40/1716.68/2068.31/3207.26 ms; live memory RSS medians 8.617/8.615/8.617/8.735 MB for `--top` 1/5/10/25 (min–max 8.613–8.852 MB); injected unavailable-SearXNG fallback 9/10 ok (one query failed with `CAPTCHA` on both DDG backends); live `--extract 2` over 5 queries yielded 5 pages ok / 5 `TIMEOUT` failures, with two page timeouts measuring 5162.5/5391.2 ms despite the 1800 ms per-page timeout and producing 8185/8374 ms queries — an observed hard-cap violation in that capture. An immediate extract-only retest (`bench/results/live_extract_retest.json`) recorded 5/5 queries ok in 3464–4758 ms wall, 8 pages ok / 2 timeouts (1822.5/2181.1 ms), 265–329 words on successful first pages; the full-suite outlier was not reproduced or root-caused. Cache replay check on the extract query flipped only `stats.cached` (`false` → `true`) with identical page text and 3 results.

### 6.3 Resource and cold-start measurements

Script: `bench/run_bench.py`; raw results: `bench/results/bench.json`.

| Metric | Budget | Measured | Notes |
| --- | --- | --- | --- |
| Goose core lines | ≤1500 | 487 physical / 351 non-comment / 363 non-blank (v1.2) | `wc -l` and comment/blank strip of `triweb.goose` |
| C shim lines | ≤300 | 273 physical / 226 non-comment | `net.c` unchanged from v1.1 |
| Stripped binary size | ≤5 MB | 264,624 bytes (~0.252 MiB; temporary stripped copy of v1.2 binary) | unstripped installed build 295,104 bytes (~0.281 MiB) |
| Peak RSS offline memory benchmark | ≤20 MB | **8.684 MB** median at `--top 1` → **8.715 MB** at `--top 25` (reported medians 8.594–8.715 MB across `--top` 1..25; quick, 2 repeats, minimal `python3 -S` launcher, v1.2) | offline mock 30-result fixture; `bench/results/advanced_bench.json` |
| Peak RSS live-tool query (v1.2 live suite, 2026-12-23) | ≤20 MB | **8.617 / 8.615 / 8.617 / 8.735 MB** medians at `--top` 1/5/10/25 (observed min–max 8.613–8.852 MB) | minimal `python3 -S` launcher against live local SearXNG; `bench/results/live_suite.json` |
| Peak RSS live 10-result query (historical) | ≤20 MB | **18.93 MB** in v1.1 (17.42–18.93 MB across runs) | old `wait4` measurement from the heavy benchmark parent inflated child `ru_maxrss`; retained as historical, not directly comparable |
| Cold start wall (no network) | ≤15 ms median | historical v1.1 **14.27 ms** best 120-run batch (not in committed JSON); committed latest v1.1 interleaved 150-run batch medians **16.59 ms** unstripped / **16.97 ms** stripped (CPU 5.32 ms); not re-run for v1.2 | `posix_spawn` + `wait4`, stdout to `/dev/null`; `/bin/true` 11.72 ms in the committed run |
| Runtime dependencies | libc/libcurl only | `libm.so.6`, `libc.so.6`; libcurl loaded dynamically | `ldd`; no daemon for `triweb` |

Cold-start methodology and honesty: each sample spawns the binary with `version` (no network), waits for exit, and records wall time and child CPU. The shared aarch64 sandbox has heavy, drifting process-start noise: `/bin/true` median moved from ~9.8 ms to ~27 ms in different windows during development, and the same `triweb` binary measured 14.27 ms median in one historical batch and 16.59–17.20 ms in other batches (latest committed raw medians: 16.59 unstripped / 16.97 stripped). `triweb` is consistently ~5.3–5.7 ms CPU vs ~3.2–3.4 ms CPU for `/bin/true`; the extra dynamic `libm` load and Goose runtime stack setup account for most of the difference. The ≤15 ms wall-median budget is therefore **borderline / not reliably met on this host**; the CPU-time floor is stable and well below 15 ms. No claim is made that the wall budget passes on every host or load condition. v1.2 did not re-run cold start; the offline advanced memory suite and the live-suite memory section both use a minimal `python3 -S` launcher (`posix_spawn` + `wait4`) to avoid the parent-RSS inflation of the previous `wait4` method, and report 8.594–8.715 MB (offline) and 8.613–8.852 MB observed (live) `ru_maxrss`, respectively.

Why `libm` remains: Goose's `json::parse` pulls float helper routines that reference `frexp/ldexp/fmod`. Replacing `format_flt` with a custom fixed-decimal `json_num` removed one path but not the JSON module's float helpers; eliminating `json::parse` would require a custom JSON parser beyond the 1500-line budget and was not attempted.

Deterministic local overhead (`tests/mock_server.py`, loopback, 12 shuffled rounds, 3 results): `triweb` median 69.04 ms vs `/bin/curl` 73.59 ms in the v1.1 run (ratio 0.938; spawn-dominated, supplementary only; earlier v1.0 run 113.04 vs 125.19 ms, ratio 0.90). Process launch jitter makes this local measurement noisy; the live 20-query comparison above is the gate measurement.

Comparison with unavailable paths:

- **Built-in OpenCode websearch:** `/api/websearch/provider` lists providers `exa`, `firecrawl`, `opencode`, `parallel`, `tavily`, `tinyfish`; config selects provider `opencode`. Calling `opencode api POST /api/websearch -d '{"query":"searxng documentation"}'` returned exit 1 with `{"_tag":"ServiceUnavailableError","message":"Web search request failed: opencode","service":"opencode"}` after ~1.6 s. Thus it is **not usable/configured successfully in this environment** and was not benchmarked.
- **`mcp-searxng`:** not installed; `npx` not available. Not benchmarked.

---

## 7. Real captured examples (historical v1.1 / pre-v1.2)

All captures below are from actual v1.1 runs on 2026-12-22; nothing is fabricated. They predate v1.2: current output adds `confidence_raw`, calibrated values via the lookup table (so prior heuristic `confidence`/labels differ), and stats `cached`/`cache_ttl`/`extract_requested`/`pages_ok`/`pages_failed`, plus optional `page` objects when `--extract` is used. They are retained as historical v1.1 captures and are not presented as v1.2 output.

### 7.1 CLI auto cascade (SearXNG) with provenance

Command: `triweb query "searxng documentation" --top 2` (pretty-printed excerpt of first result and metadata; raw output in verification logs; values verbatim):

```json
{
  "schema": "triweb.result.v1",
  "ok": true,
  "query": {
    "text": "searxng documentation",
    "domain": null,
    "top": 2,
    "freshness": "any",
    "mode": "balanced",
    "backends": "auto",
    "analyzed_terms": ["searxng", "documentation"],
    "retries": 1,
    "max_time_ms": 5000
  },
  "results": [
    {
      "rank": 1,
      "title": "SearXNG Documentation (2026.12.20+7338ddb46)",
      "url": "https://docs.searxng.org/",
      "snippet": "SearXNG is a free internet metasearch engine which aggregates results from up to 261 search services. Users are neither tracked nor profiled. Additionally, SearXNG can be used over Tor for online anonymity. Get started with SearXNG by using one of the instances listed at searx.space. If you don't trust anyone, you can set up your own, see Installation. features self hosted no user tracking ...",
      "engine": "duckduckgo",
      "engines": ["duckduckgo"],
      "backends": ["searxng"],
      "source_families": ["duckduckgo"],
      "score": 0.852,
      "confidence": 0.75,
      "confidence_label": "high",
      "corroborated": false,
      "coverage": 1.0,
      "grounding": 1.0,
      "missing_terms": [],
      "published_year": 2026,
      "provenance": {
        "canonical_url": "https://docs.searxng.org/",
        "host": "docs.searxng.org",
        "publisher": "docs.searxng.org",
        "backend_count": 1,
        "family_count": 1,
        "evidence": [
          {"backend": "searxng", "engine": "duckduckgo", "family": "duckduckgo", "rank": 1}
        ]
      },
      "components": {
        "rank_signal": 1.0,
        "coverage": 1.0,
        "title_coverage": 1.0,
        "corroboration": 0.0,
        "freshness": 1.0,
        "freshness_known": true,
        "source_prior": 0.8,
        "anchor_missing": false
      }
    }
  ],
  "triangulation": {
    "candidate_evidence": 10,
    "cluster_count": 10,
    "returned": 2,
    "corroborated_results": 0,
    "multi_backend_results": 0,
    "mean_confidence": 0.7484,
    "backends_used": ["searxng"],
    "backends_failed": [],
    "diversity_skipped": 0
  },
  "hops": [
    {
      "backend": "searxng",
      "attempt": 1,
      "stage": "json",
      "status": 200,
      "outcome": "ok",
      "error": null,
      "results": 10,
      "elapsed_ms": 3636.3,
      "url": "http://127.0.0.1:8888/search?q=searxng+documentation&format=json&language=en&safesearch=0",
      "message": ""
    }
  ]
}
```

(The full doc also had a second result `https://docs.searxng.org/dev/index.html`, score 0.8443, confidence 0.7468, `medium`; this excerpt shows the first result and top-level metadata. JSONL capture from a later run showed `"score":0.8520`, `"confidence":0.7500`, elapsed 3277.41 ms; numeric formatting is fixed 4 decimals in JSONL/JSON writer.)

### 7.2 Live fallback capture (invalid SearXNG -> DDG HTML)

Command: `SEARXNG_URL=http://127.0.0.1:1 triweb query "goose programming language aardappel" --top 2`

Observed hops and capture:

```
ok True elapsed 3147.04 ms
searxng  json 0   error BACKEND_UNAVAILABLE 404.5 ms   (attempt 1)
searxng  json 0   error BACKEND_UNAVAILABLE 68.0 ms    (attempt 2, retry)
ddg_html vqd  200 ok    None                1395.9 ms
ddg_html html 200 ok    None                1252.5 ms
```

Result 1: `GitHub - aardappel/goose: The Goose Programming Language`, `https://github.com/aardappel/goose`, backends `["ddg_html"]`, engines `["duckduckgo"]`, score 0.83, confidence 0.75.
Result 2: `The Goose Programming Language · Goose`, `https://aardappel.github.io/goose`, score 0.8223, confidence 0.7468.
Triangulation: `candidate_evidence: 10, cluster_count: 10, returned: 2, backends_used: ["ddg_html"], backends_failed: ["searxng"]`.

### 7.2a v1.1 live fallback capture with cookie/Origin hardening

Command: `SEARXNG_URL=http://127.0.0.1:1 triweb query "searxng documentation" --top 2 --max-time 5000` (v1.1 binary on 2026-12-22). SearXNG failed fast twice (79.5 ms and 3.4 ms, `BACKEND_UNAVAILABLE`), then DDG HTML succeeded through the `vqd` GET + cookie-forwarded HTML POST:

```
ok True elapsed 1773.36 ms
searxng  json 0 error BACKEND_UNAVAILABLE 79.5 ms (attempt 1)
searxng  json 0 error BACKEND_UNAVAILABLE  3.4 ms (attempt 2)
ddg_html vqd  200 ok None 534.3 ms
ddg_html html 200 ok None 1149.7 ms
1 SearXNG Documentation (2026.12.20+7338ddb46) https://docs.searxng.org/ ['ddg_html']
2 Developer documentation - SearXNG Documentation (2026.12.20+7338ddb46) https://docs.searxng.org/dev/index.html ['ddg_html']
```

The mock suite asserts that this HTML POST includes `Cookie: tw_session=ok` captured from the `vqd` response and sends `Origin`/`Referer` for `html.duckduckgo.com`; the mock returns HTTP 403 if either is missing.

### 7.3 Live `--backends all` with budget-exhausted fallback ledger

OpenCode typed tool call after reload:

```
tools.triweb.search({query: "searxng documentation", top: 2, backends: "all", max_time_ms: 5000})
```

Returned `schema: "triweb.result.v1"`, `ok: true`, two results (`https://docs.searxng.org/`, score 0.852, confidence 0.75 high; `https://docs.searxng.org/dev/index.html`, score 0.8443, confidence 0.7468 medium), and this ledger:

```json
"triangulation": {
  "candidate_evidence": 10,
  "cluster_count": 10,
  "returned": 2,
  "corroborated_results": 0,
  "multi_backend_results": 0,
  "mean_confidence": 0.7484,
  "backends_used": ["searxng"],
  "backends_failed": ["ddg_html", "ddg_lite"],
  "diversity_skipped": 0
},
"hops": [
  {"backend":"searxng","attempt":1,"stage":"json","status":200,"outcome":"ok","error":null,"results":10,"elapsed_ms":3242.1},
  {"backend":"ddg_html","attempt":1,"stage":"vqd","status":200,"outcome":"ok","error":null,"results":0,"elapsed_ms":1436.6},
  {"backend":"ddg_html","attempt":1,"stage":"html","status":0,"outcome":"error","error":"TIMEOUT","results":0,"elapsed_ms":245.0,"message":"curl error 28: Timeout was reached"},
  {"backend":"ddg_lite","attempt":1,"stage":"lite","status":0,"outcome":"error","error":"TIMEOUT","results":0,"elapsed_ms":0.0,"message":"wall-clock budget exhausted before request"}
],
"stats": {"elapsed_ms": 4929.21, "max_time_ms": 5000, "returned": 2, "candidate_evidence": 10}
```

This capture demonstrates both the provenance/ledger contract and the hard wall budget: even with a slow SearXNG and DDG vqd, the query returned in 4929.21 ms with typed timeout hops rather than hanging.

---

## 8. Phase 5 — OpenCode embedding

- Plugin source: `opencode-plugin/index.ts` (OpenCode V2 `Plugin.define` with `ctx.tool.transform`; typed interfaces; raw JSON Schema with enum/min/max/required/additionalProperties:false for most fields, though `backends` is an unconstrained string; execute spawns the compiled binary with `execFile`, adds signal/timeout, manually validates only non-empty query and output shape, clamps `max_time_ms`, and returns typed JSON; typed backend errors preserved as JSON, while plugin-local errors omit `hops`/`retryable`).
- Installed to `~/.config/opencode/plugins/triweb.ts` by `make install`; `opencode reload` reloaded configuration.
- `opencode plugin list` observed:

```
ID      VERSION  SOURCE
triweb  local    ~/.config/opencode/plugins/triweb.ts
```

- Code Mode catalog search for namespace `triweb` returned `tools.triweb.search` with the typed signature (query required string 1..512; top 1..25; domain; freshness enum; mode enum; backends string; searxng_url; retries 0..3; max_time_ms 100..5000) and description stating keyless/no-API-key/provenance-aware use, do not use for local repository/file/code search, and not the built-in `websearch`. The v1.2 plugin source additionally declares `extract` 0..25, `cache_ttl` 0..86400, `no_cache` and `refresh_cache`, passes them to the CLI, and describes extraction/cache in the tool description. `cache_dir` is not exposed by the plugin (CLI/env only).
- Live tool call through Code Mode succeeded in v1.1 (section 7.3), returning parsed typed JSON directly. The v1.2 plugin changes were schema/source inspected and exercised by the CLI test suite, but OpenCode was not live-reloaded/invoked again during this documentation update.
- Plugin description was updated in v1.1 to mention coherent browser profiles, vqd session-cookie continuity, block/challenge detection, and optional `TRIWEB_PROXY`; installed plugin hash matches repo source and a live `tools.triweb.search` call after reload returned `schema: triweb.result.v1` with SearXNG results in 1374.07 ms (v1.1 capture).
- The native `websearch` tool was not shadowed or modified.
- Rollback touches only user/project paths: `scripts/searxng.sh stop`; `rm -f ~/.local/bin/triweb ~/.config/opencode/plugins/triweb.ts`; optionally `rm -rf ~/.local/share/triweb`; or delete a project-local `.opencode/plugins/triweb.ts`. `make uninstall` removes installed binary/plugin and installed notices under `~/.local/share/doc/triweb` and leaves companion data untouched. No files under `/usr/bin`, `/bin`, `/etc`, `/usr/local` were created or edited.

---

## 9. Phase 6 — Go/No-Go verdict

**Defined Go/No-Go gates from the task:**

| Gate | Requirement | Measured | Verdict |
| --- | --- | --- | --- |
| Correctness | All correctness tests pass | **31/31** pass (v1.2) (12 known-answer, errors, slow-chain wall cap, retries, cookie/Origin, block-page, proxy, cascade, triangulation, diversity, JSONL, CLI, + extraction, cache, family aliases, calibration lookup/labels) | PASS |
| Reliability | At least as good as closest keyless path | v1.2 (2026-12-23): 20/20 (100.0%) vs direct SearXNG curl 20/20 (100.0%); live longitudinal 232/240 (96.7%) over one UTC day; historical v1.1: 20/20 vs 19/20; v1.0: 18/20 vs 18/20 | PASS on captured runs |
| Overhead | Not >10% worse median than closest keyless path | v1.2 (2026-12-23): -12.7% median (`1378.9` vs `1579.3` ms; ratio 0.873); historical v1.1: -7.4% (ratio 0.926); v1.0: +6.0% (ratio 1.060) | PASS on captured runs |
| Independence benchmark | Source-family labelled cases | 19/19 (100%) offline v1.2 quick suite | PASS |
| Confidence calibration | Transparent raw + calibrated confidence | Lookup table fit on 59 synthetic queries / 633 rows: raw Brier 0.3237 → table OOF 0.17031; ECE 0.35239 → 0.05652; not live-web validated, plateau 0.754 | PASS on synthetic dataset with explicit caveat |
| Uniqueness | Novel mechanism + interface + typed OpenCode embedding | Triangulated evidence scoring/confidence/provenance/ledger in Goose; `triweb.result.v1`; typed `tools.triweb.search`; not pass-through/shell wrapper/MCP | PASS with prior-art caveat (`hec-ovi/websearch-skill` etc.) |
| No API keys / billing | Keyless only | No API keys used; optional SearXNG + DDG public endpoints | PASS |
| Goose/C line limits | ≤1500 / ≤300 | 487 / 273 physical lines (351 / 226 non-comment) | PASS |
| Binary size | ≤5 MB stripped | 264,624 bytes stripped / 295,104 unstripped | PASS |
| Peak RSS | ≤20 MB | 8.594–8.715 MB reported medians offline quick `--top` 1..25 (8.684 MB at `--top 1`, 8.715 MB at `--top 25`) via minimal launcher (v1.2); live-suite v1.2 medians 8.615–8.735 MB (min–max 8.613–8.852); historical live v1.1 18.93 MB via older parent-inflated `wait4` | PASS on offline and live-suite memory captures |
| Cold start (no network) | ≤15 ms median | historical v1.1: 14.27 ms best batch; 16.59–17.20 ms later batches (CPU 5.3–5.7 ms; shared-host spawn noise); not re-run for v1.2 | **BORDERLINE / partial** |
| No daemon for tool | required | `triweb` is short-lived CLI with optional local file cache; optional SearXNG companion is separate optional service | PASS |

**Verdict: SHIP**, with explicit caveats:

1. **Cold-start wall-clock is borderline** on the test host (shared Android/proot sandbox). CPU time is ~5.3–5.7 ms, and the best wall batch was 14.27 ms, but later batches exceeded 15 ms due to spawn/host noise and dynamic libm startup. This is reported rather than hidden; on quieter native Linux hardware it is expected to improve, but that was not tested here. Cold start was not re-measured for v1.2.
2. **Reliability is at least as good, but upstream is flaky**: v1.2 captured 20/20 vs 20/20 on 2026-12-23 and 232/240 (96.7%) across two live 120-query batches on that UTC day (batch 2 reached 120/120 after extra SearXNG engines were enabled); historical v1.1 captured 20/20 vs 19/20 (the fallback recovered `東京 天気` where SearXNG was empty); v1.0 was equal 18/20 vs 18/20 with typed timeouts. Single snapshots vary with SearXNG upstream engine health; `triweb` enforces a hard 5 s cap in its design and returns typed errors with a ledger rather than hanging, **except** that the 2026-12-23 full live suite recorded two `--extract` page timeouts (5162.5/5391.2 ms) and two >8 s query invocations, a real observed cap violation not reproduced in the local test or immediate extract-only retest (documented above and in LIMITATIONS). No multi-day claim is made: only one UTC day was captured.
3. **Calibration is synthetic, not live-web validated**: v1.2's calibrated confidence fits a deterministic local dataset with strong distractors; it improves Brier/ECE on that dataset but plateaus at 0.754 and can shift on real search traffic. Raw `confidence_raw` is retained; recalibrate on live labels before relying on calibrated probabilities as real-world correctness rates.
4. **Extraction and cache are bounded**: `--extract` is a basic HTML text stripper (no JS/PDF, 512 KiB page cap, 2000-byte text cap, 1800 ms per-page timeout within wall budget) and page fetch failures don't fail search; the cache stores only successful JSON for a wall-clock TTL and replays prior elapsed stats. Both are documented in [`LIMITATIONS.md`](LIMITATIONS.md).
5. **Anti-bot hardening is plain-HTTP, not a stealth browser**: CloakBrowser-informed coherent headers, per-query cookies, block detection and optional proxy improve consistency, but `triweb` does not embed a browser or bypass CAPTCHAs; challenge pages remain typed errors.
6. **Known implementation/audit limitations**: the 2026-12-22 limitations audit (updated 2026-12-23 for v1.2) found behavior/caveats beyond the original list (unvalidated SearXNG URLs/redirects, global/ambient proxy handling, parsing/URL/UTF-8/scoring edge cases, budget/plugin/companion limitations, unescaped canonical_url, extraction/cache/calibration caveats, test gaps). They are documented in [`LIMITATIONS.md`](LIMITATIONS.md); this report's earlier claims were corrected accordingly.

Additional limitations and untested items are listed in README, [`LIMITATIONS.md`](LIMITATIONS.md) and below.

---

## 10. Tested vs untested claims

**Tested in this environment (v1.2 + historical v1.1):**

- Goose v2026.6 check/build; CLI commands `query`, `version`, `help`; 31 deterministic fixtures including extraction/cache/family/calibration tests; live SearXNG companion setup and JSON search (v1.1, re-exercised for v1.2 on 2026-12-23); fresh temp companion setup on port 8899 (v1.1; sandbox network/account only; clean-machine setup untested); live SearXNG auto queries (v1.1 and v1.2); live DDG HTML fallback with invalid SearXNG URL (v1.1 and v1.2 injected-failure suite); 20-query live reliability/latency (v1.1 and v1.2); live longitudinal 240-query capture over one UTC day (v1.2, 2026-12-23); live concurrency/memory/fault/extraction suite and extract-only retest (v1.2, 2026-12-23); live geographic direct-DDG runs through free public proxies with egress verification (v1.2, 2026-12-23, six labels); OpenCode plugin load/list/catalog/live call (v1.1); resource/size/line measurements (v1.2 sizes/lines/RSS offline and live); offline advanced benchmark quick suite (v1.2, 19/19 independence); confidence calibration fit/evaluation on the synthetic dataset (v1.2, 633 labeled rows); built-in OpenCode `/api/websearch` attempt (v1.1, returned ServiceUnavailable).

**Not tested / not verifiable here:**

- Built-in OpenCode `websearch` performance (provider returned `ServiceUnavailableError: Web search request failed: opencode`).
- `mcp-searxng` benchmark (not installed; `npx` unavailable).
- Platforms other than Linux aarch64.
- Real residential/authenticated proxy routing; live geo testing used five free public HTTP proxies (three egress-probe verified, one with TLS failures, three timed out at probe).
- Persistent cross-invocation cookies/browser profiles (v1.1 cookie jar is per-query; cleared per retry).
- CloakBrowser itself was not executed or benchmarked against these endpoints; only its documented principles were used as design reference.
- Full anti-bot resilience against future DuckDuckGo markup/behavior changes; only header-profile rotation, CAPTCHA/202 detection and retries are implemented and fixture-tested.
- Live `--backends all` triangulation across multiple successful backends in a single query (deterministic tests cover cross-backend merge; live all-backend capture used SearXNG results while DDG timed out under the 5 s budget; live fallback capture used DDG HTML while SearXNG failed).
- v1.2 live reliability/latency was run on 2026-12-23 (`bench/results/live_reliability.json` records binary version/SHA-256/timestamp); `bench/results/bench.json` remains the v1.1 cold-start/resource capture because cold start was not re-measured for v1.2.
- v1.2 live page extraction was exercised on 2026-12-23 against public pages (5 pages ok / 5 timeouts in the full suite; 8 ok / 2 timeouts in the extract-only retest; pages 265–329 words), including the observed >5 s cap violation in the full-suite capture; there is still no broad live page-quality benchmark, no JavaScript rendering/PDF extraction test, and no live charset/large-page coverage.
- v1.2 persistent cache was tested in-process against the local mock (hit/no-cache/refresh/expiry) and live for `--extract` replay (stats.cached false→true, identical text); no long-lived multi-day cache or concurrent-writer stress test was run. Cache replay does not re-fetch pages or update prior elapsed stats.
- Confidence calibration was fit/evaluated only on the synthetic deterministic dataset (59 queries / 633 rows); no live labeled-web calibration or held-out live validation was performed.
- v1.2 OpenCode plugin changes (`extract`/`cache_ttl`/`no_cache`/`refresh_cache`) were not live-reloaded/invoked in OpenCode during this pass; the plugin source/schema was inspected and the underlying CLI flags are tested.
- The offline advanced benchmark suite is loopback/self-test only. Separate 2026-12-23 live captures exist for a single UTC day of longitudinal runs (240 rows, no second calendar day observed), live concurrency and memory, and six public-proxy/direct geographic labels (all proxied rows failed; host direct 10/10); these are small single-host public-proxy observations, not broad multi-day/broad-geography validation. Offline memory benchmark is quick mode (2 repeats per `--top`, 30-result mock) via minimal launcher.
- Live result ranking for this repository itself: a v1.1 live `tools.triweb.search` check for `ItsMebun goose-triweb` found the `ItsMebun` GitHub profile but not `ItsMebun/goose-triweb` itself, because the new repository was not yet in the upstream search indexes; results honestly reported low confidence and `missing_terms` rather than fabricating a match. With `domain: github.com`, only 2 GitHub results were returned because the max-2-per-host publisher diversity cap applies to the single filtered host (`triangulation.diversity_skipped` counts the skipped candidates); both behaviors are documented in README and [`LIMITATIONS.md`](LIMITATIONS.md). The full audit of missed limitations (security/SSRF, proxy inheritance, parsing/URL/UTF-8/scoring edge cases, extraction/cache/calibration caveats, benchmark scope, budget/plugin/companion/test gaps) is in [`LIMITATIONS.md`](LIMITATIONS.md).

---

## 11. Artifacts and reproducibility

- `triweb.goose`, `net.c`, `triweb.build`: source and build sidecar. Build with `make build` (`goose build triweb.goose`).
- `tests/run_tests.py`, `tests/mock_server.py`: deterministic 31-test suite (`make test` or `TRIWEB=$PWD/triweb python3 tests/run_tests.py`).
- `bench/run_bench.py`: resource/cold-start/RSS/deterministic overhead; writes `bench/results/bench.json` (last capture v1.1).
- `bench/live_reliability.py`: 20-query live comparison; writes `bench/results/live_reliability.json` (latest v1.2 capture 2026-12-23, with binary metadata).
- `bench/live_suite.py`: opt-in live concurrency/memory/injected-failure/extraction suite; writes `bench/results/live_suite.json`.
- `bench/results/longitudinal_live.jsonl` + `longitudinal_live_summary.json`: live 240-query single-day capture (2026-12-23) and summary.
- `bench/results/geo_live.jsonl` + `geo_live_summary.json`: live six-label geographic proxy capture with observed egress metadata (2026-12-23).
- `bench/results/live_extract_retest.json`: follow-up 5-query live extraction capture after full-suite extraction timeouts.
- `bench/bench_suite.py`, `bench/bench_mock.py`, `bench/longitudinal_bench.py`, `bench/geo_bench.py`, `bench/run_advanced.sh`, `bench/queries_120.json`, `bench/independence_labels.json`, `bench/regions.template.json`, `bench/ADVANCED_BENCHMARKS.md`: six-section offline advanced benchmark suite; quick capture in `bench/results/advanced_bench.json` (v1.2, 2026-12-23).
- `bench/calibrate.py`, `bench/calibration_dataset.json`, `bench/calibration.json`, `bench/CALIBRATION.md`: synthetic deterministic calibration dataset, fit/eval script, generated calibration artifact (binary sha256 and version embedded), and methodology/limitations document.
- `scripts/searxng.sh`: optional user-space SearXNG companion.
- `opencode-plugin/index.ts`: OpenCode V2 typed plugin (v1.2 fields `extract`, `cache_ttl`, `no_cache`, `refresh_cache`).
- `README.md`, `THIRD_PARTY_NOTICES.md`, `LICENSE` (MIT, 2026 ItsMebun), `docs/LICENSE_REVIEW.md` (component/license audit and redistribution checklist), `docs/LIMITATIONS.md` (known-limitations and test-gap audit), and `licenses/` (Apache-2.0 and curl license texts).
- Raw measurements: `bench/results/bench.json` (v1.1 resource/cold-start capture), `bench/results/live_reliability.json` (v1.2, 2026-12-23), `bench/results/advanced_bench.json` (v1.2 offline quick capture), `bench/results/calibration.json` (v1.2 synthetic calibration), plus the live longitudinal/suite/retest/geo files listed above. Timings vary on rerun due host and upstream conditions.

Reproduce:

```sh
make check && make test
TRIWEB=$PWD/triweb python3 tests/run_tests.py
python3 bench/bench_suite.py --quick
python3 bench/calibrate.py --dataset bench/calibration_dataset.json --json-out bench/calibration.json
# live captures (2026-12-23; opt-in network calls):
scripts/searxng.sh ensure
TRIWEB=$PWD/triweb python3 bench/live_reliability.py
TRIWEB=$PWD/triweb python3 bench/live_suite.py --full --searxng-url http://127.0.0.1:8888 --backends searxng
# resumable longitudinal run (append one batch per day):
TRIWEB=$PWD/triweb python3 bench/longitudinal_bench.py --output bench/results/longitudinal_live.jsonl --batch-size 120 --backends auto --searxng-url http://127.0.0.1:8888 --top 10 --retries 1 --max-time 5000 --no-cache --summary-json bench/results/longitudinal_live_summary.json
# resource/cold-start historical script (not re-run for v1.2):
python3 bench/run_bench.py
make install
opencode reload && opencode plugin list
```

No system-wide paths are modified; all install and companion files live under `~/.local/bin`, `~/.local/share/triweb`, `~/.local/share/doc/triweb` (notices), and `~/.config/opencode/plugins/` (or project `.opencode/plugins/`). Optional persistent cache files live under `~/.cache/triweb` (or `--cache-dir`/`TRIWEB_CACHE_DIR`).

---

## 12. v1.2 feature details and caveats (2026-12-23)

### 12.1 Full-page extraction

- CLI `--extract N` (0..25, env `TRIWEB_EXTRACT`, default 0) fetches up to N selected results sequentially after selection. Each page gets 1800 ms clamped to remaining wall budget, 512 KiB body cap, 64 KB header cap, 2000-byte extracted-text cap with `truncated` and `words`, and one hop (`backend:"page"`, `stage:"extract"`, attempt 1).
- Extraction removes comments/declarations/script/style/noscript/template blocks and tags, decodes a small entity set, collapses whitespace, checks for NUL bytes (binary), rejects empty text (`NO_RESULTS`), and reports status/error per page. Page failures increment `stats.pages_failed` but do not fail the search (`ok` remains true). `page.content_type` is hardcoded `text/html`; `page.cached` is always false on fresh extraction.
- There is **no** JavaScript execution, browser renderer, PDF/other binary parser, charset decoding, readability model, summarization, robots.txt handling or live-public-page test. Redirects and proxy behavior are inherited from `net.c` without host restrictions. See [`LIMITATIONS.md`](LIMITATIONS.md) §10.1.

### 12.2 Persistent search cache

- Successful JSON responses are stored as `TRIWEB_CACHE_V1 <expiry_epoch>\n<body>` in `<dir>/<fnv1a64-hex>.json`; directory precedence is `--cache-dir` > `TRIWEB_CACHE_DIR` > `$HOME/.cache/triweb`. Default TTL is 300 s; `--cache-ttl 0`/`--no-cache`/`TRIWEB_CACHE_TTL=0` disables reads/writes; `--refresh-cache` bypasses reads and overwrites when TTL > 0. JSONL bypasses the cache; errors are not cached.
- The key covers binary `VERSION`, lowercased query text, domain, lowercased backend selector, resolved SearXNG URL, `top`, `retries`, `extract`, freshness, mode, `TRIWEB_DDG_*_URL` overrides and `TRIWEB_PROXY` when set. It does not include `max_time_ms`, TTL, cache directory or ambient proxy env. Query case variants share an entry and replay the original cached query text/options.
- Cache hits short-circuit before backends/extraction, replay prior query/triangulation/hops/stats (including prior `stats.elapsed_ms`) and do not log a cache hop. Expired/corrupt/wrong-header files fall back silently; the file is overwritten on the next successful store. Custom cache directories are created single-level only; missing parents silently skip writes. There is no inter-process locking, cleanup or encryption; files contain queries/results/page text.
- **Cache-hit marker:** replay replaces the unique stats fragment `"cached":false,"cache_ttl"` with `"cached":true ,"cache_ttl"` (same byte length), so `stats.cached` becomes `true` without altering any `page.cached` fields. The cache test verifies this with `--extract` and asserts no backend or page refetch occurs.

### 12.3 Confidence calibration

- Dataset: `bench/calibration_dataset.json` is synthetic and deterministic — 59 queries, 218 fixture results (71 correct / 147 distractors), 177 query/config runs (`searxng`, `ddg_html`, `all`), 633 labeled returned rows (211 per config), 205 correct (base rate 0.3239), 15 strong-distractor queries, 14 fixtures adapted from `tests/mock_server.py`, local loopback mock, no live internet. Captured artifact `bench/calibration.json` was generated `2026-12-23T00:39:08Z` (collection 24.06 s) against binary SHA-256 `d46ca8fc416250ce2db2d28f640e76b8227697800c0983d009b18db367e2a304`.
- Method (`bench/calibrate.py`, `bench/calibration.json`): raw confidence is PAVA isotonic fitted with Beta(1,1)/Laplace block prior, simplified to a 9-knot monotone piecewise-linear table embedded in `triweb.goose`; Platt scaling is a comparison baseline. Grouped 5-fold CV is by `query_id` (seed 20261222). Embedded table knots: `(0,0.1463)`, `(0.3959,0.1463)`, `(0.5468,0.1569)`, `(0.5542,0.2251)`, `(0.7468,0.2251)`, `(0.7486,0.5758)`, `(0.75,0.5758)`, `(0.7557,0.754)`, `(1,0.754)`.
- Runtime: `confidence_raw` and `components.confidence_raw` retain the heuristic; `confidence` is the lookup value; labels use calibrated thresholds high >=0.75, medium >=0.50, else low (raw-equivalents medium >=0.7482, high >=0.7556). The maximum calibrated value is 0.754 (last isotonic block 0.753968 rounded).
- Metrics: raw Brier 0.3237 / ECE 0.35239 / MCE 0.5982 / log loss 0.86809 (base-rate Brier baseline 0.21897); embedded table in-sample Brier 0.16473 / ECE 0.0089 / MCE 0.03428 / log loss 0.50892 / accuracy@0.5 0.78515; table OOF Brier 0.17031 / ECE 0.05652 / MCE 0.56315 / log loss 0.52475 / accuracy 0.78357; full isotonic OOF Brier 0.17036 / ECE 0.05565; Platt OOF Brier 0.20053 / ECE 0.11986 / accuracy 0.70142. Raw high-label rows had 43 errors out of 154 (precision 0.7208). OOF medium-label precision 0.7835 > high-label precision 0.614 in these small folds.
- **Not broad live-web validation.** Synthetic/distribution-shift/small-n caveats apply; see [`../bench/CALIBRATION.md`](../bench/CALIBRATION.md) and [`LIMITATIONS.md`](LIMITATIONS.md) §10.3.

### 12.4 Source-family mapping and independence

- Expanded aliases: DuckDuckGo substring / exact `ddg` = 0; Google/Startpage = 1; Bing/Yahoo/Ecosia/Qwant = 2; Brave = 3; Mojeek = 4; Wikimedia/Wikipedia/Wikidata = 5; Marginalia = 7; Yandex = 8; Baidu = 9; Seznam = 10; Naver = 11; Presearch = 12; Kagi = 13; Stract = 14; Wiby/Mwmbl smallweb = 15; empty = 99; unknown `100 + hash(low)%700` = 100..799. Evidence is deduplicated per `(cluster, backend, family)`.
- Quick benchmark: **19/19 (100%)** independence cases pass (family-count, corroborated, exact-label and backend-count accuracy all 100%, zero failures), including the previous `ddg`/DuckDuckGo gap. Mapping is still a heuristic substring alias table with unknown-hash collision/misclassification risk; see [`LIMITATIONS.md`](LIMITATIONS.md) §10.4.

### 12.5 v1.2 benchmarks and verification

- `TRIWEB=$PWD/triweb python3 tests/run_tests.py` -> **31/31 tests passed**, including `full-page extraction (--extract): text, truncation, failure, hops`, `persistent search cache (hit, no-cache, refresh-cache, expiry)`, `source-family independence aliases and syndication deduplication`, and `calibrated confidence matches embedded lookup table and label thresholds`.
- `python3 bench/bench_suite.py --quick` -> refreshed `bench/results/advanced_bench.json` at `2026-12-23T00:39:22Z` against `triweb 1.2`: longitudinal 12 rows 11/12 ok (1 CAPTCHA, 4/5 intra-query recovery); geo self-test 4/4 direct and 4/4 proxy; reliability 15/15 expectations and 12/12 recovered, fallback 6/15 (40%), retry recovery 5/5, median time-to-recovery 123.58 ms; independence 19/19; concurrency 0 errors levels 1–16 (p50 168.09–606.46 ms, throughput 4.71–27.43 req/s, shared-host jitter affects small samples); memory 8.684 MB (`--top 1`) to 8.715 MB (`--top 25`), reported medians 8.594–8.715 MB across `--top` 1..25 via minimal `python3 -S` launcher.
- All six quick sections are offline loopback/self-tests with isolated `HOME`/cache (`TRIWEB_CACHE_TTL=0`, unique `TRIWEB_CACHE_DIR`); they do not cover live extraction/calibration or multi-day/geo runs. Details in [`../bench/ADVANCED_BENCHMARKS.md`](../bench/ADVANCED_BENCHMARKS.md).
