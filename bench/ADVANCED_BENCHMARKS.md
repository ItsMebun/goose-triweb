# Advanced benchmarks

This directory contains an offline, reproducible benchmark suite for six triweb
reliability and robustness questions:

1. **Long-running query tracking** — resumable JSONL recording of repeated query batches.
2. **Geographic region reliability** — per-region runs with `TRIWEB_PROXY` set or cleared.
3. **Fault injection and recovery** — deterministic provider failures, retries and fallbacks.
4. **Source-family independence accuracy** — labelled cases with expected families and corroboration.
5. **Concurrent latency percentiles** — independent subprocess requests at concurrency 1–16.
6. **Memory versus `--top`** — child `ru_maxrss` for fresh processes at several `--top` values.

The default suite (`bench/bench_suite.py --quick`) performs **no live network
calls**. It runs the real `triweb` binary against loopback mocks and a loopback
forward proxy with an isolated temporary `HOME` and cache. The current
captured quick run is against `triweb 1.3`: `bench/results/v13_offline_checks.json`
(generated `2026-12-23T08:00:45Z`). The retained
`bench/results/advanced_bench.json` is the earlier v1.2 quick run
(`2026-12-23T00:39:22Z`) and is labeled historical; both are actual captures,
not simulated numbers. Opt-in live scripts (`bench/longitudinal_bench.py`,
`bench/geo_bench.py`, `bench/live_reliability.py`, `bench/live_suite.py`,
`bench/live_v13_probe.py`) produced separate live captures on 2026-12-23
against the local SearXNG companion, live DuckDuckGo, live YouTube, and public
proxy egress; those are reported separately in
[Live captures (2026-12-23)](#live-captures-2026-12-23) and are not mixed into
the offline suite totals.

The captured results reflect the v1.3 core: 19/19 source-family independence
cases pass (same expanded alias map as v1.2: `ddg`, Google/Startpage/exact
YouTube, Bing/Yahoo/Ecosia/Qwant, Brave, Mojeek, Wikimedia, Marginalia, Yandex,
Baidu, Seznam, Naver, Presearch, Kagi, Stract, Wiby/Mwmbl smallweb), and memory
is measured through a minimal `python3 -S` launcher so the parent benchmark
process's resident set does not inflate child `ru_maxrss`. Persistent search
cache is disabled/isolated for every benchmark request (`TRIWEB_CACHE_TTL=0`
and a unique `TRIWEB_CACHE_DIR`), so cache hits do not silently change timing,
memory or fault-injection behavior; v1.3 DDG cookie jars also live in those
isolated cache dirs. The `--extract` page retrieval and calibrated-confidence
features are covered by the deterministic test suite and
[`CALIBRATION.md`](CALIBRATION.md), not by these six runtime sections; the v1.3
YouTube backend and cookie jars are covered by the deterministic suite and the
separate live probe.

## Quick start

Run from the repository root:

```sh
python3 bench/bench_suite.py --quick
# or
./bench/run_advanced.sh --quick
```

The quick suite took under a minute in the captured run (well under the
2–3 minute target) and writes `bench/results/advanced_bench.json`. It also
prints a Markdown summary. Use `--full` for larger samples (24 longitudinal
queries, 8 queries per geo label, 48 requests per concurrency level, 5 memory
repeats per `--top`), `--sections` to select a subset, and `--output` to write
elsewhere:

```sh
python3 bench/bench_suite.py --full
python3 bench/bench_suite.py --quick --sections reliability,independence,memory
python3 bench/bench_suite.py --sections concurrency --output bench/results/concurrency_only.json
python3 bench/bench_suite.py --list-sections
```

The binary defaults to the repository `triweb`; override with `--triweb PATH`
or the `TRIWEB` environment variable.

## Files

| File | Purpose |
| --- | --- |
| `bench/bench_suite.py` | Main entry point for all six offline sections; writes `bench/results/advanced_bench.json`. |
| `bench/longitudinal_bench.py` | Resumable JSONL recorder and summary tool (offline mock self-test or live). |
| `bench/geo_bench.py` | Per-region runner and summary tool (offline loopback self-test or live proxies with optional egress verification). |
| `bench/live_reliability.py` | Live 20-query alternating comparison of `triweb auto` vs direct SearXNG JSON `curl`; writes `bench/results/live_reliability.json`. |
| `bench/live_suite.py` | Opt-in live concurrency, memory, injected-failure, and extraction/cache-replay suite; writes `bench/results/live_suite.json`. |
| `bench/live_v13_probe.py` | Opt-in v1.3 two-probe live script (direct YouTube search; auto cascade with unreachable SearXNG falling back to DDG HTML) that records cookie-jar filenames and sanitizes cache-dir arguments; writes `bench/results/v13_live_probe.json`. |
| `bench/bench_mock.py` | Stdlib-only SearXNG/DDG mock, fault scripting, and loopback forward proxy. |
| `bench/queries_120.json` | 120 categorized benchmark queries (`q001`–`q120`) in 12 categories. |
| `bench/independence_labels.json` | External ground-truth labels for source-family independence cases. |
| `bench/regions.template.json` | Placeholder region/proxy configuration template using public example domains. |
| `bench/run_advanced.sh` | Thin wrapper around `bench/bench_suite.py`. |
| `bench/calibrate.py` | Deterministic local confidence-calibration fit/evaluation (PAVA isotonic, lookup table, Platt baseline, grouped CV). |
| `bench/calibration_dataset.json` | 59 synthetic known-answer fixtures (218 fixture results), no live data. |
| `bench/calibration.json` | Generated calibration metrics, blocks, lookup table and recommended thresholds. |
| `bench/CALIBRATION.md` | Human-readable calibration methodology, numbers and limitations. |
| `bench/results/v13_offline_checks.json` | Real captured v1.3 offline quick-run output (2026-12-23T08:00:45Z, `triweb 1.3`), including raw rows and summaries. |
| `bench/results/advanced_bench.json` | Retained v1.2 offline quick-run output (2026-12-23T00:39:22Z, `triweb 1.2`), historical; includes raw rows and summaries. |
| `bench/results/v13_live_probe.json` | Live v1.3 two-probe capture (2026-12-23T08:00:05Z) with binary SHA-256, sanitized cache-dir placeholders, direct YouTube and auto-fallback-to-DDG details. |
| `bench/results/longitudinal_live.jsonl` | Live 240-row longitudinal capture (two 120-query batches on 2026-12-23, single UTC day). |
| `bench/results/longitudinal_live_summary.json` | Summary generated from the live longitudinal JSONL rows. |
| `bench/results/live_reliability.json` | Live v1.2 20-query triweb-vs-curl capture (2026-12-23), historical for v1.3. |
| `bench/results/live_suite.json` | Live v1.2 concurrency, memory, injected-failure, extraction/cache-replay capture (2026-12-23), historical for v1.3. |
| `bench/results/live_extract_retest.json` | Follow-up live extraction-only capture (5 queries) after the full-suite extraction outliers. |
| `bench/results/geo_live.jsonl` + `geo_live_summary.json` | Live per-region proxy capture with observed egress metadata (2026-12-23). |

## Offline versus live

| Component | Default offline behavior | Live behavior |
| --- | --- | --- |
| `bench_suite.py --quick/--full` | All six sections use loopback mocks/proxies only. | Not available; never calls public internet. |
| `longitudinal_bench.py` | `--mock` / `--mock-faults` runs a self-test in a temporary directory. | Runs real queries against configured providers and appends timestamped JSONL rows. |
| `geo_bench.py` | `--mock-self-test` uses `local_direct` and `local_proxy` loopback labels. | Runs real queries once per configured region label via `TRIWEB_PROXY` (or direct), probes egress by default, and records only labels actually run. |
| `live_reliability.py` | Not available (always live). | 20 alternating queries against a running SearXNG companion vs direct JSON `curl`. |
| `live_suite.py` | Not available (always live). | Concurrent subprocesses, memory by `--top`, injected SearXNG failure with live DDG fallback, and live `--extract` + cache replay. |
| `live_v13_probe.py` | Not available (always live). | Two v1.3 probes: direct YouTube search (`--domain youtube.com --backends youtube`) and `auto` with an unreachable SearXNG URL to observe DDG HTML fallback and cookie-jar creation. |

Live commands are opt-in. Captured live runs exist for 2026-12-23
(single-host/single-UTC-day longitudinal and reliability captures, public
proxy egress captures, and the v1.3 two-probe capture); no claim is made about
unobserved days, broader geography, or provider behavior beyond the captured
rows.

### Longitudinal tracking (live / scheduled)

```sh
# inspect a planned batch without running anything
python3 bench/longitudinal_bench.py --dry-run --batch-size 10

# offline resumable-recorder self-test with deterministic faults
python3 bench/longitudinal_bench.py --mock --mock-faults --batch-size 12 \
    --batches 1 --output bench/results/longitudinal_selftest.jsonl

# live batch; re-run later (cron/systemd/etc.) to append observations
python3 bench/longitudinal_bench.py --batch-size 20 --batches 1 \
    --output bench/results/longitudinal.jsonl
python3 bench/longitudinal_bench.py --batch-size 20 --batches 1 \
    --output bench/results/longitudinal.jsonl --resume

# summarize an existing JSONL file, optionally writing summary JSON
python3 bench/longitudinal_bench.py --summarize-only bench/results/longitudinal.jsonl \
    --summary-json bench/results/longitudinal_summary.json
```

Each row is appended and `fsync`ed immediately, so an interrupted batch keeps
completed observations. With `--resume` (default), queries with the fewest
existing rows are selected first; `--no-resume` ignores existing rows for
selection while still appending. `--interval` and `--batch-interval` control
pacing, and `--per-query-timeout` bounds each subprocess.

### Geographic regions (live)

```sh
# copy the template and replace placeholder proxy URLs with authorized proxies
cp bench/regions.template.json bench/regions.local.json
python3 bench/geo_bench.py --regions-file bench/regions.local.json --limit 10 \
    --output bench/results/geo.jsonl --summary-json bench/results/geo_summary.json

# or configure labels inline; label=direct (or label=) clears TRIWEB_PROXY
python3 bench/geo_bench.py \
    --regions 'direct=direct,us-east=socks5h://us-east-proxy.example.com:1080' \
    --limit 10 --output bench/results/geo.jsonl
```

For each region the runner clears inherited proxy variables, sets
`TRIWEB_PROXY` only when the region has a proxy, and runs the selected queries.
Rows persist the region label and proxy mode/scheme, never the proxy URL or
credentials. `regions_measured` contains only labels that actually produced
rows.

Before each live region's queries, `geo_bench.py` (by default) calls
`--egress-url` (default `https://ipinfo.io/json`, timeout `--egress-timeout`,
default 8 s) through that region's proxy and stores the observed egress
`ip`/`country`/`city`/`region`/`org` in summary metadata under `egress`, never
the proxy URL or credentials. Region config entries may include
`expected_country`; a mismatch prints a warning and records
`egress_country_matches: false`. Pass `--no-verify-egress` to skip probing.

Important proxy/region caveats: libcurl honors ambient `NO_PROXY`/`no_proxy`,
so with a typical `NO_PROXY=127.0.0.1,localhost,::1` a local SearXNG companion
is bypassed even when `TRIWEB_PROXY` is set. SearXNG also fetches its upstream
engines server-side from the SearXNG host's region. Live geographic captures
therefore use `--backends ddg_html,ddg_lite` (or a remotely hosted SearXNG
URL), never a local SearXNG query attributed to the proxy region.

## Metrics and definitions

- **Success / error rate**: a row is `ok` when `triweb` exits 0, returns JSON with
  `ok: true`, and has at least one result. Otherwise its typed `error` code (or
  `PROCESS_TIMEOUT`/`INVALID_OUTPUT`) is counted.
- **Latency percentiles**: linear-interpolation percentiles (p50/p95/p99 plus
  min/max/mean). `wall_ms` is measured around the subprocess (spawn included);
  `triweb_elapsed_ms` comes from the binary's `stats.elapsed_ms`.
- **Fault-injection rates**: computed over deliberately scripted scenario hops
  and queries, not real-world provider failure rates. A hop is one backend
  attempt/stage entry in `hops`; `error` hops have `outcome: "error"` and a typed
  error. Retry hops have `attempt > 1`.
- **Recovery metrics**:
  - `attempts_to_recovery`: attempt number of the first result-producing `ok`
    hop after the first failed hop (for the recovering backend).
  - `hops_to_recovery`: 1-based hop count up to that first result-producing `ok`
    hop.
  - `time_to_recovery_ms`: wall-clock from the start of the first failing
    invocation to the end of the recovering invocation (cross-query timeout
    scenarios span two invocations).
  - `recovery_success_rate_pct`: recovered scenarios divided by scenarios
    expected to recover.
  - `fallback_rate_pct`: fault-injected scenarios whose successful final query
    used a different backend after failures, divided by all fault-injected
    scenarios.
- **Independence accuracy**: cases are compared with external labels in
  `bench/independence_labels.json`. For the target canonical URL, the suite
  checks `family_count`, `corroborated` (`family_count >= 2`), exact family
  label set, and `backend_count`. Failed cases are reported with expected vs
  actual values; known mapping gaps are tagged but not excluded.
- **Concurrency**: each request is an independent `triweb` subprocess (cache
  isolated per request with a unique `TRIWEB_CACHE_DIR` and
  `TRIWEB_CACHE_TTL=0`). A fresh `ThreadingHTTPServer` mock serves each level.
  `wall_ms` includes process spawn and loopback HTTP; throughput is requests
  divided by batch wall time.
- **Memory**: a minimal `python3 -S` launcher calls `os.posix_spawn` for a
  fresh `triweb` process and `os.wait4` returns `ru_maxrss` in Linux KiB,
  converted to MiB. The minimal launcher avoids inheriting the heavy benchmark
  process's resident set into the child's max-RSS watermark; it has a ~7 MiB
  baseline, and reported values above that reflect the triweb process plus
  process baseline and mock loopback overhead.

## Captured quick-run summary (v1.3 current)

Run: `python3 bench/bench_suite.py --quick --output
bench/results/v13_offline_checks.json` on 2026-12-23 against `triweb 1.3
(Goose triangulated keyless websearch, Goose v2026.6)`, binary SHA-256
`6f15846090e1b53550b66284f7c7806d06a784b4a0102801c2e01a313258158c`. Detailed
rows, per-query breakdowns and raw requests are in
`bench/results/v13_offline_checks.json` (generated `2026-12-23T08:00:45Z`).

| Section | Captured v1.3 quick result |
| --- | --- |
| 1. Longitudinal self-test | 12 rows, 11/12 ok (91.7%), 1 `CAPTCHA`; 12 failed hops, 8 retry hops; intra-query recovery 4/5 rows (80.0%), types `fallback: 2`, `retry: 2`. Days observed: 1. Wall p50/p95: 95.47/174.06 ms. |
| 2. Geo self-test | `local_direct`: 4/4 ok; `local_proxy`: 4/4 ok; loopback proxy forwarded 4 requests, 0 errors. |
| 3. Reliability faults | 15/15 scenario expectations met; 12/12 recoverable scenarios recovered (100%); hop failure 48.8% (20/41), query failure 25.0% (4/16); fallback 6/15 faulted scenarios (40.0%); retry recovery 5/5 (100%); time-to-recovery median 116.13 ms (min 80.94, max 614.02 ms); median attempts 1.0, median hops 3.0. |
| 4. Independence | **19/19 cases passed (100.0%)**; family-count, corroboration, exact-label and backend-count accuracy all 100.0%; failed cases: none. |
| 5. Concurrency | 0 errors at levels 1, 2, 4, 8, 16; p50/p95 wall ms: 1 → 84.48/91.2, 2 → 85.31/97.52, 4 → 137.17/205.55, 8 → 218.25/331.96, 16 → 655.7/1588.53; throughput 11.61/22.96/26.38/30.25/9.49 req/s. Shared-host jitter affects these low-sample latencies. |
| 6. Memory | RSS median **9.986 MB** at `--top 1` and **10.008 MB** at `--top 25` (reported medians 9.984–10.008 MB across `--top` 1..25; min/max across repeats 9.984–10.008 MB; 2 repeats each; measured via the minimal `python3 -S` launcher); all runs returned the requested count (1, 2, 5, 8, 15, 25 results from a 30-result fixture). |

## Captured quick-run summary (v1.2, historical)

Run: `python3 bench/bench_suite.py --quick` on 2026-12-23 against `triweb 1.2
(Goose triangulated keyless websearch, Goose v2026.6)`. The detailed rows,
per-query breakdowns and raw requests are in
`bench/results/advanced_bench.json` (generated `2026-12-23T00:39:22Z`).
This capture is retained for provenance and was not re-run for v1.3 beyond the
fresh v1.3 quick run above.

| Section | Captured quick result |
| --- | --- |
| 1. Longitudinal self-test | 12 rows, 11/12 ok (91.7%), 1 `CAPTCHA`; 12 failed hops, 8 retry hops; intra-query recovery 4/5 rows (80.0%), types `fallback: 2`, `retry: 2`. Days observed: 1. Wall p50/p95: 96.84/196.17 ms. |
| 2. Geo self-test | `local_direct`: 4/4 ok; `local_proxy`: 4/4 ok; loopback proxy forwarded 4 requests, 0 errors. |
| 3. Reliability faults | 15/15 scenario expectations met; 12/12 recoverable scenarios recovered (100%); hop failure 48.8% (20/41), query failure 25.0% (4/16); fallback 6/15 faulted scenarios (40.0%); retry recovery 5/5 (100%); time-to-recovery median 123.58 ms (min 72.3, max 728.11 ms); median attempts 1.0, median hops 3.0. |
| 4. Independence | **19/19 cases passed (100.0%)**; family-count, corroboration, exact-label and backend-count accuracy all 100.0%; failed cases: none. The previous v1.1 case `single_searxng_ddg_abbreviation_alias` now passes with the expanded alias map (`ddg` → DuckDuckGo family). |
| 5. Concurrency | 0 errors at levels 1, 2, 4, 8, 16; p50/p95 wall ms: 1 → 168.09/505.1, 2 → 342.79/586.14, 4 → 340.94/745.84, 8 → 241.84/363.48, 16 → 606.46/1424.31; throughput 4.71/5.25/9.3/27.43/9.52 req/s. Shared-host jitter affects these low-sample latencies. |
| 6. Memory | RSS median **8.684 MB** at `--top 1` and **8.715 MB** at `--top 25` (reported medians 8.594–8.715 MB across `--top` 1..25; min/max across repeats 8.5–8.715 MB; 2 repeats each; measured via the minimal `python3 -S` launcher); all runs returned the requested count (1, 2, 5, 8, 15, 25 results from a 30-result fixture). Earlier 10–23+ MB historical readings varied with host state/parent-RSS inflation and are not directly comparable. |

## Live captures (2026-12-23)

### v1.3 live probe (current)

Run: `python3 bench/live_v13_probe.py --output bench/results/v13_live_probe.json`
against the compiled `triweb 1.3` binary (SHA-256
`6f15846090e1b53550b66284f7c7806d06a784b4a0102801c2e01a313258158c`,
296,664 bytes). Generated `2026-12-23T08:00:05Z`; two opt-in live probes using
isolated temporary cache dirs (the recorded `--cache-dir` argument is
sanitized to `<temporary cache dir>`):

| Probe | Args (key flags) | Result |
| --- | --- | --- |
| `youtube_direct` | `query "anime recaps 5 hours" --domain youtube.com --backends youtube --top 5 --retries 0 --max-time 5000 --no-cache` | ok, 5 results from 18 candidate evidence entries, 18 clusters, 1 YouTube hop HTTP 200 (2142.7 ms), total wall 2423.24 ms, binary elapsed 2357.98 ms, mean confidence 0.1491, no cookie files created. Results canonicalize to `https://youtube.com/watch?v=...` with `backends:["youtube"]` and `source_families:["google"]`. |
| `auto_with_closed_searxng` | `query ... --searxng-url http://127.0.0.1:1 --backends auto --top 5 --retries 1 --max-time 5000 --no-cache` | ok, 5 results via `ddg_html`, 10 candidate evidence entries, total wall 2411.67 ms, binary elapsed 2362.56 ms, mean confidence 0.1493. Two SearXNG attempts failed `BACKEND_UNAVAILABLE` (`curl` error 7, 95.9 ms and 2.6 ms); DDG HTML `vqd` HTTP 200 (769.9 ms) and `html` HTTP 200 (1464.0 ms, 10 results). One cookie jar persisted: `ddg_html_cookie_1.txt`. |

These are two smoke probes, not a 20-query/240-row reliability study; there is
no live YouTube pagination/freshness/CAPTCHA-recovery study or live
multi-invocation DDG cookie-reuse capture.

### v1.2 live captures (historical)

The captures below were produced by the opt-in scripts in this repository
against the compiled `triweb 1.2` binary (SHA-256
`d46ca8fc416250ce2db2d28f640e76b8227697800c0983d009b18db367e2a304`) on a
shared Linux/aarch64 host. They are retained as v1.2 historical single-run
observations on 2026-12-23 and were not re-run for v1.3; they do not establish
multi-day stability or broad geographic coverage.

### Live longitudinal: 240 queries, one UTC day

Run: two batches of the 120-query list (`bench/queries_120.json`) through
`bench/longitudinal_bench.py` against the local SearXNG companion at
`http://127.0.0.1:8888` (`--backends auto --top 10 --retries 1 --max-time 5000
--no-cache`). Raw rows: `bench/results/longitudinal_live.jsonl`; summary:
`bench/results/longitudinal_live_summary.json`.

- **Batch 1** (`run-20261223T004846Z`, 120 rows, default SearXNG engines):
  **112/120 ok (93.3%)**, errors `CAPTCHA: 7`, `TIMEOUT: 1`; 24 failed hops,
  13 retry hops; upstream SearXNG/DuckDuckGo hit a CAPTCHA episode near the end.
- **Batch 2** (`run-20261223T010052Z`, 120 rows) ran after the local SearXNG
  companion's `settings.yml` enabled additional keyless general-web engines
  (`bing`, `brave`, `qwant`, `yahoo`; now in `scripts/searxng.sh`):
  **120/120 ok (100%)**, 0 failed hops.
- **Combined**: 240 rows, **232/240 ok (96.7%)**; wall p50 **1600.37 ms**, p95
  **3203.52 ms**, p99 **5028.00 ms**, max 5619.52 ms; `triweb`-reported elapsed
  p50 1554.68 ms, p95 3151.09 ms, p99 4935.99 ms.
- **Provider failures/recovery**: 24 failed hops out of 270 attempt hops
  (8.9%); 8 rows saw provider failures. Cross-query provider episodes:
  `ddg_html` 13/14 recovered (92.9%, median time-to-recovery 9.93 s, max
  155.53 s), `searxng` 1/1 recovered (7.71 s), `ddg_lite` 0/1 recovered.
  Intra-query recovery was 0/8 because during the CAPTCHA episode the fallback
  hops also failed within the 5 s budget. Batch 2's 100% shows provider
  recovery over time after enabling additional SearXNG engines.
- **Days observed: 1** (`2026-12-23`); `multi_day_observed: false`. Re-running
  the resumable script daily appends timestamped rows to the same JSONL; that
  command was not yet run on a second calendar day when this capture was
  written.

### Live 20-query reliability vs direct SearXNG JSON (`curl`)

Run: `TRIWEB="$PWD/triweb" python3 bench/live_reliability.py` against the local
SearXNG companion (alternating order; `triweb auto` uses `--top 10 --max-time
5000 --no-cache`; `curl -m 5` requests the same JSON endpoint). Raw rows:
`bench/results/live_reliability.json` (generated `2026-12-23T01:05:44Z`).

| Path | Success | Median wall | p95 wall | Mean wall | Error hops |
| --- | --- | --- | --- | --- | --- |
| `triweb auto` | 20/20 (100.0%) | 1378.9 ms | 3231.9 ms | 1600.4 ms | 0 |
| SearXNG JSON via `curl` | 20/20 (100.0%) | 1579.3 ms | 2644.2 ms | 1714.4 ms | 0 |

Median wall ratio `triweb/curl` = **0.873** (`-200.4 ms`). An earlier same-day
run before enabling the extra SearXNG engines was 20/20 vs 20/20 with ratio
0.996 (`-6.6 ms`); upstream engine selection and host load move these numbers
run to run. Both runs were within the +10% median-overhead gate.

### Live concurrency, memory, injected failure, and extraction

Run: `TRIWEB="$PWD/triweb" python3 bench/live_suite.py --full --searxng-url
http://127.0.0.1:8888 --backends searxng` writing
`bench/results/live_suite.json` (generated `2026-12-23T00:57:55Z`). Every
request disables the persistent cache (`--no-cache`, `TRIWEB_CACHE_TTL=0`,
unique temporary cache/HOME).

- **Concurrency** (independent `triweb` subprocesses, 24 requests per level,
  live SearXNG `--backends searxng --top 5`):

  | Concurrency | Errors | p50 ms | p95 ms | p99 ms | Throughput req/s |
  | --- | --- | --- | --- | --- | --- |
  | 1 | 0 | 1624.64 | 2600.38 | 3151.25 | 0.61 |
  | 2 | 0 | 1382.40 | 2165.53 | 2530.94 | 1.28 |
  | 4 | 0 | 1716.68 | 2183.21 | 2332.19 | 2.13 |
  | 8 | 0 | 2068.31 | 3216.87 | 3247.67 | 2.90 |
  | 16 | 3 (`TIMEOUT`, all `searxng`) | 3207.26 | 3876.78 | 4012.24 | 4.26 |

- **Live memory by `--top`** (minimal `python3 -S` launcher, 2 repeats each,
  fixed query, all runs ok and returned the requested count):

  | `--top` | Returned | RSS median MB | RSS min–max MB |
  | --- | --- | --- | --- |
  | 1 | 1 | 8.617 | 8.613–8.621 |
  | 5 | 5 | 8.615 | 8.613–8.617 |
  | 10 | 10 | 8.617 | 8.617–8.617 |
  | 25 | 25 | 8.735 | 8.617–8.852 |

- **Injected provider failure** (SearXNG URL deliberately set to unavailable
  `http://127.0.0.1:9`, so `auto` must fall back to live DDG HTML/Lite;
  10 queries): **9/10 ok (90.0%)**, all 10 rows recorded failed hops, 9/10
  recovered by fallback (`fallback: 9`, `retry: 0`). The one failed query
  (`q001`, `python official documentation`) failed `searxng`
  (`BACKEND_UNAVAILABLE`) and both DDG backends with HTTP 202 `CAPTCHA`; the
  captured run also observed a `ddg_lite` CAPTCHA fallback. These are live DDG
  responses, not scripted mocks.

- **Live page extraction** (`--extract 2`, 5 queries, `--no-cache`): 5 result
  pages extracted and 5 failed across 5 queries (all failures were `TIMEOUT:
  curl error 28`). Two page timeouts in the full-suite run measured 5162.5 ms
  and 5391.2 ms despite the 1800 ms per-page timeout setting, so those two
  queries took 8185/8374 ms total — **an observed violation of the intended
  5 s hard cap in the full-suite capture**, not reproduced by the local
  slow-page test (1810 ms page timeout / 2041 ms total for a 3000 ms budget)
  or by an immediate extract-only retest: `bench/results/live_extract_retest.json`
  recorded 5/5 queries ok in 3464–4758 ms wall, 8 pages ok and 2 timeouts
  (1822.5 ms and 2181.1 ms), pages `words` 265–329. The outlier cause was not
  isolated; it is recorded here honestly as a host/upstream timing anomaly and
  a test gap rather than hidden.
- **Live extraction cache replay**: repeating the first query with the
  persistent cache enabled returned `stats.cached: false` then `true`,
  results `3 → 3`, identical page text, and `page.cached` remained `false` on
  both runs (the documented marker-only replay behavior).

### Live geographic reliability (public proxy egress)

Run: `TRIWEB="$PWD/triweb" python3 bench/geo_bench.py --regions-file <local
region config> --limit 10 --backends ddg_html,ddg_lite --top 5 --retries 1
--max-time 5000 --per-query-timeout 12 --output bench/results/geo_live.jsonl
--summary-json bench/results/geo_live_summary.json`. Six labels were executed
(host direct plus five public free HTTP proxies); raw rows are in
`bench/results/geo_live.jsonl` and the summary (including observed egress and
failures) in `bench/results/geo_live_summary.json`. The local region config
held proxy URLs; it is not committed, and outputs record only scheme/mode and
observed egress metadata.

| Region label | Queries | ok | Errors | Wall p50 ms | Observed egress (ipinfo.io) | Expected match |
| --- | --- | --- | --- | --- | --- | --- |
| `host_direct` | 10 | 10 (100%) | none | 3731.61 | PH, Davao, 131.226.112.13 (AS139831 DITO) | true |
| `cm_proxy` | 10 | 0 (0%) | `TIMEOUT`: 10 | 4113.38 | CM, Garoua, 102.244.78.57 (AS36912 Orange Cameroun) | true |
| `gb_proxy` | 10 | 0 (0%) | `BACKEND_UNAVAILABLE`: 7, `TIMEOUT`: 3 | 4573.93 | GB, London, 8.208.98.106 (AS45102 Alibaba) | true |
| `us_proxy` | 10 | 0 (0%) | `TIMEOUT`: 10 | 4145.47 | egress probe timed out | n/a |
| `fi_proxy` | 10 | 0 (0%) | `TIMEOUT`: 10 | 4110.26 | egress probe timed out | n/a |
| `vn_proxy` | 10 | 0 (0%) | `TIMEOUT`: 10 | 4116.75 | egress probe timed out | n/a |

Egress verification recorded `verified_regions: ["host_direct","cm_proxy",
"gb_proxy"]` and `failed_regions: ["us_proxy","fi_proxy","vn_proxy"]`. All
proxied rows were failures: the free proxies were too slow or unreliable for
triweb's internal DDG caps (2200 ms vqd/HTML, 1800 ms Lite, 5 s total), and GB
returned `BACKEND_UNAVAILABLE` (TLS/certificate failures observed during proxy
screening, plus retries). `host_direct` succeeded 10/10 with 4 failed hops
(2 rows needed fallback between DDG HTML and Lite). Only these six measured
labels are reported; this is a small public-proxy sample on one host/day, not
a claim that triweb fails in those countries or that the proxy locations are
representative. Local SearXNG was not used for these rows because ambient
`NO_PROXY` bypasses it and its upstream fetches originate from the SearXNG
host's region (PH).

## Honest limitations

- **Offline mock scope**: all suite results come from loopback mocks and a
  loopback proxy, not public search providers. They test triweb's parsing,
  retry/fallback logic, output contract, family clustering and process costs.
- **Latency interpretation**: concurrent latency is dominated by subprocess
  spawn and loopback HTTP. Quick mode runs only 16 requests per concurrency
  level, so p95/p99 are noisy and should not be read as production or live
  provider latency. Shared runner CPU also affects levels 8–16.
- **Longitudinal scope**: the captured self-test ran one UTC day and simulated
  faults. It demonstrates resumable JSONL recording and summary logic only.
  Only days present in the JSONL are summarized (`days_count`); no multi-day
  claim is made.
- **Geographic scope**: the captured region self-test ran two loopback labels
  (`local_direct`, `local_proxy`), which are infrastructure labels, not
  geographic locations. Live results depend on the actual proxy/VPN exit
  nodes and provider behavior; only labels in `regions_measured` were executed.
  Proxy credentials are not written to results, but configured URLs live in
  your local config file—do not commit private proxies.
- **Reliability rates**: scripted fault scenarios are selective rather than a
  random sample of provider behavior; the reported failure/fallback/recovery
  rates describe these scenarios only.
- **Independence accuracy**: labels encode an explicit policy (e.g. Google
  verticals and Startpage, Bing/Yahoo/Ecosia/Qwant syndication aliases,
  Wikimedia/Wikipedia/Wikidata aliases collapse to one family, DuckDuckGo/ddg
  abbreviation). The expanded mapping now passes all 19 labelled cases, but the
  mapping is still a heuristic alias table; unknown engines hash into a
  synthetic family and new engines may be misclassified. Extend
  `bench/independence_labels.json` as mappings evolve.
- **Memory**: `ru_maxrss` is a process high-water mark on Linux, includes
  baseline runtime and mock overhead, and varies little because the mock
  result set is small (30 distinct-host results). The minimal `python3 -S`
  launcher avoids parent-RSS inflation but still has a ~7 MiB baseline; the
  values measure this offline process, not live page extraction or
  whole-system memory.
- **Feature coverage boundary**: the six runtime sections disable the
  persistent cache and do not exercise `--extract` page fetching, calibrated
  confidence, the v1.3 YouTube backend or real DDG cookie persistence. Those
  features are tested deterministically in `tests/run_tests.py`, evaluated in
  [`CALIBRATION.md`](CALIBRATION.md), and (for v1.3) probed only by the
  two-query `bench/results/v13_live_probe.json` capture.
- **Version provenance**: `v13_offline_checks.json` records the `triweb 1.3`
  version string but not the binary SHA-256; the v1.3 live probe records the
  binary SHA-256 and sanitizes cache paths. Offline numbers can drift on this
  noisy host. Earlier v1.2 `advanced_bench.json` and v1.2 live captures are
  historical and separately labeled.
- **No private paths**: generated results and docs use relative repository
  paths and no private absolute paths or proxy URLs.
