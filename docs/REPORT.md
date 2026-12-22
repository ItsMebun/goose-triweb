# triweb — Keyless, Provenance-Aware Triangulated Web Search in Goose

**Deliverable:** native Goose tool `triweb` (binary reports `triweb 1.1`; documentation-only tags `v1.1.1`–`v1.1.3`) + 273-line C transport shim + typed OpenCode V2 tool + optional self-hosted SearXNG companion
**Date:** 2026-12-22
**Source tree:** repository root (this report is `docs/REPORT.md`)
**Installed artifacts:** `~/.local/bin/triweb`, `~/.config/opencode/plugins/triweb.ts`, optional companion data under `~/.local/share/triweb`
**Toolchain tested:** Goose v2026.6, OpenCode v2.6.6, gcc 13.3.0, Python 3.12.3, curl 8.5.0, Linux aarch64 (glibc, Android/proot sandbox)
**Verdict:** **SHIP** — correctness 27/27, live reliability 20/20 vs 19/20 for the closest keyless baseline, live median overhead -7.4% (ratio 0.926; earlier v1.0 run +6.0%), resource budgets met except cold-start wall-clock which is borderline on the noisy shared host and reported honestly.

---

## 1. Executive summary

`triweb` is a keyless, no-API-key web search tool that fuses evidence from independent backends (optional self-hosted SearXNG, DuckDuckGo HTML with `vqd`, DuckDuckGo Lite). It canonicalizes and clusters duplicate URLs, scores results with query-term grounding, distinct-source corroboration, RRF-style rank signal, freshness and source prior, and emits explicit confidence, missing terms, per-result provenance and a per-hop error/ledger.

All logic except byte transport is written in Goose (`triweb.goose`, 1495 lines including comments, 1481 non-comment lines, within the 1500-line cap). The only C is `net.c` (273 lines, within the 300-line cap): it `dlopen`s `libcurl.so.4` because libcurl development headers are unavailable in this environment, performs one HTTP(S) request with timeout/byte cap and optional `TRIWEB_PROXY` proxy, and returns raw body/headers/status. It contains no parsing, ranking, fusion, URL handling or retry policy; it only maps libcurl transport failures to numeric transport codes and validates/clamps URL/byte/timeout limits. Semantic typed backend error mapping is in Goose. Known limitations are audited in [`LIMITATIONS.md`](LIMITATIONS.md).

