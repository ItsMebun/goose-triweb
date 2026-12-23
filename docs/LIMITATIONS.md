# triweb — Known limitations and audit notes

**Audit date:** 2026-12-22; **v1.2 update:** 2026-12-23
**Scope:** repository source (`triweb.goose`, `net.c`, plugin, scripts, tests, benchmarks), CLI behavior checked against local mocks, documentation claims, license/attribution files, and the observed runtime environment. The 2026-12-23 update adds v1.2 extraction, persistent cache, confidence calibration, expanded source-family aliases and advanced-benchmark caveats.
**Status of this document:** an honest inventory of known limitations, implementation caveats and test gaps. This is **not** a claim that the list is exhaustive; it supplements the shorter summaries in [`../README.md`](../README.md) and [`REPORT.md`](REPORT.md).

Several items below are behavioral limitations or known implementation bugs, not just documentation caveats. They are reported rather than hidden so callers can judge whether `triweb` fits their use case.

---

## 1. Security and untrusted-input limitations

### 1.1 Unvalidated SearXNG URLs, result URLs and redirects (SSRF surface)

- `--searxng-url`, `SEARXNG_URL`, `TRIWEB_SEARXNG_URL` and `searxng.url` are accepted as base URLs without scheme, host or path validation. A whitespace-only value can become a relative `/search?...` request. Base URLs containing existing query parameters or fragments are joined naively (query appended after the fragment, only a trailing `/search` suffix check), producing malformed request URLs.
- `net.c` enables redirect following (up to 5 redirects) and does not restrict protocols or destination hosts with `CURLOPT_PROTOCOLS`/`CURLOPT_REDIR_PROTOCOLS` or an allowlist. Callers that pass an untrusted URL can therefore direct requests to loopback, private-network or metadata endpoints reachable by libcurl.
- `--extract N` fetches result URLs returned by search backends through the same transport, including redirects and the global proxy. Search results are untrusted input; a hostile/poisoned result can point at loopback, private-network or metadata endpoints reachable by libcurl. There is no per-page host allowlist or private-address block.
- Only pass SearXNG URLs you trust (normally your own local companion), and be careful enabling `--extract` on untrusted networks/sources.

### 1.2 Hidden backend endpoint override variables

- The production binary reads `TRIWEB_DDG_VQD_URL`, `TRIWEB_DDG_HTML_URL` and `TRIWEB_DDG_LITE_URL` to override the DuckDuckGo endpoints (used for mock/live testing). They are not listed in `triweb help`; setting them redirects DuckDuckGo traffic to arbitrary endpoints. These values are also mixed into the persistent cache key.

### 1.3 Proxy behavior is global and inherits ambient settings

- When `TRIWEB_PROXY` is unset, `net.c` does not clear libcurl's normal proxy environment handling, so ambient `http_proxy`, `HTTPS_PROXY`, `ALL_PROXY` and `NO_PROXY` variables can still apply.
- When `TRIWEB_PROXY` is set, `net.c` calls `CURLOPT_PROXY` but does not clear libcurl's ambient `NO_PROXY`/`no_proxy`. With common settings such as `NO_PROXY=127.0.0.1,localhost,::1`, a local loopback SearXNG companion is bypassed while direct DDG backends and `--extract` page fetches use the proxy; if `NO_PROXY` is unset the proxy applies to every request, including loopback. There is no per-backend bypass or separate search-engine/localhost proxy setting.
- SearXNG fetches its upstream engines server-side from the SearXNG host's region; triweb's `TRIWEB_PROXY` does not change that upstream egress. Geographic proxy measurements must therefore use triweb's direct DDG backends (or a remotely hosted SearXNG instance), and a local SearXNG query through `TRIWEB_PROXY` must not be attributed to the proxy region.
- There are no dedicated proxy-auth options; credentials must be embedded in the proxy URL. Authenticated/residential proxy routing was not live-tested.
- The persistent cache key includes `TRIWEB_PROXY` when set, but not ambient proxy variables used when it is unset.

### 1.4 Output escaping, ledger contents and untrusted results

