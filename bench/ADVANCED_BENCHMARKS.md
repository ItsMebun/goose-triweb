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
forward proxy with an isolated temporary `HOME` and cache. The results in
`bench/results/advanced_bench.json` are from an actual quick run against
`triweb 1.2`; they are not simulated numbers.

The captured results reflect the v1.2 core: 19/19 source-family independence
cases pass after the expanded engine alias map (`ddg`, Google/Startpage, Bing/
Yahoo/Ecosia/Qwant, Brave, Mojeek, Wikimedia, Marginalia, Yandex, Baidu,
Seznam, Naver, Presearch, Kagi, Stract, Wiby/Mwmbl smallweb), and memory is now
measured through a minimal `python3 -S` launcher so the parent benchmark
process's resident set does not inflate child `ru_maxrss`. Persistent search
cache is disabled/isolated for every benchmark request (`TRIWEB_CACHE_TTL=0`
and a unique `TRIWEB_CACHE_DIR`), so cache hits do not silently change timing,
memory or fault-injection behavior. The new `--extract` page retrieval and
calibrated-confidence features are covered by the deterministic test suite and
[`CALIBRATION.md`](CALIBRATION.md), not by these six runtime sections.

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
| `bench/geo_bench.py` | Per-region runner and summary tool (offline loopback self-test or live proxies). |
| `bench/bench_mock.py` | Stdlib-only SearXNG/DDG mock, fault scripting, and loopback forward proxy. |
| `bench/queries_120.json` | 120 categorized benchmark queries (`q001`–`q120`) in 12 categories. |
| `bench/independence_labels.json` | External ground-truth labels for source-family independence cases. |
| `bench/regions.template.json` | Placeholder region/proxy configuration template using public example domains. |
| `bench/run_advanced.sh` | Thin wrapper around `bench/bench_suite.py`. |
| `bench/calibrate.py` | Deterministic local confidence-calibration fit/evaluation (PAVA isotonic, lookup table, Platt baseline, grouped CV). |
| `bench/calibration_dataset.json` | 59 synthetic known-answer fixtures (218 fixture results), no live data. |
| `bench/calibration.json` | Generated calibration metrics, blocks, lookup table and recommended thresholds. |
| `bench/CALIBRATION.md` | Human-readable calibration methodology, numbers and limitations. |
| `bench/results/advanced_bench.json` | Real captured quick-run output (2026-12-23, `triweb 1.2`), including raw rows and summaries. |

## Offline versus live

| Component | Default offline behavior | Live behavior |
| --- | --- | --- |
| `bench_suite.py --quick/--full` | All six sections use loopback mocks/proxies only. | Not available; never calls public internet. |
| `longitudinal_bench.py` | `--mock` / `--mock-faults` runs a self-test in a temporary directory. | Runs real queries against configured providers and appends timestamped JSONL rows. |
| `geo_bench.py` | `--mock-self-test` uses `local_direct` and `local_proxy` loopback labels. | Runs real queries once per configured region label via `TRIWEB_PROXY` (or direct). |

Live commands are opt-in. No multi-day live run and no real geographic-region
run were performed for the captured results, and this document makes no claims
about them.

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

## Captured quick-run summary

Run: `python3 bench/bench_suite.py --quick` on 2026-12-23 against `triweb 1.2
(Goose triangulated keyless websearch, Goose v2026.6)`. The detailed rows,
per-query breakdowns and raw requests are in
`bench/results/advanced_bench.json` (generated `2026-12-23T00:39:22Z`).

| Section | Captured quick result |
| --- | --- |
| 1. Longitudinal self-test | 12 rows, 11/12 ok (91.7%), 1 `CAPTCHA`; 12 failed hops, 8 retry hops; intra-query recovery 4/5 rows (80.0%), types `fallback: 2`, `retry: 2`. Days observed: 1. Wall p50/p95: 96.84/196.17 ms. |
| 2. Geo self-test | `local_direct`: 4/4 ok; `local_proxy`: 4/4 ok; loopback proxy forwarded 4 requests, 0 errors. |
| 3. Reliability faults | 15/15 scenario expectations met; 12/12 recoverable scenarios recovered (100%); hop failure 48.8% (20/41), query failure 25.0% (4/16); fallback 6/15 faulted scenarios (40.0%); retry recovery 5/5 (100%); time-to-recovery median 123.58 ms (min 72.3, max 728.11 ms); median attempts 1.0, median hops 3.0. |
| 4. Independence | **19/19 cases passed (100.0%)**; family-count, corroboration, exact-label and backend-count accuracy all 100.0%; failed cases: none. The previous v1.1 case `single_searxng_ddg_abbreviation_alias` now passes with the expanded alias map (`ddg` → DuckDuckGo family). |
| 5. Concurrency | 0 errors at levels 1, 2, 4, 8, 16; p50/p95 wall ms: 1 → 168.09/505.1, 2 → 342.79/586.14, 4 → 340.94/745.84, 8 → 241.84/363.48, 16 → 606.46/1424.31; throughput 4.71/5.25/9.3/27.43/9.52 req/s. Shared-host jitter affects these low-sample latencies. |
| 6. Memory | RSS median **8.684 MB** at `--top 1` and **8.715 MB** at `--top 25` (reported medians 8.594–8.715 MB across `--top` 1..25; min/max across repeats 8.5–8.715 MB; 2 repeats each; measured via the minimal `python3 -S` launcher); all runs returned the requested count (1, 2, 5, 8, 15, 25 results from a 30-result fixture). Earlier 10–23+ MB readings varied with host state/parent-RSS inflation and are superseded by this captured run. |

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
  persistent cache and do not exercise `--extract` page fetching or calibrated
  confidence. Those features are tested deterministically in
  `tests/run_tests.py` and evaluated in [`CALIBRATION.md`](CALIBRATION.md).
- **No private paths**: generated results and docs use relative repository
  paths and no private absolute paths or proxy URLs.