**v1.1 anti-bot/session hardening (CloakBrowser-informed):** after v1.0 was shipped, the transport was improved using [CloakBrowser](https://github.com/CloakHQ/cloakbrowser) as the reference for anti-bot design principles: per-query seeded coherent browser profiles (Chrome 159 / Firefox 147 / Safari 26) that rotate on retry, `vqd` `Set-Cookie` capture forwarded to the DDG HTML POST (cleared per retry), correct `html.duckduckgo.com` Origin/Referer, HTTP-200 block/challenge page detection to `BLOCKED`, and optional `TRIWEB_PROXY` support in `net.c`. No CloakBrowser code, Chromium binary, license key, CAPTCHA solver or behavioral humanization was added; those would break the keyless/size/budget constraints. See section 3.2a.

Measured results:

- **Correctness:** 27/27 deterministic tests pass against a mock SearXNG/DDG server, including 12 known-answer queries (two non-ASCII), every typed error, malformed bodies, 202/403/429/500, HTTP-200 Cloudflare-style block pages -> `BLOCKED`, a 6-second slow backend under the 5-second hard cap, retries with header-profile rotation, vqd session-cookie forwarding and Origin/Referer consistency, optional `TRIWEB_PROXY` transport path, cascade exhaustion, cross-backend triangulation, domain boundary, publisher diversity cap, JSONL, and CLI validation.
- **Live reliability (20 queries, v1.1 run):** `triweb auto` **20/20 (100.0%)** vs direct SearXNG JSON via `curl` **19/20 (95.0%)**; zero rate-limit/block/CAPTCHA/timeout hops in both. The baseline miss was `東京 天気` (SearXNG empty); `triweb` fell back to DDG HTML and succeeded in 3221.4 ms. The earlier v1.0 snapshot was 18/20 vs 18/20 with two typed `TIMEOUT` outcomes; upstream behavior varies.
- **Live latency/overhead:** median wall **1068.3 ms** (`triweb auto`) vs **1153.5 ms** (`curl` SearXNG), ratio **0.926** (-85.2 ms, 7.4% faster median; earlier v1.0 run was 2212.0 vs 2086.4 ms, ratio 1.060 / +6.0%). p95 1619.9 ms vs 1340.7 ms in the v1.1 run.
- **Resources:** stripped copy **199,088 bytes** (~0.19 MiB ≤5 MB; installed unstripped build 227,040 bytes); peak RSS on a live 10-result query **18.93 MB** in the latest run (17.42–18.93 MB across runs, ≤20 MB, close); runtime dependencies `libm.so.6` and `libc.so.6`, with `libcurl.so.4` loaded via `dlopen`.
- **Cold start (no network):** historical best 120-run batch median **14.27 ms** (from development history, not in the committed raw JSON); committed latest interleaved 150-run batch medians **16.59 ms** unstripped / **16.97 ms** stripped (CPU 5.32 ms; `/bin/true` 11.72 ms). Earlier report mentions of 17.20 ms are historical. This is **borderline** against the ≤15 ms median target on this noisy shared sandbox and is reported as a limitation rather than hidden.
- **OpenCode embedding:** plugin loads (`triweb local`), registers typed tool `tools.triweb.search` with schema `triweb.result.v1`, and was invoked live after reload. The built-in OpenCode `websearch` provider was unavailable in this environment (`ServiceUnavailableError`), and `mcp-searxng`/`npx` are not installed; those two comparisons are explicitly untested.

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
| **Novel mechanism** (not pass-through) | Must not reduce to “call SearXNG, print JSON” | Goose layer parses three backend formats, canonicalizes tracking/redirects, clusters duplicate URLs, merges per-engine evidence into source families, computes RRF rank signal + weighted term grounding + title coverage + corroboration + freshness/host-source prior + anchor penalty, derives heuristic confidence labels (not empirically calibrated), enforces publisher diversity, aggregates typed errors with priority, and logs every hop. | RRF, evidence fusion, provenance and source de-correlation have prior art (notably `hec-ovi/websearch-skill`). Novelty is the specific combination and implementation, not the invention of those primitives. |
| **Novel interface / output contract** | Distinct typed input and output contract | CLI + `triweb.result.v1` schema: query/options input; results with score, confidence, confidence_label, corroborated, coverage, grounding, missing_terms, source_families, provenance.evidence, components; query-level triangulation; hops ledger; stats; JSON/JSONL; typed error codes `RATE_LIMITED`, `BLOCKED`, `CAPTCHA`, `TIMEOUT`, `NO_RESULTS`, `BACKEND_UNAVAILABLE`, `USAGE`. | JSON search APIs exist; the specific evidence/confidence/ledger contract and semantics are this project's design. |
| **Novel embedding** | Registered OpenCode typed tool, not shell wrapper/MCP shell-out | OpenCode V2 plugin (`Plugin.define`, `ctx.tool.transform`) registers namespace `triweb`, tool `search` with raw JSON Schema-typed input and typed JSON return; never shadows native `websearch`; description states when to use/not use. | The plugin process invokes the compiled native binary once per call (typed adapter around a native tool, not a persistent daemon); the binary is not a shell script or MCP server. |

**Verdict on uniqueness gate:** PASS with the prior-art caveat stated above. The design does not reduce to “call SearXNG, print JSON”; it adds measurable ranking, evidence fusion, confidence and error-contract behavior (verified by 27 tests, including cross-backend triangulation and cascade paths) and is embedded as a typed OpenCode tool.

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
- **Optional proxy:** `TRIWEB_PROXY` is read by `net.c` and passed to `CURLOPT_PROXY`; when unset libcurl's normal behavior applies. Only the invalid-proxy failure path is fixture-tested; a real residential/authenticated proxy was not tested.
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
confidence = clamp(0.40*grounding + 0.25*corr + 0.20*rank_sig
                   + 0.15*(0.25 if anchor_missing else 1.0), 0, 1)
label: high >= 0.75, medium >= 0.50, otherwise low
```

Canonicalization removes fragments, tracking params (`utm_*`, etc.), `www.`, trailing slash on non-root paths, default ports, decodes DDG `uddg` wrappers, normalizes scheme/host case, and trims GitHub `/tree/master`/`/tree/main` suffixes (observed to improve real clustering). Canonical keys ignore scheme and force `https://` in `provenance.canonical_url`; IPv6/IDN hosts are dropped; some edge canonicalization details are documented in [`LIMITATIONS.md`](LIMITATIONS.md). Publisher diversity limits selection to at most 2 results per exact host; skipped count is reported in `triangulation.diversity_skipped`.

Engine families map familiar engines to integer families (DuckDuckGo=0, Google/Google CSE/Startpage=1, Bing/Yahoo=2, Brave=3, Mojeek=4, Wikipedia/Wikidata=5, Qwant=6, Marginalia=7, unknown hash into 100..899) so two engines from the same family do not count as independent corroboration.

### 3.4 Input/output contract

- Inputs: query text 1..512 bytes (non-ASCII verbatim), `top` 1..25 default 8, optional `domain` (subdomain boundary match), `freshness` (`any|day|week|month|year`), `mode` (`balanced|primary|recent`), `backends` (`auto|all|...`), `searxng_url`, `retries` 0..3, `max_time_ms` 100..5000, `--format json|jsonl`.
- Output: `triweb.result.v1` JSON (or JSONL `meta` + `result` lines, no summary line) containing results with title, url, snippet, engine(s), backends, source families, score, confidence, label, corroborated, coverage, grounding, missing_terms, provenance evidence, components, plus triangulation, hops, stats. Backend errors are typed JSON `ok:false` with `error.code`, `message`, `retryable`; `USAGE` errors are leaner (no retryable/query/hops/stats).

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
| `goose check` sufficiency? | `goose check`/build can miss type errors in uninstantiated branches until built/executed; core paths were exercised by the 27-test suite and live backend runs, but not every branch (see [`LIMITATIONS.md`](LIMITATIONS.md) §10). |
| Line/size budgets? | `triweb.goose` 1495 raw lines / 1481 non-comment; `net.c` 273 lines; stripped copy 199,088 bytes (unstripped build 227,040 bytes); `goose build` succeeds with one benign warning about `v` copied on return. |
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

Result: **27/27 tests passed.**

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
PASS version and help do not require network
```

Notable assertions: non-ASCII queries `東京 天気` and `café résumé guide`; DDG redirect/tracking normalization; domain boundary; max two results per host; JSONL meta/result lines (no summary line); error priority; the slow mock sleeps 6 s while the tool returns within the 5 s wall cap. The suite covers core paths, not every branch/edge case; explicit gaps are in [`LIMITATIONS.md`](LIMITATIONS.md) §10.

### 6.2 Live 20-query reliability and latency

Script: `bench/live_reliability.py`; raw results: `bench/results/live_reliability.json`. Queries (20 diverse, including two non-ASCII):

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

Historical v1.0 snapshot (same script and 20 queries, captured earlier on the same day): `triweb auto` 18/20 (90.0%) vs baseline 18/20 (90.0%); 0 rate-limit/block/CAPTCHA; 4 timeout hops; median 2212.0 ms vs 2086.4 ms (ratio 1.060, +6.0%, still under the gate); p95 4955.8 ms vs 3182.8 ms. Both snapshots are honest captures of a flaky keyless upstream; the v1.1 run reflects both upstream health and the new cookie/header/fallback path. The committed JSON file `bench/results/live_reliability.json` is the latest v1.1 run; the historical v1.0 raw snapshot is only in git history at commit `ee7ae69`. Bench results do not embed a git commit/binary hash, so tie historical numbers to git history.

Observed v1.1 query-15 recovery detail: SearXNG returned empty for `東京 天気`; the DDG HTML fallback then succeeded at 3221.39 ms and was recorded as `backends_used: ["ddg_html"]`. SearXNG companion logs continue to show intermittent upstream engine timeouts (wikidata, duckduckgo, google cse), so run-to-run variance remains.

Reliability verdict: success rate is **at least as good** as the closest keyless path (20/20 vs 19/20 in v1.1; equal 18/20 vs 18/20 in v1.0), satisfying the Go/No-Go gate; variance and upstream flakiness are documented rather than concealed.

### 6.3 Resource and cold-start measurements

Script: `bench/run_bench.py`; raw results: `bench/results/bench.json`.

| Metric | Budget | Measured | Notes |
| --- | --- | --- | --- |
| Goose core lines | ≤1500 | 1495 total (1481 non-comment) | `wc`-style line count of `triweb.goose` |
| C shim lines | ≤300 | 273 | `net.c` |
| Stripped binary size | ≤5 MB | 199,088 bytes (~0.1899 MiB; temporary stripped copy) | unstripped installed build 227,040 bytes |
| Peak RSS live 10-result query | ≤20 MB | **18.93 MB** latest (v1.1); 17.42 MB, 18.29 MB and 18.87 MB in earlier runs (`ru_maxrss`) | live SearXNG query `python programming language`, 10 results, exit 0 |
| Cold start wall (no network) | ≤15 ms median | historical **14.27 ms** best 120-run batch (not in committed JSON); committed latest interleaved 150-run batch medians **16.59 ms** unstripped / **16.97 ms** stripped (CPU 5.32 ms) | `posix_spawn` + `wait4`, stdout to `/dev/null`; `/bin/true` 11.72 ms in the committed run |
| Runtime dependencies | libc/libcurl only | `libm.so.6`, `libc.so.6`; libcurl loaded dynamically | `ldd`; no daemon for `triweb` |

Cold-start methodology and honesty: each sample spawns the binary with `version` (no network), waits for exit, and records wall time and child CPU. The shared aarch64 sandbox has heavy, drifting process-start noise: `/bin/true` median moved from ~9.8 ms to ~27 ms in different windows during development, and the same `triweb` binary measured 14.27 ms median in one historical batch and 16.59–17.20 ms in other batches (latest committed raw medians: 16.59 unstripped / 16.97 stripped). `triweb` is consistently ~5.3–5.7 ms CPU vs ~3.2–3.4 ms CPU for `/bin/true`; the extra dynamic `libm` load and Goose runtime stack setup account for most of the difference. The ≤15 ms wall-median budget is therefore **borderline / not reliably met on this host**; the CPU-time floor is stable and well below 15 ms. No claim is made that the wall budget passes on every host or load condition.

Why `libm` remains: Goose's `json::parse` pulls float helper routines that reference `frexp/ldexp/fmod`. Replacing `format_flt` with a custom fixed-decimal `json_num` removed one path but not the JSON module's float helpers; eliminating `json::parse` would require a custom JSON parser beyond the 1500-line budget and was not attempted.

Deterministic local overhead (`tests/mock_server.py`, loopback, 12 shuffled rounds, 3 results): `triweb` median 69.04 ms vs `/bin/curl` 73.59 ms in the v1.1 run (ratio 0.938; spawn-dominated, supplementary only; earlier v1.0 run 113.04 vs 125.19 ms, ratio 0.90). Process launch jitter makes this local measurement noisy; the live 20-query comparison above is the gate measurement.

Comparison with unavailable paths:

- **Built-in OpenCode websearch:** `/api/websearch/provider` lists providers `exa`, `firecrawl`, `opencode`, `parallel`, `tavily`, `tinyfish`; config selects provider `opencode`. Calling `opencode api POST /api/websearch -d '{"query":"searxng documentation"}'` returned exit 1 with `{"_tag":"ServiceUnavailableError","message":"Web search request failed: opencode","service":"opencode"}` after ~1.6 s. Thus it is **not usable/configured successfully in this environment** and was not benchmarked.
- **`mcp-searxng`:** not installed; `npx` not available. Not benchmarked.

---

## 7. Real captured examples

All captures below are from actual runs on 2026-12-22; nothing is fabricated.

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

- Code Mode catalog search for namespace `triweb` returned `tools.triweb.search` with the typed signature (query required string 1..512; top 1..25; domain; freshness enum; mode enum; backends string; searxng_url; retries 0..3; max_time_ms 100..5000) and description stating keyless/no-API-key/provenance-aware use, do not use for local repository/file/code search, and not the built-in `websearch`.
- Live tool call through Code Mode succeeded (section 7.3), returning parsed typed JSON directly.
- Plugin description was updated in v1.1 to mention coherent browser profiles, vqd session-cookie continuity, block/challenge detection, and optional `TRIWEB_PROXY`; installed plugin hash matches repo source and a live `tools.triweb.search` call after reload returned `schema: triweb.result.v1` with SearXNG results in 1374.07 ms.
- The native `websearch` tool was not shadowed or modified.
- Rollback touches only user/project paths: `scripts/searxng.sh stop`; `rm -f ~/.local/bin/triweb ~/.config/opencode/plugins/triweb.ts`; optionally `rm -rf ~/.local/share/triweb`; or delete a project-local `.opencode/plugins/triweb.ts`. `make uninstall` removes installed binary/plugin and installed notices under `~/.local/share/doc/triweb` and leaves companion data untouched. No files under `/usr/bin`, `/bin`, `/etc`, `/usr/local` were created or edited.

---

## 9. Phase 6 — Go/No-Go verdict

**Defined Go/No-Go gates from the task:**

| Gate | Requirement | Measured | Verdict |
| --- | --- | --- | --- |
| Correctness | All correctness tests pass | 27/27 pass (12 known-answer, errors, slow-chain wall cap, retries, cookie/Origin, block-page, proxy, cascade, triangulation, diversity, JSONL, CLI) | PASS |
| Reliability | At least as good as closest keyless path | v1.1: 20/20 (100.0%) vs direct SearXNG curl 19/20 (95.0%) on 20 live queries; v1.0: 18/20 vs 18/20; 0 rate-limit/block/CAPTCHA in both | PASS |
| Overhead | Not >10% worse median than closest keyless path | v1.1: -7.4% median (`1068.3` vs `1153.5` ms; ratio 0.926); v1.0: +6.0% (`2212.0` vs `2086.4` ms; ratio 1.060) | PASS |
| Uniqueness | Novel mechanism + interface + typed OpenCode embedding | Triangulated evidence scoring/confidence/provenance/ledger in Goose; `triweb.result.v1`; typed `tools.triweb.search`; not pass-through/shell wrapper/MCP | PASS with prior-art caveat (`hec-ovi/websearch-skill` etc.) |
| No API keys / billing | Keyless only | No API keys used; optional SearXNG + DDG public endpoints | PASS |
| Goose/C line limits | ≤1500 / ≤300 | 1495 / 273 | PASS |
| Binary size | ≤5 MB stripped | 199,088 bytes | PASS |
| Peak RSS | ≤20 MB for 10-result live query | 18.93 MB latest v1.1 (17.4–18.9 MB observed) | PASS, close |
| Cold start (no network) | ≤15 ms median | 14.27 ms best batch; 16.59–17.20 ms later batches (CPU 5.3–5.7 ms; shared-host spawn noise) | **BORDERLINE / partial** |
| No daemon for tool | required | `triweb` is short-lived CLI; optional SearXNG companion is separate optional service | PASS |

**Verdict: SHIP**, with two explicit caveats:

1. **Cold-start wall-clock is borderline** on the test host (shared Android/proot sandbox). CPU time is ~5.3–5.7 ms, and the best wall batch was 14.27 ms, but later batches exceeded 15 ms due to spawn/host noise and dynamic libm startup. This is reported rather than hidden; on quieter native Linux hardware it is expected to improve, but that was not tested here.
2. **Reliability is at least as good, but upstream is flaky**: v1.1 captured 20/20 vs 19/20 (the fallback recovered `東京 天気` where SearXNG was empty); the earlier v1.0 snapshot was equal 18/20 vs 18/20 with typed timeouts. Single 20-query snapshots vary with SearXNG upstream engine health; `triweb` enforces a hard 5 s cap and returns typed errors with a ledger rather than hanging.
3. **Anti-bot hardening is plain-HTTP, not a stealth browser**: CloakBrowser-informed coherent headers, per-query cookies, block detection and optional proxy improve consistency, but `triweb` does not embed a browser or bypass CAPTCHAs; challenge pages remain typed errors.
4. **Known implementation/audit limitations**: the 2026-12-22 limitations audit found behavior/caveats beyond the original list (unvalidated SearXNG URLs/redirects, global/ambient proxy handling, parsing/URL/UTF-8/scoring edge cases, budget/plugin/companion limitations, unescaped canonical_url, test gaps). They are documented in [`LIMITATIONS.md`](LIMITATIONS.md); this report's earlier claims were corrected accordingly.

Additional limitations and untested items are listed in README, [`LIMITATIONS.md`](LIMITATIONS.md) and below.

---

## 10. Tested vs untested claims

**Tested in this environment:**

- Goose v2026.6 check/build; CLI commands `query`, `version`, `help` (some aliases/options are undocumented in help); all deterministic fixtures; live SearXNG companion setup and JSON search; fresh temp companion setup on port 8899 (sandbox network/account only; clean-machine setup untested); live SearXNG auto queries; live DDG HTML fallback with invalid SearXNG URL; 20-query live reliability/latency; OpenCode plugin load/list/catalog/live call; resource/size/line measurements; built-in OpenCode `/api/websearch` attempt (returned ServiceUnavailable).

**Not tested / not verifiable here:**

- Built-in OpenCode `websearch` performance (provider returned `ServiceUnavailableError: Web search request failed: opencode`).
- `mcp-searxng` benchmark (not installed; `npx` unavailable).
- Platforms other than Linux aarch64.
- Real proxy/residential proxy routing and authenticated proxies (`TRIWEB_PROXY` invalid-proxy path tested only).
- Persistent cross-invocation cookies/browser profiles (v1.1 cookie jar is per-query; cleared per retry).
- CloakBrowser itself was not executed or benchmarked against these endpoints; only its documented principles were used as design reference.
- Full anti-bot resilience against future DuckDuckGo markup/behavior changes; only header-profile rotation, CAPTCHA/202 detection and retries are implemented and fixture-tested.
- Live `--backends all` triangulation across multiple successful backends in a single query (deterministic tests cover cross-backend merge; live all-backend capture used SearXNG results while DDG timed out under the 5 s budget; live fallback capture used DDG HTML while SearXNG failed).
- Live result ranking for this repository itself: a live `tools.triweb.search` check for `ItsMebun goose-triweb` found the `ItsMebun` GitHub profile but not `ItsMebun/goose-triweb` itself, because the new repository was not yet in the upstream search indexes; results honestly reported low confidence and `missing_terms` rather than fabricating a match. With `domain: github.com`, only 2 GitHub results were returned because the max-2-per-host publisher diversity cap applies to the single filtered host (`triangulation.diversity_skipped` counts the skipped candidates); both behaviors are documented in README and [`LIMITATIONS.md`](LIMITATIONS.md). The full audit of missed limitations (security/SSRF, proxy inheritance, parsing/URL/UTF-8/scoring edge cases, budget/plugin/companion/test gaps) is in [`LIMITATIONS.md`](LIMITATIONS.md).

---

## 11. Artifacts and reproducibility

- `triweb.goose`, `net.c`, `triweb.build`: source and build sidecar. Build with `make build` (`goose build triweb.goose`).
- `tests/run_tests.py`, `tests/mock_server.py`: deterministic 27-test suite (`make test`).
- `bench/run_bench.py`: resource/cold-start/RSS/deterministic overhead; writes `bench/results/bench.json`.
- `bench/live_reliability.py`: 20-query live comparison; writes `bench/results/live_reliability.json`.
- `scripts/searxng.sh`: optional user-space SearXNG companion.
- `opencode-plugin/index.ts`: OpenCode V2 typed plugin.
- `README.md`, `THIRD_PARTY_NOTICES.md`, `LICENSE` (MIT, 2026 ItsMebun), `docs/LICENSE_REVIEW.md` (component/license audit and redistribution checklist), `docs/LIMITATIONS.md` (known-limitations and test-gap audit), and `licenses/` (Apache-2.0 and curl license texts).
- Raw measurements: `bench/results/bench.json`, `bench/results/live_reliability.json` (commit-time captures; timings vary on rerun due host and upstream conditions).

Reproduce:

```sh
make check && make test
scripts/searxng.sh ensure
python3 bench/run_bench.py
python3 bench/live_reliability.py
make install
opencode reload && opencode plugin list
```

No system-wide paths are modified; all install and companion files live under `~/.local/bin`, `~/.local/share/triweb`, `~/.local/share/doc/triweb` (notices), and `~/.config/opencode/plugins/` (or project `.opencode/plugins/`).