- `provenance.canonical_url` is emitted with raw bytes inside a JSON string rather than through the JSON string escaper. A result URL containing `"`, `\`, newline or control bytes can produce invalid JSON or break the output contract. (Other fields such as title/url/snippet/page text use the JSON string writer.)
- Search result titles, snippets and `--extract` page text are untrusted third-party content. `triweb` returns them as data; it does not sanitize or summarize them, and page text is raw remote content. Callers should treat both snippets and extracted page text as untrusted input (prompt-injection hygiene is the caller's responsibility).
- Hop-ledger `url` fields include the request URL (capped at 420 bytes), including the user's query text, extracted result URLs and any credentials embedded in a configured SearXNG base URL. `searxng.url` file contents are echoed without extra validation. `--extract` adds one hop per page attempt (backend `"page"`, stage `"extract"`). Treat `hops` as sensitive if queries or endpoint credentials are sensitive.
- Cache files under `~/.cache/triweb` (or a configured directory) contain the full successful response JSON, including queries, result data and any extracted page text. They are private local files, not encrypted, and should be treated as sensitive; remove them if queries/results are sensitive.

---

## 2. Transport and network limitations

### 2.1 TLS and HTTP policy are fixed

- TLS certificate verification is hardcoded on (`CURLOPT_SSL_VERIFYPEER=1`, `VERIFYHOST=2`). There is no option for a custom CA bundle, client certificate, or disabling verification.
- Transport classification distinguishes curl/TLS failures internally, but the Goose layer maps all non-timeout transport failures to `BACKEND_UNAVAILABLE`. TLS/certificate failures are therefore retryable and their detail is only in the hop `message` (`curl error N: ...`).
- Only HTTP status 200 is treated as success. 202 -> `CAPTCHA`, 403 -> `BLOCKED`, 429 -> `RATE_LIMITED`, 408/5xx -> timeout/unavailable; other statuses (201, 204, 3xx without redirect, 400, 401, 404, 410, 451, etc.) map to generic `BACKEND_UNAVAILABLE`. 403/429 are mapped as block/rate regardless of which backend returned them. Extraction uses the same status mapping for each page, with failures reported in `page.error` rather than failing the search.
- The final URL after redirects is not returned by `net.c`; only the final HTTP status and accumulated headers are returned. Redirect targets are not recorded in the hop ledger.
- The hop ledger stores a numeric `transport` value internally but does not emit it in JSON hops; transport/error detail appears in `message`.

### 2.2 Size and length caps

- Request URL length over 8192 bytes fails as an invalid URL.
- Search response headers are capped at 64 KB and response bodies at 2 MB (`MAX_BODY`, passed by Goose). Exceeding either aborts the transfer and becomes generic retryable `BACKEND_UNAVAILABLE`, not a distinct too-large error.
- Full-page extraction uses a smaller 512 KiB response-body cap (`MAX_PAGE_BODY = 524288`) and the same 64 KB header cap; exceeding the body cap aborts the page fetch as a page failure. Extracted text is capped at 2000 bytes (`MAX_EXTRACT`), and page error text at 200 bytes.
- Result URLs longer than 2048 bytes are silently truncated. `page.url` and hop URLs are capped at 420 bytes.
- The 2 MB search-body cap is ample for normal search pages but can truncate pathological/large responses. The 512 KiB page cap means large real-world HTML pages can fail extraction or lose content.

### 2.3 Connection reuse and timeout caveats

- Each request (search or extraction) creates a fresh libcurl easy handle; there is no keep-alive/connection reuse or persistent cookie store across requests/invocations. The persistent search cache is a response cache, not a connection/cookie cache.
- `CURLOPT_NOSIGNAL` is set with libcurl's synchronous resolver behavior, so DNS resolution can exceed a nominal request timeout in some environments.
- The C shim has a partial-load edge case: `curl_lib` is assigned before all `dlsym` symbols are checked, so a missing symbol can leave a non-NULL handle with null function pointers on a subsequent call. `curl_global_init`/`curl_global_cleanup` are not called explicitly, `easy_setopt`/`curl_slist_append` return values are ignored, and hardcoded libcurl ABI constants/only two library names (`libcurl.so.4`, `libcurl-gnutls.so.4`) limit portability. It has worked in the tested Linux aarch64 environment.

---

## 3. Backend, parsing and anti-bot limitations

### 3.1 SearXNG parsing

- Only the first 80 items in SearXNG's `results` array are examined; later results are silently ignored (and invalid-URL items count toward the 80).
- A `results` value that is `null`, a string or an object is treated as valid-but-empty (`NO_RESULTS`); missing `results` or invalid JSON becomes `BACKEND_UNAVAILABLE`.
- `publishedDate` is only parsed when it matches the expected string/year form; a numeric year such as `2026` is ignored (`published_year: null`).
- Results with no valid `engines` entry and an empty/missing `engine` are silently dropped. SearXNG top-level `unresponsive_engines`/diagnostics are ignored.
- Multiple engines on one SearXNG result that map to the same source family are deduplicated to one evidence entry for that `(cluster, backend, family)`, despite the general "one evidence record per engine" wording. Evidence is per engine-family per backend in practice; see §10.4 for the alias heuristic.
- `TRIWEB_DATA_DIR` is used by the companion script, but the binary only discovers `$HOME/.local/share/triweb/searxng.url`. A custom data directory requires setting `SEARXNG_URL`/`TRIWEB_SEARXNG_URL` or `--searxng-url` explicitly.

### 3.2 DuckDuckGo HTML/Lite extraction is heuristic

- DDG HTML/Lite parsers recognize specific class/marker patterns and are fixture-tested heuristics, not a browser engine.
- Valid HTML shells (`<html`, `<!doctype`, `<table`, `<div`) with zero parsed results are classified `NO_RESULTS`, not `BACKEND_UNAVAILABLE`; changed or malformed-but-wrapper-valid pages can therefore be treated as an empty result and not retried. (Earlier wording claiming severely changed pages are always `BACKEND_UNAVAILABLE` was inaccurate.)
- CAPTCHA detection flags any body under 8000 bytes containing the substring `captcha` case-insensitively, even without other challenge markers. Block markers are only checked when zero results parse; a page that parses any result is treated as success even if block markers are also present. Common "Just a moment..." Cloudflare challenge text is not in the marker list. The `vqd` response checks CAPTCHA markers but not block markers.
- HTML attribute extraction searches attribute names as raw substrings (e.g. `data-href` can match `href`), splits tags at the first `>`, and does not decode HTML entities in attribute values. `clean_text` supports only a small, case-sensitive set of named entities and drops text after an unmatched `<`.
- `vqd` extraction is case-sensitive and accepts only `[A-Za-z0-9_-]`; unusual token formats can fail.
- DDG result parsing has no result-count cap beyond the 2 MB body cap, and repeated substring scans can be slow on hostile bodies. Invalid/relative result URLs are dropped; DDG rank counting only increments for accepted results, compacting ranks relative to SearXNG's original indices.

### 3.3 Cookies, profiles and retries

- The per-query cookie jar is implemented only for DDG HTML: it captures `Set-Cookie` from the `vqd` response and sends the first `name=value` pair to the HTML POST. Cookie attributes (`Domain`, `Path`, `Secure`, `Expires`) are ignored, duplicate names are not deduplicated, headers from redirect responses are also scanned, and DDG Lite neither captures nor sends cookies.
- Browser header profiles contain fixed hardcoded UA strings (Chrome 159 / Firefox 147 / Safari 26) and `Accept-Language: en-US`. There is no custom UA/header option. SearXNG requests use a static `User-Agent: triweb/1.0 ...` and do not rotate profiles. Page extraction sends its own fixed `User-Agent: triweb/1.2 ...` and does not use the browser profiles or cookies.
- DDG HTML selects its first profile from the query hash and rotates by attempt; DDG Lite selects by attempt only (not seeded by query). With `--retries 3` (4 attempts), profile rotation wraps and attempt 4 repeats attempt 1's profile.
- Retries happen immediately: there is no backoff, jitter, or `Retry-After` handling. `BACKEND_UNAVAILABLE` retries include parse failures, 404 and oversized responses. When fewer than 250 ms remain, retrying silently stops without recording a skipped-retry hop.
- Error metadata is inconsistent: `BLOCKED` is retried but top-level `error.retryable` is `false`; `TIMEOUT` reports `retryable: true` but is not retried. For non-`NO_RESULTS` failures the top-level message is generic; per-backend detail is in `hops[].message`.

### 3.4 Region, language and safesearch

- SearXNG requests hardcode `language=en&safesearch=0`.
- DDG HTML/Lite requests hardcode `kl=us-en`; safesearch is not explicitly passed to DDG (upstream default applies).
- There are no CLI/plugin options for language, region or safesearch. This is an English-oriented tool with non-ASCII query pass-through.

---

## 4. Budget, timing and concurrency

- The wall-clock deadline covers network request timeouts, the check between backends and per-page extraction timeouts (each page request gets 1800 ms, clamped to the remaining budget, and extraction runs after selection). It does not cover parsing, clustering, scoring, selection, HTML stripping/text extraction or JSON serialization after responses arrive. `stats.elapsed_ms` is recorded before final output serialization/writing, so it can understate total process wall time.
- If the search phase consumes most of the wall budget, `--extract` pages can fail quickly with timeout/"wall-clock budget exhausted" rather than extending beyond `--max-time`. Page extraction is sequential, so many pages can also consume the remaining budget.
- A persistent cache hit short-circuits after query analysis and before backend/page requests, and replays the cached body including its prior `stats.elapsed_ms`/hop ledger; it has no fresh wall-time guarantee and does not update timing to the cache lookup.
- Low `--max-time` values can be exceeded by fixed process/JSON overhead despite the deadline subtraction (for example, a 100 ms budget can produce ~150–205 ms total wall time). There is no sub-100 ms guarantee.
- Per-request timeouts are hardcoded: SearXNG 3400 ms, DDG `vqd` 2200 ms, DDG HTML POST 2200 ms, DDG Lite 1800 ms (clamped down to remaining budget), extraction 1800 ms per page (clamped down to remaining budget). A 5000 ms budget cannot give SearXNG more than 3400 ms in one attempt.
- `--backends all`/explicit lists are executed **strictly sequentially**, not in parallel "fan-out"; a slow first backend can consume the remaining budget before later backends run. The README's "fan-out" wording describes merging selected backends, not concurrent requests.
- No daemon exists for `triweb`. A persistent JSON search cache does exist (default enabled, see §10.2), stored as local files with no locking; concurrent invocations are independent processes but may share the cache directory, race on the same cache entry (last writer wins) and share the optional SearXNG companion (fixed port/PID/log assumptions below). No verbose/progress logging is written to stderr; diagnostics are only in the JSON hop ledger.

---

## 5. URL, domain, query and scoring limitations

### 5.1 URL canonicalization and host handling

- Scheme is ignored in canonical cluster keys and `provenance.canonical_url` is forced to `https://`, while the displayed `url` keeps the first raw scheme. `http://` and `https://` variants merge, and ports 80/443 are stripped without checking the scheme combination (e.g. `http://host:443`).
- GitHub normalization blindly strips a trailing `/tree/main` or `/tree/master` on exact `github.com`; other branches (`/tree/develop`, `/blob/main/...`) are left alone. Edge paths can collapse unexpectedly.
- `uddg` unwrapping finds the first `uddg=` substring anywhere and percent-decodes the whole target (without turning `+` into spaces); empty/short values can leave wrappers. Tracking-parameter removal is a fixed list (`utm_*`, `ref`, `fbclid`, `gclid`, `mc_cid`, `mc_eid`, `igshid`, `yclid`, `msclkid`, `_ga`, `spm`, `rut`, `si`); other tracking keys such as `gclsrc`, `dclid`, `srsltid` remain. Bare query segments with no `=` are dropped, fragments are always removed (including hash-routed pages), and query parameter order/path encoding/dot segments are not normalized.
- IPv6 literal hosts (brackets) and non-ASCII/IDN hosts are rejected by canonicalization/domain normalization, so such results or domain filters can be silently dropped. Host validation is permissive in other respects (underscores, trailing dots, loose port checks); userinfo in result URLs is stripped from output/canonical host.
- `--domain` both appends ` site:domain` to backend queries and post-filters results. The query rewrite can alter upstream results; post-filter rank compression differs by backend (DDG accepts-count, SearXNG original index), trailing-dot hosts can mismatch, and there is no domain length cap.

