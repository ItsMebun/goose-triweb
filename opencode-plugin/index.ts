// SPDX-License-Identifier: MIT
// OpenCode V2 server plugin exposing the compiled Goose binary `triweb`
// as a first-class typed tool (`triweb_search`, namespace `triweb`).
//
// Discovery: copy this file to ~/.config/opencode/plugins/triweb.ts
// (or a project's .opencode/plugins/triweb.ts).  OpenCode loads plugin files
// automatically; no config entry is required.  Tested with OpenCode v2.6.6.
//
// This tool is distinct from the native `websearch` tool: it never shadows it.
// It calls a keyless, provenance-aware triangulated search binary built in Goose.

import { Plugin } from "@opencode/plugin"
import { execFile } from "node:child_process"
import { homedir } from "node:os"
import { join } from "node:path"

type Freshness = "any" | "day" | "week" | "month" | "year"
type Mode = "balanced" | "primary" | "recent"

interface TriwebEvidence {
  backend: "searxng" | "ddg_html" | "ddg_lite" | "youtube" | "mwmbl" | "wikipedia"
  engine: string
  family: string
  rank: number
}

interface TriwebPage {
  ok: boolean
  status: number
  url: string
  text: string
  truncated: boolean
  words: number
  content_type: string
  cached: boolean
  elapsed_ms: number
  error: string | null
}

interface TriwebResult {
  rank: number
  title: string
  url: string
  snippet: string
  engine: string
  engines: string[]
  backends: string[]
  source_families: string[]
  score: number
  confidence: number
  confidence_raw?: number
  confidence_label: "high" | "medium" | "low"
  corroborated: boolean
  coverage: number
  grounding: number
  missing_terms: string[]
  published_year: number | null
  provenance: {
    canonical_url: string
    host: string
    publisher: string
    backend_count: number
    family_count: number
    evidence: TriwebEvidence[]
  }
  page?: TriwebPage
  components: Record<string, number | boolean>
}

interface TriwebDoc {
  schema: "triweb.result.v1"
  ok: boolean
  error?: { code: string; message: string; retryable?: boolean }
  query?: Record<string, unknown>
  results: TriwebResult[]
  triangulation?: Record<string, unknown>
  hops?: Array<Record<string, unknown>>
  stats?: Record<string, unknown>
}

interface SearchInput {
  query: string
  top?: number
  domain?: string
  freshness?: Freshness
  mode?: Mode
  backends?: string
  searxng_url?: string
  retries?: number
  max_time_ms?: number
  extract?: number
  cache_ttl?: number
  no_cache?: boolean
  refresh_cache?: boolean
  tls_profile?: string
  captcha?: "off" | "auto" | "http"
  captcha_timeout_ms?: number
}

interface RunOutcome {
  stdout: string
  stderr: string
  code: number | null
  spawnError?: string
}

function runTriweb(binary: string, args: string[], signal: AbortSignal, timeout: number): Promise<RunOutcome> {
  return new Promise((resolveRun) => {
    execFile(
      binary,
      args,
      { encoding: "utf8", maxBuffer: 16 * 1024 * 1024, signal, timeout },
      (error, stdout, stderr) => {
        const err = error as (NodeJS.ErrnoException & { code?: number | string }) | null
        let code: number | null = 0
        let spawnError: string | undefined
        if (err) {
          if (typeof err.code === "number") code = err.code
          else if (err.code === "ABORT_ERR" || (error as { killed?: boolean })?.killed) code = null
          else {
            code = null
            spawnError = err.message
          }
        }
        resolveRun({ stdout: stdout ?? "", stderr: stderr ?? "", code, spawnError })
      },
    )
  })
}

