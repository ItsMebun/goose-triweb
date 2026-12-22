# triweb — Known limitations and audit notes

**Audit date:** 2026-12-22
**Scope:** repository source (`triweb.goose`, `net.c`, plugin, scripts, tests, benchmarks), CLI behavior checked against local mocks, documentation claims, license/attribution files, and the observed runtime environment.
**Status of this document:** an honest inventory of known limitations, implementation caveats and test gaps. This is **not** a claim that the list is exhaustive; it supplements the shorter summaries in [`../README.md`](../README.md) and [`REPORT.md`](REPORT.md).

Several items below are behavioral limitations or known implementation bugs, not just documentation caveats. They are reported rather than hidden so callers can judge whether `triweb` fits their use case.

---

## 1. Security and untrusted-input limitations

### 1.1 Unvalidated SearXNG URLs and redirects (SSRF surface)

- `--searxng-url`, `SEARXNG_URL`, `TRIWEB_SEARXNG_URL` and `searxng.url` are accepted as base URLs without scheme, host or path validation. A whitespace-only value can become a relative `/search?...` request. Base URLs containing existing query parameters or fragments are joined naively (query appended after the fragment, only a trailing `/search` suffix check), producing malformed request URLs.
- `net.c` enables redirect following (up to 5 redirects) and does not restrict protocols or destination hosts with `CURLOPT_PROTOCOLS`/`CURLOPT_REDIR_PROTOCOLS` or an allowlist. Callers that pass an untrusted URL can therefore direct requests to loopback, private-network or metadata endpoints reachable by libcurl.
- Only pass SearXNG URLs you trust (normally your own local companion).

### 1.2 Hidden backend endpoint override variables

- The production binary reads `TRIWEB_DDG_VQD_URL`, `TRIWEB_DDG_HTML_URL` and `TRIWEB_DDG_LITE_URL` to override the DuckDuckGo endpoints (used for mock/live testing). They are not listed in `triweb help`; setting them redirects DuckDuckGo traffic to arbitrary endpoints.

### 1.3 Proxy behavior is global and inherits ambient settings

- When `TRIWEB_PROXY` is unset, `net.c` does not clear libcurl's normal proxy environment handling, so ambient `http_proxy`, `HTTPS_PROXY`, `ALL_PROXY` and `NO_PROXY` variables can still apply.
- When `TRIWEB_PROXY` is set, the same `CURLOPT_PROXY` applies to every request, including a local `127.0.0.1` SearXNG companion. There is no per-backend bypass or separate search-engine/localhost proxy setting.
- There are no dedicated proxy-auth options; credentials must be embedded in the proxy URL. Authenticated/residential proxy routing was not live-tested.

### 1.4 Output escaping, ledger contents and untrusted results