### 5.2 UTF-8 and text handling

- The query limit is 512 **bytes**, not 512 Unicode characters. A JSON-schema-valid string with fewer than 512 characters can exceed 512 bytes (e.g. ~171 CJK characters) and fail with `USAGE`.
- Response `Content-Type`/charset is ignored; bodies are treated as bytes/UTF-8. The JSON string writer does not validate UTF-8, and byte-cap truncation can leave invalid UTF-8/partial code points at string boundaries. Unicode case folding is ASCII-only; only a few named HTML entities are decoded; surrogate code points are not rejected by the UTF-8 encoder. Extracted page text avoids splitting a UTF-8 continuation byte at the 2000-byte cap, but pages are still treated as raw bytes (no charset decoding).

### 5.3 Query analysis

- Query analysis caps unique terms at 32; later terms are silently omitted from `analyzed_terms`, coverage, missing-term analysis and anchors.
- Tokenization is byte/ASCII oriented: accented uppercase/lowercase differences are not folded, and CJK text without spaces is treated as long contiguous byte tokens. Stopwords are English-only.
- Quotes toggle anchoring but do not perform phrase matching; an unmatched quote anchors the remainder. A whitespace-only or punctuation-only query can yield zero analyzed terms, `coverage`/`grounding` = 1.0 and inflated confidence for arbitrary results (the v1.2 calibration table maps high raw confidence only to its 0.754 plateau, but that still crosses the `high` threshold).

### 5.4 Scoring, confidence and freshness

- The "source prior" is computed from **hostname patterns** (`wikipedia.org`, `.gov`, `.edu`, `github.com`, `.github.io`, `docs.*`, `developer.*`, etc.), not from source/engine family. It is easy to spoof or overbroad (e.g. `docs.evil.com`, `foo.gov`, any `*.github.io`).
- `confidence_raw` is a deterministic weighted heuristic:
  `clamp(0.40*grounding + 0.25*corr + 0.20*rank_sig + 0.15*anchor_factor, 0, 1)`. It is not itself an empirically calibrated probability; a single-family rank-1 result with full grounding can reach raw 0.75 ("high" under the old heuristic labeling).