export default Plugin.define({
  id: "triweb",
  async setup(ctx) {
    const binary =
      (ctx.options?.binary as string | undefined) ??
      process.env.TRIWEB_BIN ??
      join(homedir(), ".local/bin/triweb")

    await ctx.tool.transform((editor) => {
      editor.namespace({
        name: "triweb",
        description:
          "Keyless, no-API-key, provenance-aware web search via the Goose-built triangulated search binary triweb",
      })
      editor.add({
        name: "search",
        description:
          "Keyless, no API key, provenance-aware web search for public internet results. " +
          "triweb fuses independent search backends (SearXNG if configured, DuckDuckGo HTML, DuckDuckGo Lite, direct YouTube search when domain=youtube.com, " +
          "Mwmbl small-web JSON and Wikipedia MediaWiki API fallbacks), " +
          "clusters duplicate URLs, and scores each result with query-term grounding, distinct-source corroboration, " +
          "rank, freshness and source prior. Use this tool when you need public web results with explicit provenance, " +
          "confidence, missing terms, per-backend error/hop ledger, and typed errors (RATE_LIMITED, BLOCKED, CAPTCHA, " +
          "TIMEOUT, NO_RESULTS, BACKEND_UNAVAILABLE). It requires no API key. " +
          "Do NOT use this for local repository search, file lookup, or code search in the current project; use " +
          "native grep/glob/read tools for local files. This is not the built-in `websearch` tool and does not replace it. " +
          "Returns typed JSON (schema triweb.result.v1) with title, url, snippet, engine, engines, backends, " +
          "source_families, score, confidence, confidence_label, corroborated, coverage, grounding, missing_terms, " +
          "provenance.evidence, optional extracted page text, triangulation, hops and stats. " +
          "Successful JSON results are persisted in a local cache (TTL 300s by default; set cache_ttl=0 or no_cache to disable) " +
          "and can optionally fetch/extract top result pages with extract=N. " +
          "By default it cascades SearXNG -> YouTube (youtube.com only) -> DDG HTML -> DDG Lite -> Mwmbl -> Wikipedia and returns the first backend with results; " +
          "set backends to 'all' to fan out and merge cross-backend evidence. " +
          "Transport uses coherent browser profiles aligned with TLS/HTTP2 impersonation, persistent per-profile DDG cookie jars (cleared on CAPTCHA/block), DDG Lite warmup+POST session flow, " +
          "challenge/block detection with content-wins precedence, persistent per-backend health cooldown (disable with TRIWEB_HEALTH=0), " +
          "bounded retry backoff, optional TRIWEB_PROXY, optional libcurl-impersonate TLS/HTTP2 fingerprint impersonation (tls_profile), " +
          "and an optional local CAPTCHA/challenge companion (captcha off|auto|http, built-in ArvanCloud decoder plus optional PyPasser HTTP/browser solvers).",
        input: {
          type: "object",
          properties: {
            query: {
              type: "string",
              minLength: 1,
              maxLength: 512,
              description: "Web search query text. Non-ASCII queries are supported.",
            },
            top: {
              type: "integer",
              minimum: 1,
              maximum: 25,
              description: "Maximum number of ranked results to return (default 8, capped at 25).",
            },
            domain: {
              type: "string",
              description: "Optional domain filter such as example.com; matches the domain and its subdomains. For youtube.com domains, auto/all also enable direct YouTube search; domain-filtered searches bypass the 2-per-host publisher diversity cap.",
            },
            freshness: {
              type: "string",
              enum: ["any", "day", "week", "month", "year"],
              description: "Freshness hint passed to backends and used by the recent scoring mode (default any).",
            },
            mode: {
              type: "string",
              enum: ["balanced", "primary", "recent"],
              description: "Scoring weight preset: balanced (default), primary (favours authoritative hosts), or recent.",
            },
            backends: {
              type: "string",
              description:
                "Backend selection: 'auto' (default cascade searxng -> youtube for youtube.com -> ddg_html -> ddg_lite -> mwmbl -> wikipedia), " +
                "'all' (merge all evidence), or a comma list of searxng,ddg_html,ddg_lite,youtube,mwmbl,wikipedia.",
            },
            searxng_url: {
              type: "string",
              description:
                "Optional SearXNG base URL. Overrides SEARXNG_URL and ~/.local/share/triweb/searxng.url.",
            },
            retries: {
              type: "integer",
              minimum: 0,
              maximum: 3,
              description: "Extra attempts per backend on retryable errors with header-profile rotation and bounded backoff (default 1).",
            },
            max_time_ms: {
              type: "integer",
              minimum: 100,
              maximum: 5000,
              description: "Hard wall-clock budget in milliseconds (default 5000, capped at 5000).",
            },
            extract: {
              type: "integer",
              minimum: 0,
              maximum: 25,
              description:
                "Fetch and extract readable text from the top N results into result.page (default 0). " +
                "Respects the global wall-clock budget; inaccessible pages return page.ok=false without failing the search.",
            },
            cache_ttl: {
              type: "integer",
              minimum: 0,
              maximum: 86400,
              description:
                "Persistent search cache TTL in seconds (default 300, env TRIWEB_CACHE_TTL; 0 disables). " +
                "Successful JSON responses are cached under TRIWEB_CACHE_DIR or ~/.cache/triweb and marked stats.cached=true on replay.",
            },
            no_cache: {
              type: "boolean",
              description: "Disable persistent search cache reads and writes for this call.",
            },
            refresh_cache: {
              type: "boolean",
              description: "Ignore any cached response for this query and overwrite the cache entry with fresh results.",
            },
            tls_profile: {
              type: "string",
              description:
                "TLS/HTTP2 fingerprint profile: auto (default, aligns with rotating browser profile), off (stock libcurl), " +
                "chrome, safari, firefox, or an explicit libcurl-impersonate target such as chrome116/safari15_5/ff117. " +
                "Requires optional libcurl-impersonate under ~/.local/share/triweb/tls or the system library path; otherwise transparently falls back to stock libcurl.",
            },
            captcha: {
              type: "string",
              enum: ["off", "auto", "http"],
              description:
                "Automatic CAPTCHA/challenge solving mode (default auto): off disables the helper, auto allows pure-HTTP and optional browser solvers, " +
                "http restricts to pure-HTTP solvers. Requires the optional local triweb_captcha.py helper and, for non-ArvanCloud challenges, optional PyPasser/browser packages.",
            },
            captcha_timeout_ms: {
              type: "integer",
              minimum: 100,
              maximum: 60000,
              description: "Maximum time for one CAPTCHA helper solve in milliseconds (default 12000, clamped to the remaining query budget).",
            },
          },
          required: ["query"],
          additionalProperties: false,
        },
        options: { namespace: "triweb", codemode: true },
        execute: async (rawInput, context) => {
          const input = (rawInput ?? {}) as SearchInput
          const fail = (code: string, message: string) => ({
            content: JSON.stringify({
              schema: "triweb.result.v1",
              ok: false,
              error: { code, message },
              results: [],
            }),
          })

          if (typeof input.query !== "string" || input.query.trim().length === 0) {
            return fail("USAGE", "query must be a non-empty string.")
          }
          const maxTime = typeof input.max_time_ms === "number" ? Math.max(100, Math.min(5000, Math.trunc(input.max_time_ms))) : 5000
          const args = ["query", "--query", input.query, "--max-time", String(maxTime)]
          if (typeof input.top === "number") args.push("--top", String(Math.trunc(input.top)))
          if (typeof input.domain === "string" && input.domain.length > 0) args.push("--domain", input.domain)
          if (input.freshness) args.push("--freshness", input.freshness)
          if (input.mode) args.push("--mode", input.mode)
          if (typeof input.backends === "string" && input.backends.length > 0) args.push("--backends", input.backends)
          if (typeof input.searxng_url === "string" && input.searxng_url.length > 0) args.push("--searxng-url", input.searxng_url)
          if (typeof input.retries === "number") args.push("--retries", String(Math.trunc(input.retries)))
          if (typeof input.extract === "number") args.push("--extract", String(Math.trunc(input.extract)))
          if (typeof input.cache_ttl === "number") args.push("--cache-ttl", String(Math.trunc(input.cache_ttl)))
          if (input.no_cache === true) args.push("--no-cache")
          if (input.refresh_cache === true) args.push("--refresh-cache")
          if (typeof input.tls_profile === "string" && input.tls_profile.length > 0) args.push("--tls-profile", input.tls_profile)
          if (input.captcha) args.push("--captcha", input.captcha)
          if (typeof input.captcha_timeout_ms === "number") {
            const captchaTimeout = Math.max(100, Math.min(60000, Math.trunc(input.captcha_timeout_ms)))
            args.push("--captcha-timeout", String(captchaTimeout))
          }

          const outcome = await runTriweb(binary, args, context.signal, maxTime + 3000)
          if (outcome.spawnError) {
            return fail(
              "TRIWEB_UNAVAILABLE",
              `Could not run triweb at ${binary}: ${outcome.spawnError}. Build it with 'goose build triweb.goose' and set TRIWEB_BIN if needed.`,
            )
          }
          if (outcome.stdout.trim().length === 0) {
            return fail(
              "TRIWEB_OUTPUT_INVALID",
              `triweb produced no output (exit ${outcome.code}): ${(outcome.stderr || "").slice(0, 1000)}`,
            )
          }
          let doc: TriwebDoc
          try {
            doc = JSON.parse(outcome.stdout) as TriwebDoc
          } catch {
            return fail(
              "TRIWEB_OUTPUT_INVALID",
              `triweb did not return JSON (exit ${outcome.code}): ${(outcome.stderr || outcome.stdout).slice(0, 2000)}`,
            )
          }
          if (!doc || doc.schema !== "triweb.result.v1" || typeof doc.ok !== "boolean" || !Array.isArray(doc.results)) {
            return fail("TRIWEB_OUTPUT_INVALID", "triweb returned an unexpected result schema.")
          }
          // Typed backend errors (RATE_LIMITED, BLOCKED, CAPTCHA, TIMEOUT,
          // NO_RESULTS, BACKEND_UNAVAILABLE, USAGE) are returned as valid JSON
          // so the model can inspect error.code, hops and retryable.
          return { content: JSON.stringify(doc) }
        },
      })
    })
  },
})