- `provenance.canonical_url` is emitted with raw bytes inside a JSON string rather than through the JSON string escaper. A result URL containing `"`, `\`, newline or control bytes can produce invalid JSON or break the output contract. (Other fields such as title/url/snippet use the JSON string writer.)
- Search result titles and snippets are untrusted third-party text. `triweb` returns them as data and does **not** fetch result pages; callers should treat snippets as untrusted content (prompt-injection hygiene is the caller's responsibility).
- Hop-ledger `url` fields include the request URL (capped at 420 bytes), including the user's query text and any credentials embedded in a configured SearXNG base URL. `searxng.url` file contents are echoed without extra validation. Treat `hops` as sensitive if queries or endpoint credentials are sensitive.

---

## 2. Transport and network limitations

### 2.1 TLS and HTTP policy are fixed

- TLS certificate verification is hardcoded on (`CURLOPT_SSL_VERIFYPEER=1`, `VERIFYHOST=2`). There is no option for a custom CA bundle, client certificate, or disabling verification.
- Transport classification distinguishes curl/TLS failures internally, but the Goose layer maps all non-timeout transport failures to `BACKEND_UNAVAILABLE`. TLS/certificate failures are therefore retryable and their detail is only in the hop `message` (`curl error N: ...`).
- Only HTTP status 200 is treated as success. 202 -> `CAPTCHA`, 403 -> `BLOCKED`, 429 -> `RATE_LIMITED`, 408/5xx -> timeout/unavailable; other statuses (201, 204, 3xx without redirect, 400, 401, 404, 410, 451, etc.) map to generic `BACKEND_UNAVAILABLE`. 403/429 are mapped as block/rate regardless of which backend returned them.
- The final URL after redirects is not returned by `net.c`; only the final HTTP status and accumulated headers are returned. Redirect targets are not recorded in the hop ledger.
- The hop ledger stores a numeric `transport` value internally but does not emit it in JSON hops; transport/error detail appears in `message`.

### 2.2 Size and length caps

- Request URL length over 8192 bytes fails as an invalid URL.
- Response headers are capped at 64 KB and response bodies at 2 MB (`MAX_BODY`, passed by Goose). Exceeding either aborts the transfer and becomes generic retryable `BACKEND_UNAVAILABLE`, not a distinct too-large error.
- Result URLs longer than 2048 bytes are silently truncated.
- The 2 MB body cap is ample for normal search pages but can truncate pathological/large responses.

### 2.3 Connection reuse and timeout caveats

- Each request creates a fresh libcurl easy handle; there is no keep-alive/connection reuse or persistent cookie store across requests/invocations.
- `CURLOPT_NOSIGNAL` is set with libcurl's synchronous resolver behavior, so DNS resolution can exceed a nominal request timeout in some environments.
- The C shim has a partial-load edge case: `curl_lib` is assigned before all `dlsym` symbols are checked, so a missing symbol can leave a non-NULL handle with null function pointers on a subsequent call. `curl_global_init`/`curl_global_cleanup` are not called explicitly, `easy_setopt`/`curl_slist_append` return values are ignored, and hardcoded libcurl ABI constants/only two library names (`libcurl.so.4`, `libcurl-gnutls.so.4`) limit portability. It has worked in the tested Linux aarch64 environment.

---

## 3. Backend, parsing and anti-bot limitations

### 3.1 SearXNG parsing

- Only the first 80 items in SearXNG's `results` array are examined; later results are silently ignored (and invalid-URL items count toward the 80).
- A `results` value that is `null`, a string or an object is treated as valid-but-empty (`NO_RESULTS`); missing `results` or invalid JSON becomes `BACKEND_UNAVAILABLE`.
- `publishedDate` is only parsed when it matches the expected string/year form; a numeric year such as `2026` is ignored (`published_year: null`).
- Results with no valid `engines` entry and an empty/missing `engine` are silently dropped. SearXNG top-level `unresponsive_engines`/diagnostics are ignored.
- Multiple engines on one SearXNG result that map to the same source family are deduplicated to one evidence entry for that `(cluster, backend, family)`, despite the general "one evidence record per engine" wording. Evidence is per engine-family per backend in practice.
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
- Browser header profiles contain fixed hardcoded UA strings (Chrome 159 / Firefox 147 / Safari 26) and `Accept-Language: en-US`. There is no custom UA/header option. SearXNG requests use a static `User-Agent: triweb/1.0 ...` and do not rotate profiles.
- DDG HTML selects its first profile from the query hash and rotates by attempt; DDG Lite selects by attempt only (not seeded by query). With `--retries 3` (4 attempts), profile rotation wraps and attempt 4 repeats attempt 1's profile.
- Retries happen immediately: there is no backoff, jitter, or `Retry-After` handling. `BACKEND_UNAVAILABLE` retries include parse failures, 404 and oversized responses. When fewer than 250 ms remain, retrying silently stops without recording a skipped-retry hop.
- Error metadata is inconsistent: `BLOCKED` is retried but top-level `error.retryable` is `false`; `TIMEOUT` reports `retryable: true` but is not retried. For non-`NO_RESULTS` failures the top-level message is generic; per-backend detail is in `hops[].message`.

### 3.4 Region, language and safesearch

- SearXNG requests hardcode `language=en&safesearch=0`.
- DDG HTML/Lite requests hardcode `kl=us-en`; safesearch is not explicitly passed to DDG (upstream default applies).
- There are no CLI/plugin options for language, region or safesearch. This is an English-oriented tool with non-ASCII query pass-through.

---

## 4. Budget, timing and concurrency

- The wall-clock deadline covers network request timeouts and the check between backends, not parsing, clustering, scoring, selection or JSON serialization after responses arrive. `stats.elapsed_ms` is recorded before final output serialization/writing, so it can understate total process wall time.
- Low `--max-time` values can be exceeded by fixed process/JSON overhead despite the deadline subtraction (for example, a 100 ms budget can produce ~150–205 ms total wall time). There is no sub-100 ms guarantee.
- Per-request timeouts are hardcoded: SearXNG 3400 ms, DDG `vqd` 2200 ms, DDG HTML POST 2200 ms, DDG Lite 1800 ms (clamped down to remaining budget). A 5000 ms budget cannot give SearXNG more than 3400 ms in one attempt.
- `--backends all`/explicit lists are executed **strictly sequentially**, not in parallel "fan-out"; a slow first backend can consume the remaining budget before later backends run. The README's "fan-out" wording describes merging selected backends, not concurrent requests.
- No daemon, cache or cross-invocation session exists. Concurrent invocations are independent except for the shared optional SearXNG companion (fixed port/PID/log assumptions below). No verbose/progress logging is written to stderr; diagnostics are only in the JSON hop ledger.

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
- Response `Content-Type`/charset is ignored; bodies are treated as bytes/UTF-8. The JSON string writer does not validate UTF-8, and byte-cap truncation can leave invalid UTF-8/partial code points at string boundaries. Unicode case folding is ASCII-only; only a few named HTML entities are decoded; surrogate code points are not rejected by the UTF-8 encoder.

### 5.3 Query analysis

- Query analysis caps unique terms at 32; later terms are silently omitted from `analyzed_terms`, coverage, missing-term analysis and anchors.
- Tokenization is byte/ASCII oriented: accented uppercase/lowercase differences are not folded, and CJK text without spaces is treated as long contiguous byte tokens. Stopwords are English-only.
- Quotes toggle anchoring but do not perform phrase matching; an unmatched quote anchors the remainder. A whitespace-only or punctuation-only query can yield zero analyzed terms, `coverage`/`grounding` = 1.0 and high confidence for arbitrary results.

### 5.4 Scoring, confidence and freshness

- The "source prior" is computed from **hostname patterns** (`wikipedia.org`, `.gov`, `.edu`, `github.com`, `.github.io`, `docs.*`, `developer.*`, etc.), not from source/engine family. It is easy to spoof or overbroad (e.g. `docs.evil.com`, `foo.gov`, any `*.github.io`).
- Confidence labels are deterministic hand-weighted heuristics, **not empirically calibrated** probabilities. A single-family rank-1 result with full grounding can score confidence 0.75 ("high") without corroboration. Rank signal saturates at 1.0 for a single top-ranked family.
- Merged clusters take the longest title, longest snippet and first nonzero year independently, so displayed fields can come from different evidence records. Ties depend on cluster/raw insertion order.
- Freshness uses crude year extraction from title/snippet (4-digit year pattern without full boundary validation; numeric `publishedDate` formats can be missed). Unknown year gets freshness 0.45 while a very old known year gets 0.25 (so old can score below unknown); future years are treated as fresh. `--freshness` only sends backend hints/parameters; it is not a hard recency filter.
- Publisher diversity compares exact canonical host only: subdomains, schemes or ports can bypass the max-2 rule, while `publisher` equals the host. Selection can return fewer than `top` results when the cap removes remaining candidates, without an error.

---

## 6. Search scope, pagination and freshness

- No pagination/offset option exists; only the first SearXNG/DDG response page is used (`--top` max 25). No next-page parsing or `pageno` is sent.
- Newly created repositories/pages may not be indexed upstream yet. `triweb` reports low confidence and `missing_terms` rather than fabricating matches.
- Engine mapping and stopword/freshness heuristics are English-oriented; result quality still depends on upstream engines and SearXNG health.

---

## 7. CLI, output and OpenCode plugin limitations

### 7.1 Output contract exceptions

- JSONL emits one `meta` line followed by zero or more `result` lines. There is **no** final summary line (earlier docs claiming one were wrong).
- Backend-level errors emit `schema`, `ok`, `query`, `results`, `triangulation`, `hops`, `stats` and `error: {code, message, retryable}`. `USAGE` errors are leaner: only `schema`, `ok`, `error: {code, message}`, `results: []` (no `retryable`/query/hops/stats).
- The plugin's own pre-flight errors (`TRIWEB_UNAVAILABLE`, `TRIWEB_OUTPUT_INVALID`) also emit only `schema`, `ok`, `error`, `results` (no `hops`/`retryable`/query envelope). Error codes `TRIWEB_UNAVAILABLE` and `TRIWEB_OUTPUT_INVALID` are plugin-local and not produced by the CLI itself.
- Extra arguments after `help`/`version` are ignored and exit 0. There is no `--verbose`, `--debug` or `--quiet`; stderr is empty in normal/error runs.

### 7.2 CLI parsing details

- Supported but not all shown in `help`: `search` is an alias for `query`; `-q`/`-n`/`-h` short aliases exist; `--query` consumes the following token even if it looks like an option; option/value separation is space-only (no `--opt=value`); `--jsonl`/`--format` follow last-one-wins; a query starting with `-` needs `--` or `--query`. `triweb help` omits `TRIWEB_SEARXNG_URL` and some aliases.
- `--max-time` out-of-range values are rejected by the CLI with `USAGE`; only the plugin clamps them into 100..5000.

### 7.3 OpenCode plugin adapter

- The plugin declares a raw JSON Schema (not Zod) with `query` 1..512 characters; `backends` is an unconstrained string rather than an enum, so invalid values surface as CLI `USAGE` errors. At execute time the plugin manually validates only non-empty query, clamps `max_time_ms` to 100..5000, and truncates/passes `top`/`retries` through without range validation.
- The plugin passes the binary `maxTime + 3000` as process timeout (3000–8000 ms), 16 MB max buffer. If the child is killed/timed out with empty stdout, the plugin reports `TRIWEB_OUTPUT_INVALID` rather than `TIMEOUT` because the killed child has `code=null`.
- Binary discovery precedence is `ctx.options.binary` first, then `TRIWEB_BIN`, then `~/.local/bin/triweb` (the README earlier listed env before option). Overriding `PREFIX` at install time does not change the plugin's default `~/.local/bin/triweb` path; set `ctx.options.binary`/`TRIWEB_BIN` or place the binary at the default path.
- Plugin-origin errors omit `hops`/`retryable`; backend errors are returned intact as JSON. Because the schema limit is characters and the CLI limit is bytes, a schema-valid long/non-ASCII query can still fail with `USAGE`.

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
- Peak RSS was 17.4–18.9 MB on a 10-result live query, close to the 20 MB target; larger pages/backends can increase it. Cold-start wall time was borderline on the noisy shared host (best historical batch 14.27 ms; latest committed batch medians 16.59–16.97 ms, CPU ~5.3 ms; `/bin/true` baseline 11.72 ms in the committed run). The 14.27 ms/17.20 ms historical values are not in the currently committed raw JSON (latest v1.1 capture only); they are recovered from report history/git commit history.
- The installed binary is unstripped (`227,040` bytes in the tested build); the `199,088`-byte figure is measured on a temporary stripped copy. No default stripped release target is automated in `Makefile`.
- Anti-bot work is plain HTTP: coherent headers, per-query vqd cookies, Origin/Referer, block-page markers, retries and optional proxy. `triweb` is not a stealth browser, does not execute JavaScript, does not solve CAPTCHAs, and cannot guarantee access against future DDG/Cloudflare changes. CloakBrowser itself was not executed or benchmarked; only its documented design principles were used.
- Live comparisons for OpenCode's built-in `websearch` and `mcp-searxng` were unavailable in this environment (`ServiceUnavailableError`; `npx`/mcp-searxng absent). Live `--backends all` with multiple successful backends in one query was not captured; deterministic tests cover cross-backend merge. Result ranking for this newly created repo itself was not yet indexed upstream during live checks.

---

## 10. Test coverage gaps

The deterministic suite has 27 passing tests covering core parse/error/cascade/retry/cookie/block/proxy/merge/diversity/JSONL/CLI paths against a local mock. It does **not** cover (among other things):

- HTTP 3xx `Location` redirects, HTTPS/TLS verification failures, DNS/connect failures, 201/204/400/401/404/408/410/451/503 mappings, header/body overflow, ambient proxy env or real proxy routing/`NO_PROXY`/localhost bypass.
- URL edge cases: GitHub suffix edge paths, wrong-scheme ports, `uddg` decoding/`+`/empty values, bare query params, fragments, trailing-dot/IDN/IPv6/userinfo hosts, >2048-byte URLs, special characters breaking `canonical_url` JSON.
- Same-family multi-engine evidence dedup, >80 SearXNG items, missing engine fields, numeric `publishedDate`, changed-but-valid HTML (`NO_RESULTS` vs `BACKEND_UNAVAILABLE`), CAPTCHA substring false positives, vqd block pages, limited entities, attribute matching bugs, unmatched `<`, DDG unbounded result count, UTF-8 truncation.
- >32 query terms, Unicode case/punctuation tokens, punctuation/whitespace-only queries, future/old/unknown year scoring, freshness DDG parameters, host-prior spoofing, representative field mixing, subdomain diversity bypass, general `--top` under-fill.
- Cookie attributes/multiple cookies/redirect cookies/Lite cookies, retry backoff/`Retry-After`/attempt-4 profile wrap, SearXNG static UA/Lite seed, base-URL query/fragment handling, JSONL summary absence, USAGE envelope shape, CLI aliases/`--query` edge behavior, env/file precedence, custom `TRIWEB_DATA_DIR`, companion pin fallback.
- Live `--backends all` multi-success triangulation, other platforms/architectures, real residential/authenticated proxies, CloakBrowser execution, OpenCode built-in websearch/mcp-searxng benchmarks.

The mock fixtures mirror parser expectations rather than captured live DDG pages, and `assert_result_contract` only checks `canonical_url.startswith("https://")`, which masks scheme/forced-https issues. Passing 27/27 means the tested paths behave as specified, not that every branch is bug-free.

---

## 11. Versioning, benchmarks and documentation provenance

- The compiled binary identifies itself as `triweb 1.1` / schema `triweb.result.v1`; documentation-only tags `v1.1.1`, `v1.1.2`, `v1.1.3` (and this limitations audit) do not change the compiled version string. SearXNG requests still send the legacy `User-Agent: triweb/1.0 ...` string. Git tags are intentional release markers; GitHub Release objects may not exist for every tag.
- Committed `bench/results/bench.json` and `live_reliability.json` record the latest v1.1 measurements (timestamps/host/measurements) but not a git commit hash, binary hash or source version. Historical v1.0/v1.1 numbers in README/REPORT must be tied to git history (v1.0 raw snapshot is in commit `ee7ae69`; current files hold the v1.1 capture). Re-running benchmarks on this noisy host can produce different cold-start/RSS values.
- Third-party snippets/captures in README/report remain the property of their sources and are not relicensed under MIT. See [`../THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) and [`LICENSE_REVIEW.md`](LICENSE_REVIEW.md); the license review is informational engineering analysis, not legal advice.

---

## Reporting corrections

If you find a limitation not listed here or a documentation claim that is inaccurate, please open an issue or update this file with the concrete behavior and evidence. Honest reporting of limitations is part of the project's contract.