- v1.2 retains `confidence_raw` (also in `components.confidence_raw`) and produces `confidence` by mapping raw confidence through an embedded 9-knot monotonic piecewise-linear lookup table fit on a **synthetic deterministic local dataset** (59 fixtures, 633 labeled returned rows, including 15 deliberately strong-distractor queries). Labels use calibrated thresholds: `high >= 0.75`, `medium >= 0.50`, otherwise `low`. Raw-confidence equivalents are medium >= 0.7482 and high >= 0.7556. The table plateaus at **0.754** (the last isotonic block posterior mean rounded to 4 decimals), so calibrated confidence never exceeds 0.754 and `high` is only reachable at that plateau. This is dataset calibration, **not** broad live-web validation; recalibrate on live labeled data before treating probabilities as real-world correctness rates. See [`../bench/CALIBRATION.md`](../bench/CALIBRATION.md) and §10.3.
- Rank signal saturates at 1.0 for a single top-ranked family.
- Merged clusters take the longest title, longest snippet and first nonzero year independently, so displayed fields can come from different evidence records. Ties depend on cluster/raw insertion order.
- Freshness uses crude year extraction from title/snippet (4-digit year pattern without full boundary validation; numeric `publishedDate` formats can be missed). Unknown year gets freshness 0.45 while a very old known year gets 0.25 (so old can score below unknown); future years are treated as fresh. `--freshness` only sends backend hints/parameters; it is not a hard recency filter.
- Publisher diversity compares exact canonical host only: subdomains, schemes or ports can bypass the max-2 rule, while `publisher` equals the host. Selection can return fewer than `top` results when the cap removes remaining candidates, without an error.

---

## 6. Search scope, pagination and freshness

- No pagination/offset option exists; only the first SearXNG/DDG response page is used (`--top` max 25). No next-page parsing or `pageno` is sent.
- `--extract` fetches at most the top N selected results (N <= 25) and does not follow result pagination or links from those pages.
- Newly created repositories/pages may not be indexed upstream yet. `triweb` reports low confidence and `missing_terms` rather than fabricating matches.
- Engine mapping and stopword/freshness heuristics are English-oriented; result quality still depends on upstream engines and SearXNG health.

---

## 7. CLI, output and OpenCode plugin limitations

### 7.1 Output contract exceptions

- JSONL emits one `meta` line followed by zero or more `result` lines. There is **no** final summary line (earlier docs claiming one were wrong). JSONL also bypasses the persistent search cache (no reads or writes), so `stats.cached` stays `false` in JSONL.
- JSON `stats` includes v1.2 fields `cached`, `cache_ttl`, `extract_requested`, `pages_ok`, `pages_failed`. On a cache hit the response body is replayed with `stats.cached` set to `true` via the unique stats marker, including when `--extract` produced `page` objects (see §10.2).
- Backend-level errors emit `schema`, `ok`, `query`, `results`, `triangulation`, `hops`, `stats` and `error: {code, message, retryable}`. `USAGE` errors are leaner: only `schema`, `ok`, `error: {code, message}`, `results: []` (no `retryable`/query/hops/stats).
- The plugin's own pre-flight errors (`TRIWEB_UNAVAILABLE`, `TRIWEB_OUTPUT_INVALID`) also emit only `schema`, `ok`, `error`, `results` (no `hops`/`retryable`/query envelope). Error codes `TRIWEB_UNAVAILABLE` and `TRIWEB_OUTPUT_INVALID` are plugin-local and not produced by the CLI itself.
- Extra arguments after `help`/`version` are ignored and exit 0. There is no `--verbose`, `--debug` or `--quiet`; stderr is empty in normal/error runs.

### 7.2 CLI parsing details

- Supported but not all shown in `help`: `search` is an alias for `query`; `-q`/`-n`/`-h` short aliases exist; `--query` consumes the following token even if it looks like an option; option/value separation is space-only (no `--opt=value`); `--jsonl`/`--format` follow last-one-wins; a query starting with `-` needs `--` or `--query`. `triweb help` omits `TRIWEB_SEARXNG_URL` and some aliases.
- `--max-time` out-of-range values are rejected by the CLI with `USAGE`; only the plugin clamps them into 100..5000.
- v1.2 flags: `--extract N` accepts integers 0..25 (invalid/out-of-range -> `USAGE`); `--cache-ttl SECONDS` accepts 0..86400; `--no-cache` sets the TTL to 0 (disables read/write); `--refresh-cache` bypasses cache reads but still stores the fresh response if TTL > 0; `--cache-dir` requires a non-empty path. Order matters for `--cache-ttl` vs `--no-cache` (last TTL-modifying flag wins). Environment `TRIWEB_EXTRACT` and `TRIWEB_CACHE_TTL` silently ignore invalid/out-of-range values and keep defaults; CLI flags override env values. `TRIWEB_CACHE_DIR` is ignored if empty. `--cache-dir` is not exposed by the plugin.

### 7.3 OpenCode plugin adapter

- The plugin declares a raw JSON Schema (not Zod) with `query` 1..512 characters; `backends` is an unconstrained string rather than an enum, so invalid values surface as CLI `USAGE` errors. At execute time the plugin manually validates only non-empty query, clamps `max_time_ms` to 100..5000, and truncates/passes `top`/`retries` through without range validation. v1.2 adds optional schema fields `extract` 0..25, `cache_ttl` 0..86400, `no_cache` boolean and `refresh_cache` boolean; the plugin passes numeric `extract`/`cache_ttl` through `Math.trunc` without clamping (out-of-range is rejected by the CLI) and appends `--no-cache`/`--refresh-cache` only for literal `true`. `cache_dir` is CLI/env-only.
- The plugin passes the binary `maxTime + 3000` as process timeout (3000–8000 ms), 16 MB max buffer. Page extraction runs inside that same budget/process timeout; with large `--extract` values the child can exceed the plugin's process timeout or buffer assumptions. If the child is killed/timed out with empty stdout, the plugin reports `TRIWEB_OUTPUT_INVALID` rather than `TIMEOUT` because the killed child has `code=null`.
- Binary discovery precedence is `ctx.options.binary` first, then `TRIWEB_BIN`, then `~/.local/bin/triweb` (the README earlier listed env before option). Overriding `PREFIX` at install time does not change the plugin's default `~/.local/bin/triweb` path; set `ctx.options.binary`/`TRIWEB_BIN` or place the binary at the default path.
- Plugin-origin errors omit `hops`/`retryable`; backend errors are returned intact as JSON. Because the schema limit is characters and the CLI limit is bytes, a schema-valid long/non-ASCII query can still fail with `USAGE`. The plugin result TypeScript type includes optional per-result `page`, but the v1.2 plugin was not live-reloaded/invoked in OpenCode during the documentation pass.

---

## 8. Optional SearXNG companion limitations

