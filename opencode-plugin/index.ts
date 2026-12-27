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
  graph?: "on" | "off"
  graph_space?: string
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

type GraphAction = "path" | "expand" | "connect" | "diff" | "contradictions" | "explain"

interface GraphInput {
  action: GraphAction
  from?: string
  to?: string
  entity?: string
  edge_id?: string
  graph_space?: string
  depth?: number
  max_hops?: number
  relations?: string
  since?: string | number
  limit?: number
  evidence?: boolean
  extract?: number
  backends?: string
  searxng_url?: string
  retries?: number
  budget_ms?: number
  tls_profile?: string
  captcha?: "off" | "auto" | "http"
  captcha_timeout_ms?: number
  no_cache?: boolean
}

const GRAPH_MAX_NODES = 25
const GRAPH_MAX_EDGES = 50
const GRAPH_MAX_BYTES = 16 * 1024

/** Bound a triweb.graph.v1 response to a compact, model-friendly budget. */
function capGraphDoc(raw: unknown): string {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return JSON.stringify({ schema: "triweb.graph.v1", ok: false, error: { code: "TRIWEB_OUTPUT_INVALID", message: "triweb graph returned a non-object JSON value." }, paths: [] })
  }
  const doc = raw as Record<string, unknown>
  const out: Record<string, unknown> = { ...doc }
  let truncated = false
  const capList = (container: Record<string, unknown>) => {
    if (Array.isArray(container.nodes) && container.nodes.length > GRAPH_MAX_NODES) {
      container.nodes = container.nodes.slice(0, GRAPH_MAX_NODES)
      truncated = true
    }
    if (Array.isArray(container.edges) && container.edges.length > GRAPH_MAX_EDGES) {
      container.edges = container.edges.slice(0, GRAPH_MAX_EDGES)
      truncated = true
    }
  }
  if (out.result && typeof out.result === "object" && !Array.isArray(out.result)) capList(out.result as Record<string, unknown>)
  if (Array.isArray(out.paths)) {
    for (const path of out.paths) {
      if (path && typeof path === "object" && !Array.isArray(path)) capList(path as Record<string, unknown>)
    }
  }
  out.caps = { nodes: GRAPH_MAX_NODES, edges: GRAPH_MAX_EDGES, bytes: GRAPH_MAX_BYTES }
  if (truncated) out.output_truncated = true
  let text = JSON.stringify(out)
  if (Buffer.byteLength(text, "utf8") <= GRAPH_MAX_BYTES) return text

  // Still too large: keep one proof record per edge, then trim the largest object arrays deterministically.
  const stripEvidence = (node: unknown): void => {
    if (!node || typeof node !== "object") return
    if (Array.isArray(node)) {
      for (const item of node) stripEvidence(item)
      return
    }
    const obj = node as Record<string, unknown>
    if (Array.isArray(obj.evidence) && obj.evidence.length > 1) {
      obj.evidence = obj.evidence.slice(0, 1)
      obj.evidence_truncated = true
      truncated = true
    }
    for (const key of Object.keys(obj)) stripEvidence(obj[key])
  }
  stripEvidence(out)
  out.output_truncated = true
  text = JSON.stringify(out)
  let guard = 0
  while (Buffer.byteLength(text, "utf8") > GRAPH_MAX_BYTES && guard < 200) {
    guard++
    const candidates: Array<{ arr: unknown[]; size: number }> = []
    const collect = (node: unknown, depth: number): void => {
      if (!node || typeof node !== "object" || depth > 8) return
      if (Array.isArray(node)) {
        if (node.length > 0 && node.some((x) => x !== null && typeof x === "object")) {
          candidates.push({ arr: node, size: JSON.stringify(node).length })
        }
        for (const item of node) collect(item, depth + 1)
        return
      }
      const obj = node as Record<string, unknown>
      for (const key of Object.keys(obj)) collect(obj[key], depth + 1)
    }
    collect(out, 0)
    if (candidates.length === 0) break
    candidates.sort((a, b) => b.size - a.size)
    candidates[0].arr.pop()
    out.output_truncated = true
    text = JSON.stringify(out)
  }
  if (Buffer.byteLength(text, "utf8") > GRAPH_MAX_BYTES) {
    // Last-resort bounded summary; still valid triweb.graph.v1 JSON.
    return JSON.stringify({
      schema: "triweb.graph.v1",
      ok: false,
      error: { code: "OUTPUT_TRUNCATED", message: "graph response exceeded the 16 KiB plugin output cap; narrow the query with --limit/--depth or use the CLI." },
      paths: [],
      caps: { nodes: GRAPH_MAX_NODES, edges: GRAPH_MAX_EDGES, bytes: GRAPH_MAX_BYTES },
      output_truncated: true,
    })
  }
  return text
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
          "and an optional local CAPTCHA/challenge companion (captcha off|auto|http, built-in ArvanCloud decoder plus optional PyPasser HTTP/browser solvers). " +
          "Set graph='on' (with optional graph_space) to ingest exact-quote relation evidence from results (and extracted pages) into the local headless evidence graph; use triweb_graph to query/path/expand/connect that memory.",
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
            graph: {
              type: "string",
              enum: ["on", "off"],
              description:
                "Opt in to headless evidence graph ingestion for this query (default off, env TRIWEB_GRAPH). " +
                "Graph mode bypasses the response cache so fresh evidence is mined, and adds a compact graph summary to the JSON result.",
            },
            graph_space: {
              type: "string",
              pattern: "^[A-Za-z0-9._-]{1,32}$",
              description: "Graph space name (1..32 safe chars, default 'default', env TRIWEB_GRAPH_SPACE).",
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
          if (input.graph === "on" || input.graph === "off") args.push("--graph", input.graph)
          if (typeof input.graph_space === "string" && input.graph_space.length > 0) args.push("--graph-space", input.graph_space)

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
      editor.add({
        name: "graph",
        description:
          "Query and grow the local headless evidence graph built by triweb query --graph on. " +
          "Browserless, daemonless, proof-carrying JSONL memory: every edge stores an exact source quote, source URL/host/family, backend, query, timestamps and confidence/status; no LLM-generated edges. " +
          "Actions: path (from,to: proof-carrying paths), expand (entity: neighborhood with optional evidence), " +
          "connect (from,to: local-first path search; if disconnected, searches the web and ingests new evidence, " +
          "or records an expiring no_evidence receipt), diff (changed observations since a time), " +
          "contradictions (functional/reverse conflicts), explain (edge_id: full receipts). " +
          "Responses use schema triweb.graph.v1 and are capped to 25 nodes, 50 edges and 16 KiB. " +
          "Graph persistence is opt-in per workspace/space; pass graph_space to isolate projects. " +
          "Use this when a task needs remembered entities/relations across searches, negative evidence, or contradiction/freshness proof rather than a fresh flat web result list.",
        input: {
          type: "object",
          properties: {
            action: {
              type: "string",
              enum: ["path", "expand", "connect", "diff", "contradictions", "explain"],
              description: "Graph operation to run.",
            },
            from: { type: "string", description: "Source entity for path/connect." },
            to: { type: "string", description: "Target entity for path/connect." },
            entity: { type: "string", description: "Entity name for expand." },
            edge_id: { type: "string", description: "Edge id for explain (from path/expand/contradictions output)." },
            graph_space: {
              type: "string",
              pattern: "^[A-Za-z0-9._-]{1,32}$",
              description: "Graph space name (default 'default', env TRIWEB_GRAPH_SPACE).",
            },
            depth: { type: "integer", minimum: 1, maximum: 3, description: "Expansion depth for expand (1..3, default 1)." },
            max_hops: { type: "integer", minimum: 1, maximum: 5, description: "Maximum hops for path/connect (1..5, default 3)." },
            relations: { type: "string", description: "Optional comma list of predicates to traverse." },
            since: { type: "string", description: "For diff: epoch seconds or YYYY-MM-DD lower bound (default last 24h)." },
            limit: { type: "integer", minimum: 1, maximum: 200, description: "Result/item limit for expand/entities-like actions (1..200)." },
            evidence: { type: "boolean", description: "Include full per-observation receipts for edges." },
            extract: { type: "integer", minimum: 0, maximum: 25, description: "For connect web fallback: extract top N pages before ingesting." },
            backends: { type: "string", description: "For connect web fallback: same backend selection as triweb_search (auto, all, or comma list)." },
            searxng_url: { type: "string", description: "Optional SearXNG base URL for connect web fallback." },
            retries: { type: "integer", minimum: 0, maximum: 3, description: "Retries for connect web fallback (0..3)." },
            budget_ms: { type: "integer", minimum: 100, maximum: 5000, description: "Wall-clock budget for connect web fallback (100..5000 ms)." },
            tls_profile: { type: "string", description: "TLS/HTTP2 profile for connect web fallback (auto/off/chrome/safari/firefox/target)." },
            captcha: { type: "string", enum: ["off", "auto", "http"], description: "CAPTCHA helper mode for connect web fallback." },
            captcha_timeout_ms: { type: "integer", minimum: 100, maximum: 60000, description: "CAPTCHA helper timeout for connect web fallback." },
            no_cache: { type: "boolean", description: "For connect web fallback: disable response cache reads/writes." },
          },
          required: ["action"],
          additionalProperties: false,
        },
        options: { namespace: "triweb", codemode: true },
        execute: async (rawInput, context) => {
          const input = (rawInput ?? {}) as GraphInput
          const fail = (code: string, message: string) => ({
            content: JSON.stringify({
              schema: "triweb.graph.v1",
              ok: false,
              error: { code, message },
              paths: [],
              caps: { nodes: GRAPH_MAX_NODES, edges: GRAPH_MAX_EDGES, bytes: GRAPH_MAX_BYTES },
            }),
          })
          const validActions: GraphAction[] = ["path", "expand", "connect", "diff", "contradictions", "explain"]
          if (!validActions.includes(input.action)) return fail("USAGE", "action must be path, expand, connect, diff, contradictions, or explain.")
          const args = ["graph", input.action]
          const positionals: string[] = []
          const needFromTo = input.action === "path" || input.action === "connect"
          if (needFromTo) {
            if (typeof input.from !== "string" || input.from.trim().length === 0 || typeof input.to !== "string" || input.to.trim().length === 0) {
              return fail("USAGE", `${input.action} requires non-empty from and to entity names.`)
            }
            positionals.push(input.from, input.to)
          } else if (input.action === "expand") {
            if (typeof input.entity !== "string" || input.entity.trim().length === 0) return fail("USAGE", "expand requires a non-empty entity.")
            positionals.push(input.entity)
          } else if (input.action === "explain") {
            if (typeof input.edge_id !== "string" || input.edge_id.trim().length === 0) return fail("USAGE", "explain requires a non-empty edge_id.")
            positionals.push(input.edge_id)
          }
          if (typeof input.graph_space === "string" && input.graph_space.length > 0) args.push("--graph-space", input.graph_space)
          if (typeof input.depth === "number") args.push("--depth", String(Math.max(1, Math.min(3, Math.trunc(input.depth)))))
          if (typeof input.max_hops === "number") args.push("--max-hops", String(Math.max(1, Math.min(5, Math.trunc(input.max_hops)))))
          if (typeof input.relations === "string" && input.relations.length > 0) args.push("--relations", input.relations)
          if (input.since !== undefined && input.since !== null && String(input.since).length > 0) args.push("--since", String(input.since))
          if (typeof input.limit === "number") args.push("--limit", String(Math.max(1, Math.min(200, Math.trunc(input.limit)))))
          if (input.evidence === true) args.push("--evidence")
          if (typeof input.extract === "number") args.push("--extract", String(Math.max(0, Math.min(25, Math.trunc(input.extract)))))
          if (typeof input.backends === "string" && input.backends.length > 0) args.push("--backends", input.backends)
          if (typeof input.searxng_url === "string" && input.searxng_url.length > 0) args.push("--searxng-url", input.searxng_url)
          if (typeof input.retries === "number") args.push("--retries", String(Math.max(0, Math.min(3, Math.trunc(input.retries)))))
          const budget = typeof input.budget_ms === "number" ? Math.max(100, Math.min(5000, Math.trunc(input.budget_ms))) : 5000
          if (input.action === "connect") args.push("--budget-ms", String(budget))
          if (typeof input.tls_profile === "string" && input.tls_profile.length > 0) args.push("--tls-profile", input.tls_profile)
          if (input.captcha) args.push("--captcha", input.captcha)
          if (typeof input.captcha_timeout_ms === "number") {
            args.push("--captcha-timeout", String(Math.max(100, Math.min(60000, Math.trunc(input.captcha_timeout_ms)))))
          }
          if (input.no_cache === true) args.push("--no-cache")
          // Options must precede "--": the CLI treats every token after "--" as positional.
          if (positionals.length > 0) args.push("--", ...positionals)

          const outcome = await runTriweb(binary, args, context.signal, budget + 3000)
          if (outcome.spawnError) {
            return fail(
              "TRIWEB_UNAVAILABLE",
              `Could not run triweb at ${binary}: ${outcome.spawnError}. Build it with 'goose build triweb.goose' and set TRIWEB_BIN if needed.`,
            )
          }
          if (outcome.stdout.trim().length === 0) {
            return fail(
              "TRIWEB_OUTPUT_INVALID",
              `triweb graph produced no output (exit ${outcome.code}): ${(outcome.stderr || "").slice(0, 1000)}`,
            )
          }
          let doc: unknown
          try {
            doc = JSON.parse(outcome.stdout)
          } catch {
            return fail(
              "TRIWEB_OUTPUT_INVALID",
              `triweb graph did not return JSON (exit ${outcome.code}): ${(outcome.stderr || outcome.stdout).slice(0, 2000)}`,
            )
          }
          if (!doc || typeof doc !== "object" || Array.isArray(doc) || (doc as Record<string, unknown>).schema !== "triweb.graph.v1" || typeof (doc as Record<string, unknown>).ok !== "boolean") {
            return fail("TRIWEB_OUTPUT_INVALID", "triweb graph returned an unexpected result schema.")
          }
          return { content: capGraphDoc(doc) }
        },
      })
    })
  },
})