- `scripts/searxng.sh` prefers the pinned commit `3d7dbb6a3d56a70ee3126750a152168a9baca078` but falls back to a shallow default-branch clone if the pinned fetch fails, so the companion is not always reproducible from the pin. The fetched checkout is unmodified AGPL-3.0-or-later and is not vendored in this repo.
- `pip --target` installs from upstream requirements without hashes/lock constraints; transitive dependency versions can drift. The companion's dependency directory (35 distributions in the tested environment) is not bundled by this repo. Some packages (e.g. `curl_cffi`) bundle native libraries with their own notices beyond package METADATA; redistributors must inspect bundled wheel licenses, not just METADATA.
- `settings.yml` is only written if absent, so changing `TRIWEB_SEARXNG_PORT` after initial setup can leave the configured port and the URL/PID files inconsistent.
- Health checks probe `$URL/healthz` and can report "already running" for any process answering that URL, independent of whether it is the managed PID or JSON search actually works. The default port 8888 and PID/log files are fixed under the data dir; concurrent instances/collisions are not handled.
- `make install` installs the binary, plugin and license/notice files (`LICENSE`, `THIRD_PARTY_NOTICES.md`, `licenses/` copied to `~/.local/share/doc/triweb` by default), but it does not install `scripts/searxng.sh`; run that from the repository checkout. Manually copying only the plugin/binary does not copy notices. Redistributing a compiled binary should include the Apache-2.0 notice for Goose runtime support code.
- Setting a custom `TRIWEB_DATA_DIR` for the companion does not change the binary's hardcoded `~/.local/share/triweb/searxng.url` discovery path; pass `SEARXNG_URL`/`--searxng-url` if using a custom directory.
- Redistributing a SearXNG checkout modified and exposed over a network triggers AGPL-3.0-or-later source/notice obligations; local personal use of the unmodified companion is a separate process.

---

## 9. Platform, performance and anti-bot scope

- Built/tested only on Linux aarch64 with glibc and `python3`; other platforms/architectures are untested. Building requires Goose v2026.6 on `PATH`; if Goose is not on `PATH`, `make check`/`make build`/`make test` fail even if the prebuilt binary is present.
- Current v1.2 offline memory benchmark (quick mode, 2 repeats per `--top`, 30-result loopback fixture) reports **8.594–8.715 MB** median `ru_maxrss` for `--top` 1..25 (8.684 MB at `--top 1`, 8.715 MB at `--top 25`) via a minimal `python3 -S` launcher (`os.posix_spawn` + `os.wait4`). The live suite on 2026-12-23 (same minimal launcher, live local SearXNG) reported medians **8.617 / 8.615 / 8.617 / 8.735 MB** at `--top` 1/5/10/25 (observed min–max 8.613–8.852 MB). The launcher itself has a ~7 MiB baseline, and Linux `ru_maxrss` is a high-water mark including process/mock-loopback overhead; values vary with host/load and do not measure live page extraction or whole-system memory.
- The earlier v1.1 live 10-result RSS of 17.42–18.93 MB used `wait4` from the heavy benchmark parent process; the parent's resident set inflated the child's inherited `ru_maxrss` (an advanced-suite reading of 23.4 MB was inflated the same way). That method is superseded by the minimal launcher; historical live figures are retained only for provenance and are not directly comparable. Larger pages/backends/extraction can increase memory beyond these captures.
- Cold-start wall time was borderline on the noisy shared host (historical v1.1 best batch 14.27 ms; latest committed v1.1 batch medians 16.59–16.97 ms, CPU ~5.3 ms; `/bin/true` baseline 11.72 ms in the committed run). The 14.27 ms/17.20 ms historical values are not in the currently committed raw JSON (latest v1.1 capture only); they are recovered from report history/git commit history. v1.2 did not re-run cold start; live-tool RSS was re-measured in the 2026-12-23 live suite (medians 8.615–8.735 MB).
- The installed v1.2 binary is unstripped (`295,104` bytes in the tested build); the `264,624`-byte figure is measured on a temporary stripped copy. No default stripped release target is automated in `Makefile`.
- Anti-bot work is plain HTTP: coherent headers, per-query vqd cookies, Origin/Referer, block-page markers, retries and optional proxy. `triweb` is not a stealth browser, does not execute JavaScript, does not solve CAPTCHAs, and cannot guarantee access against future DDG/Cloudflare changes. `--extract` is also a plain HTTP fetch plus basic HTML text stripping, not a browser/renderer. CloakBrowser itself was not executed or benchmarked; only its documented design principles were used.
- Live comparisons for OpenCode's built-in `websearch` and `mcp-searxng` were unavailable in this environment (`ServiceUnavailableError`; `npx`/mcp-searxng absent). Live `--backends all` with multiple successful backends in one query was not captured; deterministic tests cover cross-backend merge. Result ranking for this newly created repo itself was not yet indexed upstream during live checks (v1.1). v1.2 live reliability (20/20 vs curl 20/20), single-day longitudinal (232/240 over one UTC day), live suite, and live page extraction were run on 2026-12-23; calibration remains synthetic-only, no multi-day evidence exists yet, and the offline advanced benchmark suite is still loopback/self-test only (separate live captures are reported in `bench/ADVANCED_BENCHMARKS.md`).

---

## 10. v1.2 feature limitations (extraction, cache, calibration, families, benchmarks)

### 10.1 Full-page extraction (`--extract`)

- `--extract N` fetches at most `min(N, selected_count)` selected results sequentially after result selection; N is 0..25. It does not run concurrently, does not crawl links or pagination, and only attaches a `page` object to the corresponding top results.
- Extraction is a basic HTML text stripper: it removes comments, declarations/processing instructions, `script`/`style`/`noscript`/`template` blocks (an unclosed block strips the rest), removes tags with simple quote handling, decodes a small entity set, collapses whitespace, and counts whitespace-separated words. It is not a readability/boilerplate remover, does not execute JavaScript or CSS, does not decode response charsets, does not parse PDFs or other binary formats, and does not summarize or fact-check page content.
- Binary detection only scans for a NUL byte; other binary/PDF data may pass through the stripper and produce garbled text or fail as no extractable text. `page.content_type` is hardcoded `"text/html"` regardless of the actual response header.
- Per-page request cap is 512 KiB body + 64 KB headers; a 1800 ms timeout clamped to the remaining wall budget; extracted text is capped at 2000 bytes (UTF-8-boundary-safe) with `truncated:true` when the cleaned text exceeded that; `words` counts words in the (possibly truncated) text. Page fetch failure/empty text increments `stats.pages_failed` and sets `page.ok:false` with `page.error` (e.g. `NO_RESULTS: no extractable text`, `BACKEND_UNAVAILABLE: binary page content`, timeout/status error), but does **not** fail the search (`ok` stays true).
- Page requests follow redirects through `net.c` (unrestricted target hosts), honor the global/ambient proxy, send a fixed `User-Agent: triweb/1.2 ...` and do not send DDG cookies or browser header profiles. Status mapping is the search status mapping (only 200 is ok; 202 -> CAPTCHA, 403 -> BLOCKED, 429 -> RATE_LIMITED, 5xx -> BACKEND_UNAVAILABLE, others -> BACKEND_UNAVAILABLE). There is no robots.txt handling, per-host throttling, or private-address filtering (see §1.1).
- Each page attempt logs a hop with backend `"page"` (outside the normal `searxng`/`ddg_html`/`ddg_lite` enum), stage `"extract"`, attempt 1, outcome ok/error. It is not included in `backends_used`/`backends_failed` or triangulation/family counts. `page.url` is capped at 420 bytes and error text at 200 bytes; final redirect URLs are not recorded.
- Fresh extraction sets `page.cached:false`; the field is not set true by a separate page-cache mechanism. On a persistent-cache replay, page text and `page.elapsed_ms` come from the cached response (no refetch); `page.cached` remains `false` while `stats.cached` becomes `true` (see §10.2).
- Extraction was tested against local mock HTML (text, truncation, failure, hop ledger) and live public pages on 2026-12-23: the full live suite (`--extract 2`, 5 queries) extracted 5 pages and failed 5 with `TIMEOUT`, with two page timeouts taking 5162.5 ms and 5391.2 ms despite the 1800 ms per-page setting (total query wall 8185/8374 ms, an observed hard-cap violation); an immediate extract-only retest recorded 5/5 queries ok in 3464–4758 ms wall, 8 pages ok / 2 timeouts (1822.5/2181.1 ms), successful first pages 265–329 words. The full-suite outlier cause was not isolated. There is still no comprehensive live page-quality, charset-decoding or large-page test.

### 10.2 Persistent search cache

- The cache stores the full successful JSON response body (`ok:true`) after serialization and before stdout; failed/error responses are not cached. JSONL mode bypasses cache reads and writes entirely. A cached response includes a successful search even if some pages failed extraction, and includes extracted page text/timings.
- Location precedence is `--cache-dir` > `TRIWEB_CACHE_DIR` > `$HOME/.cache/triweb`. If `HOME` is unset and neither flag/env is set, the path is empty and caching is silently skipped. Directory creation is single-level via `make_dir`: the default path tries `$HOME/.cache` then `$HOME/.cache/triweb`, but a custom/`TRIWEB_CACHE_DIR` path whose parents do not exist fails silently and cache writes are skipped. There is no cache cleanup/eviction beyond overwriting the same key and expiry checks.
- Filename is the FNV-1a 64-bit hex of a key string (`.json`). The key includes binary `VERSION` (`triweb 1.2 ...`), lowercased query text, `domain` as given, lowercased backend selection string, resolved SearXNG URL, `top`, `retries`, `extract` count, freshness/mode, `TRIWEB_DDG_VQD_URL`/`TRIWEB_DDG_HTML_URL`/`TRIWEB_DDG_LITE_URL` overrides and `TRIWEB_PROXY` when set, separated by unit-separator bytes. It does **not** include `max_time_ms`, `cache_ttl`, cache directory, locale/environment settings, or ambient proxy variables when `TRIWEB_PROXY` is unset. Lowercasing means query-case variants share an entry and replay the cached response's original query text/options; changing `--max-time` or ambient proxy does not invalidate within TTL. A 64-bit hash collision could return another query's cached response (theoretical).
- File format is `TRIWEB_CACHE_V1 <expiry_epoch>\n<json>`; TTL is wall-clock seconds (`time()`), so clock changes/skew affect expiry. On read, an entry with wrong/missing prefix, malformed/short data, missing newline, non-integer expiry, expired expiry (`expiry <= now`), or body not starting with `{` is silently treated as a miss (the bad file remains until a successful store overwrites it). Expired entries are not proactively deleted. Cache files are plain local files, not encrypted, and may contain sensitive queries, results and page text.
- `--cache-ttl 0` / `--no-cache` / `TRIWEB_CACHE_TTL=0` disables reads and writes; `--refresh-cache` bypasses reads and still stores the fresh response when TTL > 0; `--no-cache --refresh-cache` still writes nothing because TTL is 0. `TRIWEB_CACHE_TTL`/`TRIWEB_EXTRACT` invalid or out-of-range values are ignored, preserving defaults. Cache writes use an atomic-write helper but there is no inter-process locking; concurrent writers to the same key last-writer-wins, and concurrent directory creation is not coordinated.
- On a cache hit, the body is written to stdout after replacing the unique stats fragment `"cached":false,"cache_ttl"` with `"cached":true ,"cache_ttl"` (same byte length). Because the marker includes the stats-only `cache_ttl` key, it cannot match `page.cached` fields; `stats.cached` becomes `true` and any `page.cached` remains `false`. The cached query/triangulation/hop/stats structures (including prior `stats.elapsed_ms` and `cache_ttl`) are replayed verbatim except that marker replacement; no cache hop is logged (the `cache` stage name exists but is unused), and cache hits do not run backends or extraction.
- Cache contents are only as fresh as the original run within TTL; upstream changes, ranking/scoring/calibration changes or page changes are not seen until expiry/refresh. Because the key includes the binary `VERSION` string, a different version string invalidates entries; a scoring/calibration change that does not change the version string would not.

### 10.3 Confidence calibration

- Calibration uses a **synthetic, deterministic local dataset** (`bench/calibration_dataset.json`, schema `triweb.calibration.dataset.v1`): 59 queries, 218 fixture result rows (71 labeled correct, 147 distractors), 177 query/config runs (`searxng`, `ddg_html`, `all`), 633 labeled returned-result rows (211 per config), 205 observed correct (base rate 0.3239), 15 strong-distractor queries that deliberately rank a multi-family distractor above the expected answer, and 14 fixtures adapted from `tests/mock_server.py` plus newly authored fixtures. It uses a local loopback HTTP mock and **no live internet**; it does not reproduce real search-engine distributions, query intent, spam, recency, localization or markup changes.
- The label rule is binary URL/host membership: correct iff the canonical URL matches `acceptable_urls` (or host matches `acceptable_hosts` when present; case-insensitive, ignoring leading `www.` and trailing slash). `expected_top_*` is tracked separately for top-1 checks. This is not human graded relevance; all 59 fixtures use `acceptable_urls` (the host rule is unused), and a better page not in `acceptable_urls` would be labeled wrong. There are no relevance grades or ranking-quality metrics beyond top-1.
- Fitting is PAVA isotonic regression with a Beta(1,1)/Laplace prior (2 pseudo-observations per block), re-pooled weighted for monotonicity, then simplified to a 9-knot piecewise-linear lookup table (<=9 knots, 4-decimal rounding, endpoints 0 and 1 ensured) embedded in `triweb.goose` and returned by `bench/calibrate.py`. Raw heuristic confidence is retained as `confidence_raw`; runtime output `confidence` uses the lookup table. Platt scaling was evaluated as a comparison baseline but is not used by the binary.
- The full-data isotonic last block posterior mean is 0.753968253968254, rounded to **0.754** in the embedded table; calibrated confidence therefore never exceeds 0.754, and `high` (>=0.75) is only reachable at that plateau. The raw equivalent of medium >=0.50 is >=0.7482 and of high >=0.75 is >=0.7556. Labels are assigned on calibrated confidence. If the raw scoring formula or threshold policy changes, the embedded table/tests and `bench/calibration.json` must be regenerated and reviewed.
- Metrics on this dataset (from `bench/calibration.json`): raw Brier 0.3237 / ECE 0.35239 (worse than the base-rate Brier baseline 0.21897; raw is overconfident); embedded table in-sample Brier 0.16473 / ECE 0.0089 / MCE 0.03428; grouped 5-fold OOF (by `query_id`, seed `20261222`) Brier 0.17031 / ECE 0.05652 / MCE 0.56315; Platt OOF Brier 0.20053 / ECE 0.11986; full isotonic OOF Brier 0.17036 / ECE 0.05565. The OOF gap is large relative to in-sample ECE (0.05652 vs 0.0089) and OOF high-label precision (0.614) is below medium-label precision (0.7835) in these small folds; per-bin numbers are sparse (59 queries, 633 rows) and sensitive to binning.
- **No broad live-web calibration or independent live validation was performed.** The dataset is small and shares one synthetic generator across folds, so OOF numbers can still be optimistic on live traffic. Recalibrate on independently collected live labeled queries before interpreting calibrated probabilities as real-world correctness rates. See [`../bench/CALIBRATION.md`](../bench/CALIBRATION.md) for full numbers, blocks, thresholds and reproduce commands.

### 10.4 Source-family mapping

- Engine names are lowercased and mapped by substring aliases: `duckduckgo` substring (and exact `ddg` only, not `ddg-html`/`ddg_lite`) -> 0; `google`/`startpage` -> 1; `bing`/`yahoo`/`ecosia`/`qwant` -> 2; `brave` -> 3; `mojeek` -> 4; `wikipedia`/`wikidata`/`wikimedia` -> 5; `marginalia` -> 7; `yandex` -> 8; `baidu` -> 9; `seznam` -> 10; `naver` -> 11; `presearch` -> 12; `kagi` -> 13; `stract` -> 14; `mwmbl`/`wiby` -> 15; empty engine -> 99; otherwise `100 + (hash(low) % 700)` (100..799). The legacy Qwant family 6 is no longer assigned (Qwant is merged into Bing family 2); smallweb merges Wiby and Mwmbl.
- Substring matching can misclassify engines whose names contain an alias keyword or a new engine/variant; exact `ddg` leaves variants containing `ddg` on the unknown-hash path. Unknown families use a 32-bit-ish string hash modulo 700, with possible collisions; fallback labels are the lowercased engine name truncated to 32 bytes or `"other"`. Combining different engine verticals into one family is policy, not authoritative engine ownership.
- Evidence is deduplicated per `(cluster, backend, family)` so multiple same-family engines in one SearXNG result (or across backends) count once per backend+family. Corroboration (`family_count`/`corroborated`) still depends on these heuristic labels; a single family with two names does not corroborate, while two misclassified/different families can. The 19/19 independence benchmark cases pass on labels that encode this policy; they do not validate all real engines or alias combinations.

### 10.5 Advanced benchmarks (`bench/bench_suite.py`, `ADVANCED_BENCHMARKS.md`)

- All six sections run offline against loopback mocks and a loopback forward proxy with isolated temporary `HOME`/cache; they are self-tests of parsing, retry/fallback, output, family clustering and process costs, not live-provider reliability, real geography or production latency. Persistent cache is disabled/isolated for every request (`TRIWEB_CACHE_TTL=0`, unique `TRIWEB_CACHE_DIR`), and `--extract`/calibration are not exercised by the six runtime sections.
- Quick mode samples are small: longitudinal 12 rows over one UTC day; geo self-test two infrastructure labels (`local_direct`, `local_proxy`) with 4 queries each, not real regions; reliability 15 scripted fault scenarios (failure/fallback/recovery rates describe those scenarios only); concurrency 16 requests per level (spawn- and loopback-dominated, noisy p95/p99); memory 2 repeats per `--top` on a 30-result fixture. Full mode offers larger samples but remains offline; the offline suite itself captures no multi-day, real-proxy or live results. Separate opt-in live scripts produced 2026-12-23 captures: 240 longitudinal rows on one UTC day (no second calendar day), live suite concurrency/memory/fault/extraction, and six public-proxy/direct geographic labels (all proxied rows failed; host direct 10/10). Those live captures are single-day, single-host public-proxy observations, not broad validation.
- Memory uses a minimal `python3 -S` launcher (`posix_spawn` + `wait4`) with a ~7 MiB baseline; reported RSS is the child's `ru_maxrss` high-water mark, varies little on the small fixture and does not include whole-system memory or live extraction. Earlier 23+ MB advanced-suite readings were inflated by the heavy benchmark parent's RSS and are superseded; see §9.
- `bench/results/advanced_bench.json` records generated time, mode, binary path (`triweb`) and version string, but no binary SHA-256 or git commit hash; results can vary by host/load. Live longitudinal rows record binary version and output timestamps; `live_reliability.json` and `geo_live_summary.json` record binary SHA-256; `live_suite.json` records binary version/timestamp. Calibration metrics are tied to the binary hash in `bench/calibration.json`, but remain synthetic-dataset measurements.

---

## 11. Test coverage gaps

The deterministic suite has **31 passing tests** (v1.2) covering core parse/error/cascade/retry/cookie/block/proxy/merge/diversity/JSONL/CLI paths, plus full-page extraction (text/truncation/failure/hops), persistent cache (hit/no-cache/refresh/expiry and extraction replay), source-family aliases/syndication dedup, and calibrated confidence lookup-table/label checks. It does **not** cover (among other things):

- HTTP 3xx `Location` redirects, HTTPS/TLS verification failures, DNS/connect failures, 201/204/400/401/404/408/410/451/503 mappings, header/body overflow, ambient proxy env or real proxy routing/`NO_PROXY`/localhost bypass.
- URL edge cases: GitHub suffix edge paths, wrong-scheme ports, `uddg` decoding/`+`/empty values, bare query params, fragments, trailing-dot/IDN/IPv6/userinfo hosts, >2048-byte URLs, special characters breaking `canonical_url` JSON.
- Same-family multi-engine evidence dedup beyond the alias fixtures (e.g. arbitrary alias collisions, unknown-hash collisions, >80 SearXNG items), missing engine fields, numeric `publishedDate`, changed-but-valid HTML (`NO_RESULTS` vs `BACKEND_UNAVAILABLE`), CAPTCHA substring false positives, vqd block pages, limited entities, attribute matching bugs, unmatched `<`, DDG unbounded result count, UTF-8 truncation.
- >32 query terms, Unicode case/punctuation tokens, punctuation/whitespace-only queries, future/old/unknown year scoring, freshness DDG parameters, host-prior spoofing, representative field mixing, subdomain diversity bypass, general `--top` under-fill.
- Cookie attributes/multiple cookies/redirect cookies/Lite cookies, retry backoff/`Retry-After`/attempt-4 profile wrap, SearXNG static UA/Lite seed, base-URL query/fragment handling, JSONL summary absence, USAGE envelope shape, CLI aliases/`--query` edge behavior, env/file precedence, custom `TRIWEB_DATA_DIR`, companion pin fallback.
- Extraction edge cases: non-200 page statuses, binary/PDF/malformed HTML, unclosed comments/scripts, quoting/entity edge cases, 512 KiB cap overflow, timeout clamp, UTF-8 truncation boundary, word counts, max 25 pages, redirects/host safety, live extraction quality (cache replay with `--extract` is covered by the cache test).
- Cache edge cases: corrupt/truncated/expired-boundary files, wrong version/prefix, permission/missing-parent/HOME-unset behavior, `--cache-dir`/env precedence, TTL flag ordering, refresh with TTL 0, JSONL bypass, key-case/domain/endpoint sensitivity, payload staleness/query-case replay, cache replay with `--extract`, concurrent writers and collision handling.
- Calibration generalization: the test asserts the embedded lookup table and label thresholds on mock queries; there is no live labeled validation, no test that the published calibration metrics still reproduce on changed fixtures, and no distribution-shift coverage. `calibrate.py --self-test` separately checks fitting/lookup algebra.
- Advanced benchmark sections are standalone and not part of `run_tests.py`; they are offline self-tests (see §10.5), and v1.2 plugin fields were not live-reloaded/invoked in OpenCode.
- Live `--backends all` multi-success triangulation, other platforms/architectures, real residential/authenticated proxies (only free public HTTP proxies were exercised live, all failing for DDG in the 2026-12-23 capture), multi-day live capture, broad geographic coverage, CloakBrowser execution, OpenCode built-in websearch/mcp-searxng benchmarks.
- Live full-suite extraction hard-cap outlier (5162.5/5391.2 ms page timeouts; >8 s queries) was not root-caused or pinned by a deterministic regression test; the local slow-page test and retest did not reproduce it.

The mock fixtures mirror parser expectations rather than captured live DDG pages, and `assert_result_contract` only checks `canonical_url.startswith("https://")`, which masks scheme/forced-https issues. Passing 31/31 means the tested paths behave as specified, not that every branch is bug-free.

---

## 12. Versioning, benchmarks and documentation provenance

- The compiled v1.2 binary identifies itself as `triweb 1.2 (Goose triangulated keyless websearch, Goose v2026.6)` / schema `triweb.result.v1`. v1.2 adds extraction, persistent cache, expanded source-family mapping and calibrated confidence (retaining `confidence_raw`). SearXNG search requests still send the legacy `User-Agent: triweb/1.0 ...` string; extraction sends `triweb/1.2 ...`.
- Committed `bench/results/bench.json` remains the latest **v1.1** cold-start/resource capture and was not re-run for v1.2. `bench/results/live_reliability.json` is now the 2026-12-23 **v1.2** capture (generated `2026-12-23T01:05:44Z`, binary version and SHA-256 recorded). Live capture files from 2026-12-23: `longitudinal_live.jsonl`/`longitudinal_live_summary.json` (240 rows, 1 UTC day), `live_suite.json` (version/timestamp, concurrency/memory/fault/extraction), `live_extract_retest.json`, and `geo_live.jsonl`/`geo_live_summary.json` (six labels, observed egress). `bench/results/advanced_bench.json` is a v1.2 offline quick capture (2026-12-23) with version string but no binary hash/git hash. `bench/calibration.json` is a synthetic calibration artifact (generated 2026-12-23T00:39:08Z) recording binary SHA-256 `d46ca8fc416250ce2db2d28f640e76b8227697800c0983d009b18db367e2a304`; it is dataset-scoped, not live-web evidence. Historical v1.0/v1.1 numbers in README/REPORT are tied to git history (v1.0 raw snapshot is in commit `ee7ae69`). Re-running benchmarks on this noisy host can produce different cold-start/RSS/latency values.
- Cache files are runtime user data under `~/.cache/triweb` (or configured directory), not repository artifacts; remove them to clear cached queries/results.
- Third-party snippets/captures in README/report remain the property of their sources and are not relicensed under MIT. See [`../THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) and [`LICENSE_REVIEW.md`](LICENSE_REVIEW.md); the license review is informational engineering analysis, not legal advice.

---

## Reporting corrections

If you find a limitation not listed here or a documentation claim that is inaccurate, please open an issue or update this file with the concrete behavior and evidence. Honest reporting of limitations is part of the project's contract.
