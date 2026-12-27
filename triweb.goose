// SPDX-License-Identifier: MIT -- goose-triweb: keyless, provenance-aware triangulated web search in Goose.
// Logic: parsing, canonicalisation, clustering, scoring, fusion, retries, typed errors. C (net.c): byte transport only.
import std;
import os;
import json;
extern fn triweb_net_http(method: const u8[:], url: const u8[:], headers: const u8[:], body: const u8[:], profile: const u8[:], timeout_ms: i64, max_bytes: i64, follow: i32, resp: u8[>..]&, resp_headers: u8[>..]&, status_out: i32&, transport_out: i32&,
err: u8[>..]&) -> i32;
extern fn triweb_net_info(out: u8[>..]&) -> i32;
extern fn triweb_proc_run(command: const u8[:], input: const u8[:], timeout_ms: i64, out: u8[>..]&, err: u8[>..]&, exit_out: i32&, timed_out_out: i32&) -> i32;
extern fn triweb_graph_append(path: const u8[:], line: const u8[:], max_bytes: i64) -> i32;
let SCHEMA = "triweb.result.v1";
let GRAPH_SCHEMA = "triweb.graph.v1";
let VERSION = "triweb 1.6 (Goose triangulated keyless websearch + headless graph, Goose v2026.6)";
let GRAPH_MAX_BYTES = 524288;
let GRAPH_MAX_EVENTS = 1200;
let GRAPH_MAX_QUERY_EVENTS = 24;
let GRAPH_DEFAULT_NEG_TTL = 86400;
let MAX_EXTRACT = 2000;
let MAX_PAGE_BODY = 524288;
let DEFAULT_CACHE_TTL = 300;
let MAX_CACHE_TTL = 86400;
let S_EXTRACT: i32 = 6;
let DEFAULT_TOP = 8;
let MAX_TOP = 25;
let DEFAULT_MAX_MS = 5000;
let HARD_MAX_MS = 5000;
let MAX_BODY = 2097152;
let RR_K = 60.0;
let MAX_TERMS = 32;
let BACK_SEARXNG = 0;
let BACK_DDG_HTML = 1;
// small byte/string helpers
let BACK_DDG_LITE = 2;
let BACK_PAGE = 3;
let BACK_YOUTUBE = 4;
let BACK_MWMBL = 5;
let BACK_WIKIPEDIA = 6;
fn is_ws_byte(b: u8) -> bool { return b == ' ' || b == '\t' || b == '\n' || b == '\r'; }
fn is_digit(b: u8) -> bool { return b >= '0' && b <= '9'; }
fn is_alpha(b: u8) -> bool { return (b >= 'a' && b <= 'z') || (b >= 'A' && b <= 'Z'); }
fn is_word(b: u8) -> bool { return is_alpha(b) || is_digit(b) || b >= 128; }
fn lower_b(b: u8) -> u8 { if b >= 'A' && b <= 'Z' { return b + 32; } return b; }
fn hex_val(b: u8) -> i32 { if b >= '0' && b <= '9' { return (b - '0') as i32; } if b >= 'a' && b <= 'f' { return (b - 'a' + 10) as i32; } if b >= 'A' && b <= 'F' { return (b - 'A' + 10) as i32; } return -1; }
fn eq_lit(s: const u8[:], lit: const u8[:]) -> bool { if s.len != lit.len { return false; } for i in 0..s.len { if s[i] != lit[i] { return false; } } return true; }
fn find_sub_b(hay: const u8[:], needle: const u8[:], start: i64) -> i64 { if needle.len == 0 { return start; } if hay.len < needle.len { return -1; } let last = hay.len - needle.len; var i = if start < 0 { 0 } else { start };
while i <= last { var ok = true; var k = 0; while k < needle.len { if hay[i + k] != needle[k] { ok = false; break; } k++; } if ok { return i; } i++; } return -1; }
fn contains_ci_ascii(hay: const u8[:], needle: const u8[:]) -> bool { if needle.len == 0 { return true; } if hay.len < needle.len { return false; } var i = 0;
while i + needle.len <= hay.len { var ok = true; var k = 0; while k < needle.len { if lower_b(hay[i + k]) != needle[k] { ok = false; break; } k++; } if ok { return true; } i++; } return false; }
fn append_utf8(out: u8[>..]&, cp: i64) { if cp <= 0 || cp > 0x10FFFF { return; } if cp < 0x80 { out.push(cp as u8); } else if cp < 0x800 { out.push((0xC0 | (cp >> 6)) as u8); out.push((0x80 | (cp & 0x3F)) as u8); } else if cp < 0x10000 {
out.push((0xE0 | (cp >> 12)) as u8); out.push((0x80 | ((cp >> 6) & 0x3F)) as u8); out.push((0x80 | (cp & 0x3F)) as u8); } else { out.push((0xF0 | (cp >> 18)) as u8); out.push((0x80 | ((cp >> 12) & 0x3F)) as u8);
out.push((0x80 | ((cp >> 6) & 0x3F)) as u8); out.push((0x80 | (cp & 0x3F)) as u8); } }
fn url_encode(out: u8[>..]&, s: const u8[:], plus_spaces: bool) { let hexd = "0123456789ABCDEF"; for b in s { if is_alpha(b) || is_digit(b) || b == '-' || b == '_' || b == '.' || b == '~' { out.push(b); } else if plus_spaces && b == ' ' {
out.push('+'); } else { out.push('%'); out.push(hexd[((b >> 4) & 15) as i64] as u8); out.push(hexd[(b & 15) as i64] as u8); } } }
fn percent_decode(out: u8[>..]&, s: const u8[:], plus_spaces: bool) { var i = 0; while i < s.len { let b = s[i];
if b == '%' && i + 2 < s.len { let h = hex_val(s[i + 1]); let l = hex_val(s[i + 2]); if h >= 0 && l >= 0 { out.push(((h << 4) | l) as u8); i += 3; continue; } } if plus_spaces && b == '+' { out.push(' '); } else { out.push(b); } i++; } }
fn decode_entity(out: u8[>..]&, s: const u8[:], at: i64) -> i64 { let semi = find_sub_b(s, ";", at + 1); if semi < 0 || semi - at > 12 { return 0; } let body = s[at + 1..semi]; if eq_lit(body, "amp") { out.push('&'); return semi - at + 1; }
if eq_lit(body, "lt") { out.push('<'); return semi - at + 1; } if eq_lit(body, "gt") { out.push('>'); return semi - at + 1; } if eq_lit(body, "quot") { out.push('"'); return semi - at + 1; }
if eq_lit(body, "apos") { out.push('\''); return semi - at + 1; } if eq_lit(body, "nbsp") { out.push(' '); return semi - at + 1; } if body.len >= 2 && body[0] == '#' { var i = 1; var base: i64 = 10;
if body.len >= 3 && (body[1] == 'x' || body[1] == 'X') { base = 16; i = 2; } var cp: i64 = 0; var any = false;
while i < body.len { let v = if base == 16 { hex_val(body[i]) } else if is_digit(body[i]) { (body[i] - '0') as i32 } else { -1 }; if v < 0 { return 0; } cp = cp * base + (v as i64); any = true; i++; }
if any { append_utf8(out, cp); return semi - at + 1; } } return 0; }
fn clean_text(s: const u8[:]) -> u8[>..] { var out: u8[>..] = []; var i = 0; var in_tag = false; var pending = false; while i < s.len { let b = s[i]; if in_tag { if b == '>' { in_tag = false; } i++; continue; }
if b == '<' { in_tag = true; i++; continue; } if b == '&' { var ent: u8[>..] = []; let used = decode_entity(ent, s, i); if used > 0 {
if ent.len > 0 { if pending && out.len > 0 { out.push(' '); } pending = false; for x in ent { if is_ws_byte(x) { pending = true; } else { if pending && out.len > 0 { out.push(' '); } pending = false; out.push(x); } } } i += used; continue;
} } if is_ws_byte(b) { if out.len > 0 { pending = true; } i++; continue; } if pending && out.len > 0 { out.push(' '); } pending = false; out.push(b); i++; } return out; }
// query analysis: terms, anchors, stopwords
fn append_clean(out: u8[>..]&, s: const u8[:]) { let t = clean_text(s); for b in t { out.push(b); } }
struct Term { off: i32, len: i32, weight: f64, anchor: bool }
fn is_stopword(t: const u8[:]) -> bool {
let ws = "a an and are as at be but by for from had has have how i if in into is it its me my no not of on or our so than that the their them then there these they this to too up us was we were what when where which who why will with you your";
var start = 0; var i = 0;
while i <= ws.len { if i == ws.len || ws[i] == ' ' { if i > start { if t.len == i - start { var ok = true; var k = 0; while k < t.len { if t[k] != ws[start + k] { ok = false; break; } k++; } if ok { return true; } } } start = i + 1; } i++; }
return false; }
struct Raw { backend: i32, rank: i32, pub_year: i32, title_o: i32, title_l: i32, url_o: i32, url_l: i32, snip_o: i32, snip_l: i32, canon_o: i32, canon_l: i32, host_o: i32, host_l: i32, engine_o: i32, engine_l: i32, }
struct Hop { backend: i32, attempt: i32, stage: i32, status: i32, transport: i32, err: i32, results: i32, outcome: i32, url_o: i32, url_l: i32, msg_o: i32, msg_l: i32, elapsed_ms: f64, }
struct Page { ci: i32, ok: bool, status: i32, truncated: bool, cached: bool, ctype: i32, url_o: i32, url_l: i32, text_o: i32, text_l: i32, err_o: i32, err_l: i32, words: i64, elapsed: f64, }
root struct Work { blob: u8[>..] = [], qbuf: u8[>..] = [], terms: Term[>..] = [], qhash: u64 = 0, cookie: u8[>..] = [], raw: Raw[>..] = [], clusters: Cl[>..] = [], ev: Ev[>..] = [], hops: Hop[>..] = [], selected: i32[>..] = [],
host_counts: i32[>..] = [], qtext: u8[>..] = [], domain: u8[>..] = [], searx_url: u8[>..] = [], backend_sel: u8[>..] = [], backends: i32[>..] = [], cascade: bool = true, mode: i32 = 0, freshness: i32 = 0, top: i64 = 8, retries: i64 = 1,
max_ms: i64 = 5000, jsonl: bool = false, t0: i64 = 0, deadline: i64 = 0, last_count: i32 = 0, diversity_skipped: i64 = 0, extract_n: i64 = 0, cache_ttl: i64 = 300, cache_hit: bool = false, cache_refresh: bool = false, cache_dir: u8[>..] = [], pages: Page[>..] = [], tls_profile: u8[>..] = [], captcha_mode: i32 = 1, captcha_timeout: i64 = 12000, captcha_solved: i64 = 0, captcha_cookie: u8[>..] = [], captcha_ua: u8[>..] = [], captcha_token: u8[>..] = [], chal_url: u8[>..] = [], chal_body: u8[>..] = [], chal_rh: u8[>..] = [], chal_ua: u8[>..] = [], chal_status: i32 = 0,
graph_on: bool = false, graph_space: u8[>..] = [], graph_summary: u8[>..] = [], graph_cmd: bool = false, graph_evidence: bool = false, graph_depth: i64 = 1, graph_max_hops: i64 = 3, graph_limit: i64 = 40, graph_since: i64 = -1, graph_relations: u8[>..] = [], graph_export: u8[>..] = [], graph_negative_ttl: i64 = 86400, }
fn term_eq(ctx: Work&, ti: i64, tok: const u8[:]) -> bool { let t = ctx.terms[ti]; if t.len != tok.len as i32 { return false; } for k in 0..tok.len { if ctx.qbuf[t.off as i64 + k] != tok[k] { return false; } } return true; }
fn collect_terms(ctx: Work&, q: const u8[:], skip_stop: bool) { var i = 0; var in_quote = false; while i < q.len { let b = q[i]; if b == '"' { in_quote = !in_quote; i++; continue; }
if !is_word(b) { ctx.qhash = ctx.qhash * 131 + (b as u64); i++; continue; } var tok: u8[>..] = []; var has_digit = false; var has_upper = false; var upper_count = 0;
while i < q.len && is_word(q[i]) { let c = q[i]; if is_digit(c) { has_digit = true; } if c >= 'A' && c <= 'Z' { has_upper = true; upper_count++; } tok.push(lower_b(c)); ctx.qhash = ctx.qhash * 131 + (lower_b(c) as u64); i++; }
var skip = false; if skip_stop && !in_quote && is_stopword(tok) { skip = true; } if !skip && ctx.terms.len < MAX_TERMS { var dup = false; for ti in 0..ctx.terms.len { if term_eq(ctx, ti, tok) { dup = true; } } if !dup {
let off = ctx.qbuf.len as i32; for c in tok { ctx.qbuf.push(c); } let anchor = in_quote || has_digit || tok.len >= 10 || (has_upper && upper_count >= 2 && tok.len >= 3); ctx.terms.push(Term { off: off, len: tok.len as i32,
weight: if anchor { 1.6 } else { 1.0 }, anchor: anchor }); } } } }
fn analyze_query(ctx: Work&, q: const u8[:]) { ctx.qbuf.clear(); ctx.terms.clear(); ctx.qhash = 17; collect_terms(ctx, q, true); if ctx.terms.len == 0 { ctx.qbuf.clear(); ctx.terms.clear(); collect_terms(ctx, q, false); } }
fn field_has_term(field: const u8[:], tok: const u8[:]) -> bool { var i = 0; while i < field.len { if !is_word(field[i]) { i++; continue; } if field.len - i < tok.len { return false; } var ok = true; var k = 0;
while k < tok.len { if lower_b(field[i + k]) != tok[k] { ok = false; break; } k++; } if ok { let after = i + tok.len; if after >= field.len || !is_word(field[after]) { return true; } } while i < field.len && is_word(field[i]) { i++; } }
return false; }
fn year_from_text(s: const u8[:]) -> i32 { var i = 0; while i + 4 <= s.len { if is_digit(s[i]) && is_digit(s[i + 1]) && is_digit(s[i + 2]) && is_digit(s[i + 3]) { let y = ((s[i] - '0') as i32) * 1000 + ((s[i + 1] - '0') as i32) * 100 +
((s[i + 2] - '0') as i32) * 10 + ((s[i + 3] - '0') as i32); if y >= 1990 && y <= 2100 { if i + 4 == s.len || !is_digit(s[i + 4]) { return y; } } } i++; } return 0; }
// backends, evidence and clusters
fn current_year() -> i32 { let t = (time() as i64) / 86400; let z = t + 719468; let era = (if z >= 0 { z } else { z - 146096 }) / 146097; let doe = z - era * 146097; let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
let y = yoe + era * 400; let doy = doe - (365 * yoe + yoe / 4 - yoe / 100); let mp = (5 * doy + 2) / 153; let m = if mp < 10 { mp + 3 } else { mp - 9 }; return (if m <= 2 { y + 1 } else { y }) as i32; }
struct Ev { cluster: i32, backend: i32, rank: i32, family: i32, engine_o: i32, engine_l: i32, fam_o: i32, fam_l: i32, }
struct Cl { canon_o: i32, canon_l: i32, url_o: i32, url_l: i32, title_o: i32, title_l: i32, snip_o: i32, snip_l: i32, host_o: i32, host_l: i32, pub_year: i32, n_fam: i32, n_back: i32, n_ev: i32, best_rank: i32,
coverage: f64, title_coverage: f64, grounding: f64, rank_sig: f64, corr: f64, fresh: f64, sprior: f64, score: f64, confidence: f64, conf_raw: f64, label: i32, matched_mask: u64, anchor_missing: bool, fresh_known: bool, n_eng: i32, }
fn find_ci(hay: const u8[:], needle: const u8[:], start: i64) -> i64 { if needle.len == 0 { return start; } if hay.len < needle.len { return -1; } var i = if start < 0 { 0 } else { start };
while i + needle.len <= hay.len { var ok = true; var k = 0; while k < needle.len { if lower_b(hay[i + k]) != lower_b(needle[k]) { ok = false; break; } k++; } if ok { return i; } i++; } return -1; }
fn bytes_ends_with(hay: const u8[:], needle: const u8[:]) -> bool { if hay.len < needle.len { return false; } let s = hay.len - needle.len; for k in 0..needle.len { if hay[s + k] != needle[k] { return false; } } return true; }
fn bytes_starts_with(hay: const u8[:], needle: const u8[:]) -> bool { if hay.len < needle.len { return false; } for k in 0..needle.len { if hay[k] != needle[k] { return false; } } return true; }
fn blob_eq(ctx: Work&, ao: i32, al: i32, bo: i32, bl: i32) -> bool { if al != bl { return false; } for k in 0..al { if ctx.blob[ao as i64 + k] != ctx.blob[bo as i64 + k] { return false; } } return true; }
fn blob_put(ctx: Work&, s: const u8[:]) -> i32 { let off = ctx.blob.len as i32; for b in s { ctx.blob.push(b); } return off; }
fn blob_put_cap(ctx: Work&, s: const u8[:], cap: i64) -> i32, i32 { var n = s.len; var cut = false; if n > cap { n = cap; while n > 0 && (s[n - 1] & 0xC0) == 0x80 { n--; } cut = true; } let off = blob_put(ctx, s[..n]);
if cut { ctx.blob.push('.'); ctx.blob.push('.'); ctx.blob.push('.'); } return off, (ctx.blob.len as i32) - off; }
fn json_str(out: u8[>..]&, s: const u8[:]) { out.push('"'); let hexd = "0123456789abcdef"; for b in s { if b == '"' { out.push('\\'); out.push('"'); } else if b == '\\' { out.push('\\'); out.push('\\'); }
else if b == '\n' { out.push('\\'); out.push('n'); } else if b == '\r' { out.push('\\'); out.push('r'); } else if b == '\t' { out.push('\\'); out.push('t'); } else if b < 0x20 { out.push('\\'); out.push('u'); out.push('0'); out.push('0');
out.push(hexd[((b >> 4) & 15) as i64] as u8); out.push(hexd[(b & 15) as i64] as u8); } else { out.push(b); } } out.push('"'); }
fn json_num(out: u8[>..]&, v: f64, dec: i64) { var scale: i64 = 1; for i in 0..dec { scale *= 10; } var scaled = (v * (scale as f64) + 0.5) as i64; if scaled < 0 { out.push('-'); scaled = -scaled; } format_int(out, scaled / scale);
if dec > 0 { out.push('.'); var fr = scaled % scale; var div = scale / 10; while div > 0 { out.push((48 + (fr / div) % 10) as u8); div /= 10; } } }
fn backend_name(b: i32) -> const u8[:] { if b == 0 { return "searxng"; } if b == 1 { return "ddg_html"; } if b == 2 { return "ddg_lite"; } if b == 3 { return "page"; } if b == 4 { return "youtube"; } if b == 5 { return "mwmbl"; } if b == 6 { return "wikipedia"; } return "unknown"; }
fn stage_name(s: i32) -> const u8[:] { if s == 0 { return "vqd"; } if s == 1 { return "fetch"; } if s == 2 { return "html"; } if s == 3 { return "lite"; } if s == 4 { return "json"; } if s == 5 { return "cache"; } if s == 6 { return "extract"; } if s == 7 { return "youtube"; } if s == 8 { return "warmup"; } if s == 9 { return "mwmbl"; } if s == 10 { return "wikipedia"; } if s == 11 { return "health"; } if s == 12 { return "captcha"; } return "other"; }
fn engine_has(low: const u8[:], lit: const u8[:]) -> bool { return find_sub_b(low, lit, 0) >= 0; }
fn family_of(engine: const u8[:]) -> i32 { var low: u8[>..] = []; for b in engine { low.push(lower_b(b)); } if low.len == 0 { return 99; }
if engine_has(low, "duckduckgo") || eq_lit(low, "ddg") { return 0; } if engine_has(low, "google") || engine_has(low, "startpage") || eq_lit(low, "youtube") { return 1; }
if engine_has(low, "bing") || engine_has(low, "yahoo") || engine_has(low, "ecosia") || engine_has(low, "qwant") { return 2; }
if engine_has(low, "brave") { return 3; } if engine_has(low, "mojeek") { return 4; } if engine_has(low, "wikipedia") || engine_has(low, "wikidata") || engine_has(low, "wikimedia") { return 5; }
if engine_has(low, "marginalia") { return 7; } if engine_has(low, "yandex") { return 8; } if engine_has(low, "baidu") { return 9; }
if engine_has(low, "seznam") { return 10; } if engine_has(low, "naver") { return 11; } if engine_has(low, "presearch") { return 12; } if engine_has(low, "kagi") { return 13; }
if engine_has(low, "stract") { return 14; } if engine_has(low, "mwmbl") || engine_has(low, "wiby") { return 15; } return 100 + ((hash(low) % 700) as i32); }
fn family_label(f: i32, fallback: const u8[:]) -> u8[>..] { var o: u8[>..] = []; if f == 0 { o.append("duckduckgo"); } else if f == 1 { o.append("google"); } else if f == 2 { o.append("bing"); } else if f == 3 { o.append("brave"); }
else if f == 4 { o.append("mojeek"); } else if f == 5 { o.append("wikimedia"); } else if f == 7 { o.append("marginalia"); } else if f == 8 { o.append("yandex"); } else if f == 9 { o.append("baidu"); }
else if f == 10 { o.append("seznam"); } else if f == 11 { o.append("naver"); } else if f == 12 { o.append("presearch"); } else if f == 13 { o.append("kagi"); } else if f == 14 { o.append("stract"); } else if f == 15 { o.append("smallweb"); }
else { for b in fallback { o.push(lower_b(b)); if o.len >= 32 { break; } } if o.len == 0 { o.append("other"); } } return o; }
// URL canonicalisation, domain filter, raw evidence ingestion
struct UrlParts { ok: bool, url_o: i32, url_l: i32, canon_o: i32, canon_l: i32, host_o: i32, host_l: i32, }
fn host_char_ok(b: u8) -> bool { return is_alpha(b) || is_digit(b) || b == '.' || b == '-' || b == '_'; }
fn tracking_param(seg: const u8[:]) -> bool { var end = seg.len; for i in 0..seg.len { if seg[i] == '=' { end = i; break; } } if end == 0 { return true; } var key: u8[>..] = []; for i in 0..end { key.push(lower_b(seg[i])); }
if key.len >= 4 && key[0] == 'u' && key[1] == 't' && key[2] == 'm' && key[3] == '_' { return true; } return eq_lit(key, "ref") || eq_lit(key, "fbclid") || eq_lit(key, "gclid") ||
eq_lit(key, "mc_cid") || eq_lit(key, "mc_eid") || eq_lit(key, "igshid") || eq_lit(key, "yclid") || eq_lit(key, "msclkid") || eq_lit(key, "_ga") || eq_lit(key, "spm") || eq_lit(key, "rut") || eq_lit(key, "si"); }
fn canonicalize(ctx: Work&, raw: const u8[:]) -> UrlParts { let bad = UrlParts { ok: false, url_o: 0, url_l: 0, canon_o: 0, canon_l: 0, host_o: 0, host_l: 0 }; var st = 0; var en = min(raw.len, 2048);
while st < en && is_ws_byte(raw[st]) { st++; } while en > st && is_ws_byte(raw[en - 1]) { en--; } if en - st < 8 { return bad; } var s: u8[>..] = []; var i = st;
while i < en { if i + 5 <= en && raw[i] == '&' && raw[i + 1] == 'a' && raw[i + 2] == 'm' && raw[i + 3] == 'p' && raw[i + 4] == ';' { s.push('&'); i += 5; } else { s.push(raw[i]); i++; } } let ud = find_sub_b(s, "uddg=", 0);
if ud >= 0 { var enc: u8[>..] = []; var j = ud + 5; while j < s.len && s[j] != '&' && s[j] != '#' { enc.push(s[j]); j++; } var dec: u8[>..] = []; percent_decode(dec, enc, false); if dec.len >= 8 { s.clear(); for b in dec { s.push(b); } } }
if s.len < 2 { return bad; } if s[0] == '/' && s[1] == '/' { var t: u8[>..] = []; t.append("https:"); for b in s { t.push(b); } s.clear(); for b in t { s.push(b); } } let sep = find_sub_b(s, "://", 0); if sep <= 0 { return bad; }
var scheme: u8[>..] = []; for k in 0..sep { scheme.push(lower_b(s[k])); } if !eq_lit(scheme, "http") && !eq_lit(scheme, "https") { return bad; } let hs = sep + 3; var he = hs;
while he < s.len && s[he] != '/' && s[he] != '?' && s[he] != '#' { he++; } if he <= hs { return bad; } var ustart = hs; for k in hs..he { if s[k] == '@' { ustart = k + 1; } } var colon = -1;
for k in ustart..he { if s[k] == ':' { colon = k; break; } } let name_end = if colon >= 0 { colon } else { he }; var host: u8[>..] = []; for k in ustart..name_end { host.push(lower_b(s[k])); }
if host.len >= 4 && host[0] == 'w' && host[1] == 'w' && host[2] == 'w' && host[3] == '.' { var h2: u8[>..] = []; for k in 4..host.len { h2.push(host[k]); } host.clear(); for b in h2 { host.push(b); } }
if host.len == 0 || host.len > 200 || host[0] == '.' { return bad; } for b in host { if !host_char_ok(b) { return bad; } } var port: u8[>..] = [];
if colon >= 0 { for k in colon + 1..he { if !is_digit(s[k]) { return bad; } port.push(s[k]); } if port.len == 0 || port.len > 5 { return bad; } }
// path (without fragment)
var path: u8[>..] = []; var qstart = -1;
if he < s.len { if s[he] == '/' { var pe = he; while pe < s.len && s[pe] != '?' && s[pe] != '#' { path.push(s[pe]); pe++; } if pe < s.len && s[pe] == '?' { qstart = pe; } } else if s[he] == '?' { qstart = he; } }
if path.len == 0 { path.push('/'); } while path.len > 1 && path[path.len - 1] == '/' { path.pop(); }
if eq_lit(host, "github.com") { if bytes_ends_with(path, "/tree/master") { for k in 0..12 { path.pop(); } } else if bytes_ends_with(path, "/tree/main") { for k in 0..10 { path.pop(); } } }
// query, dropping tracking parameters and fragments
var q: u8[>..] = []; if qstart >= 0 { var qe = qstart + 1; while qe < s.len && s[qe] != '#' { qe++; } var segs = qstart + 1; var k = qstart + 1;
while k <= qe { if k == qe || s[k] == '&' { if k > segs { let seg = s[segs..k]; if !tracking_param(seg) { if q.len > 0 { q.push('&'); } for b in seg { q.push(b); } } } segs = k + 1; } k++; } } var hostport: u8[>..] = [];
for b in host { hostport.push(b); } if port.len > 0 && !((port.len == 2 && port[0] == '8' && port[1] == '0') || (port.len == 3 && port[0] == '4' && port[1] == '4' && port[2] == '3')) { hostport.push(':'); for b in port { hostport.push(b); }
} var display: u8[>..] = []; for b in scheme { display.push(b); } display.append("://"); for b in hostport { display.push(b); } for b in path { display.push(b); } if q.len > 0 { display.push('?'); for b in q { display.push(b); } }
var canon: u8[>..] = []; for b in hostport { canon.push(b); } for b in path { canon.push(b); } if q.len > 0 { canon.push('?'); for b in q { canon.push(b); } } let ho = blob_put(ctx, host); let co = blob_put(ctx, canon);
let uo = blob_put(ctx, display); return UrlParts { ok: true, url_o: uo, url_l: display.len as i32, canon_o: co, canon_l: canon.len as i32, host_o: ho, host_l: host.len as i32 }; }
fn normalize_domain(raw: const u8[:]) -> u8[>..] { var out: u8[>..] = []; var st = 0; var en = raw.len; while st < en && is_ws_byte(raw[st]) { st++; } while en > st && is_ws_byte(raw[en - 1]) { en--; } if en - st == 0 { return out; }
let sep = find_sub_b(raw[st..en], "://", 0); if sep >= 0 { st = st + sep + 3; } var i = st; while i < en && raw[i] != '/' && raw[i] != '?' && raw[i] != '#' { out.push(lower_b(raw[i])); i++; }
if out.len >= 4 && out[0] == 'w' && out[1] == 'w' && out[2] == 'w' && out[3] == '.' { var o2: u8[>..] = []; for k in 4..out.len { o2.push(out[k]); } out.clear(); for b in o2 { out.push(b); } }
while out.len > 0 && out[out.len - 1] == '.' { out.pop(); } for b in out { if !host_char_ok(b) { out.clear(); return out; } } return out; }
fn domain_matches(ctx: Work&, ho: i32, hl: i32) -> bool { if ctx.domain.len == 0 { return true; } let dl = ctx.domain.len; if hl == dl { for k in 0..dl { if ctx.blob[ho as i64 + k] != ctx.domain[k] { return false; } } return true; }
if hl > dl { let off = hl - dl; if ctx.blob[ho as i64 + off - 1] != '.' { return false; } for k in 0..dl { if ctx.blob[ho as i64 + off + k] != ctx.domain[k] { return false; } } return true; } return false; }
fn add_raw(ctx: Work&, backend: i32, rank: i32, title_raw: const u8[:], url_raw: const u8[:], snip_raw: const u8[:], engine_raw: const u8[:], pub_year: i32) -> bool { let up = canonicalize(ctx, url_raw); if !up.ok { return false; }
if !domain_matches(ctx, up.host_o, up.host_l) { return false; } let t = clean_text(title_raw); let sn = clean_text(snip_raw); var eng = clean_text(engine_raw); if eng.len == 0 { eng.append(backend_name(backend)); } var cy = pub_year;
if cy <= 0 { cy = year_from_text(t); } if cy <= 0 { cy = year_from_text(sn); } let to, tl = blob_put_cap(ctx, t, 240); let so, sl = blob_put_cap(ctx, sn, 420); let eo, el = blob_put_cap(ctx, eng, 80);
ctx.raw.push(Raw { backend: backend, rank: rank, pub_year: cy, title_o: to, title_l: tl, url_o: up.url_o, url_l: up.url_l, snip_o: so, snip_l: sl, canon_o: up.canon_o, canon_l: up.canon_l,
host_o: up.host_o, host_l: up.host_l, engine_o: eo, engine_l: el }); return true; }
fn add_evidence(ctx: Work&, ci: i32, backend: i32, rank: i32, engine_o: i32, engine_l: i32, engine: const u8[:], fam: i32) {
for ei in 0..ctx.ev.len { let e = ctx.ev[ei]; if e.cluster == ci && e.backend == backend && e.family == fam { if rank < e.rank { ctx.ev[ei].rank = rank; } return; } } let flab = family_label(fam, engine);
let fo, fl = blob_put_cap(ctx, flab, 32); ctx.ev.push(Ev { cluster: ci, backend: backend, rank: rank, family: fam, engine_o: engine_o, engine_l: engine_l, fam_o: fo, fam_l: fl }); }
// triangulated scoring, confidence and diversity-aware selection
fn build_clusters(ctx: Work&) { ctx.clusters.clear(); ctx.ev.clear(); for ri in 0..ctx.raw.len { let r = ctx.raw[ri]; var ci: i32 = -1;
for k in 0..ctx.clusters.len { if blob_eq(ctx, ctx.clusters[k].canon_o, ctx.clusters[k].canon_l, r.canon_o, r.canon_l) { ci = k as i32; break; } } if ci < 0 { ci = ctx.clusters.len as i32;
ctx.clusters.push(Cl { canon_o: r.canon_o, canon_l: r.canon_l, url_o: r.url_o, url_l: r.url_l, title_o: r.title_o, title_l: r.title_l, snip_o: r.snip_o, snip_l: r.snip_l, host_o: r.host_o, host_l: r.host_l,
pub_year: r.pub_year, n_fam: 0, n_back: 0, n_ev: 0, best_rank: 1000000, coverage: 0.0, title_coverage: 0.0, grounding: 0.0, rank_sig: 0.0, corr: 0.0, fresh: 0.0, sprior: 0.0, score: 0.0, confidence: 0.0, conf_raw: 0.0, n_eng: 0,
label: 0, matched_mask: 0, anchor_missing: false, fresh_known: false }); } else { if r.snip_l > ctx.clusters[ci as i64].snip_l { ctx.clusters[ci as i64].snip_o = r.snip_o; ctx.clusters[ci as i64].snip_l = r.snip_l; }
if r.title_l > ctx.clusters[ci as i64].title_l { ctx.clusters[ci as i64].title_o = r.title_o; ctx.clusters[ci as i64].title_l = r.title_l; }
if ctx.clusters[ci as i64].pub_year == 0 && r.pub_year > 0 { ctx.clusters[ci as i64].pub_year = r.pub_year; } } var eng: u8[>..] = []; for k in 0..r.engine_l { eng.push(ctx.blob[r.engine_o as i64 + k]); } let fam = family_of(eng);
add_evidence(ctx, ci, r.backend, r.rank, r.engine_o, r.engine_l, eng, fam); } }
fn term_in_field(ctx: Work&, fo: i32, fl: i32, to: i32, tl: i32) -> bool { if tl <= 0 { return true; } var i = 0; while i < fl { let b = ctx.blob[fo as i64 + i]; if !is_word(b) { i++; continue; } let ws = i;
while i < fl && is_word(ctx.blob[fo as i64 + i]) { i++; } let wl = i - ws;
if wl == tl { var ok = true; var k = 0; while k < tl { if lower_b(ctx.blob[fo as i64 + ws + k]) != ctx.qbuf[to as i64 + k] { ok = false; break; } k++; } if ok { return true; } } } return false; }
fn blob_ends_lit(ctx: Work&, off: i32, len: i32, lit: const u8[:]) -> bool { if len < lit.len { return false; } let base = (off + len - lit.len) as i64; for k in 0..lit.len { if ctx.blob[base + k] != lit[k] { return false; } } return true; }
fn blob_starts_lit(ctx: Work&, off: i32, len: i32, lit: const u8[:]) -> bool { if len < lit.len { return false; } for k in 0..lit.len { if ctx.blob[off as i64 + k] != lit[k] { return false; } } return true; }
fn source_prior_blob(ctx: Work&, ho: i32, hl: i32) -> f64 { if eq_lit(ctx.blob[ho..ho + hl], "wikipedia.org") || blob_ends_lit(ctx, ho, hl, ".wikipedia.org") ||
eq_lit(ctx.blob[ho..ho + hl], "wikidata.org") || blob_ends_lit(ctx, ho, hl, ".wikidata.org") { return 1.0; } if blob_ends_lit(ctx, ho, hl, ".gov") || blob_ends_lit(ctx, ho, hl, ".edu") ||
eq_lit(ctx.blob[ho..ho + hl], "gov") || eq_lit(ctx.blob[ho..ho + hl], "edu") { return 0.9; } if eq_lit(ctx.blob[ho..ho + hl], "github.com") || blob_ends_lit(ctx, ho, hl, ".github.io") ||
eq_lit(ctx.blob[ho..ho + hl], "stackoverflow.com") || eq_lit(ctx.blob[ho..ho + hl], "docs.python.org") || eq_lit(ctx.blob[ho..ho + hl], "developer.mozilla.org") || eq_lit(ctx.blob[ho..ho + hl], "rust-lang.org") ||
blob_starts_lit(ctx, ho, hl, "docs.") || blob_starts_lit(ctx, ho, hl, "developer.") { return 0.8; } return 0.55; }
fn calib_x(i: i64) -> f64 { if i == 0 { return 0.0; } if i == 1 { return 0.3959; } if i == 2 { return 0.5468; } if i == 3 { return 0.5542; } if i == 4 { return 0.7468; } if i == 5 { return 0.7486; } if i == 6 { return 0.75; } if i == 7 { return 0.7557; } return 1.0; }
fn calib_y(i: i64) -> f64 { if i == 0 { return 0.1463; } if i == 1 { return 0.1463; } if i == 2 { return 0.1569; } if i == 3 { return 0.2251; } if i == 4 { return 0.2251; } if i == 5 { return 0.5758; } if i == 6 { return 0.5758; } if i == 7 { return 0.754; } return 0.754; }
fn calibrate_conf(raw: f64) -> f64 { let r = clamp(raw, 0.0, 1.0); var i: i64 = 0; while i < 7 && r > calib_x(i + 1) { i++; } let x0 = calib_x(i); let x1 = calib_x(i + 1); let y0 = calib_y(i); let y1 = calib_y(i + 1);
if x1 <= x0 { return y0; } let t = clamp((r - x0) / (x1 - x0), 0.0, 1.0); return clamp(y0 + (y1 - y0) * t, 0.0, 1.0); }
fn score_clusters(ctx: Work&) { let cur_year = current_year(); let fw = if ctx.mode == 2 { 0.14 } else if ctx.mode == 1 { 0.02 } else { 0.04 }; let pw = if ctx.mode == 1 { 0.10 } else if ctx.mode == 2 { 0.02 } else { 0.04 };
for ci in 0..ctx.clusters.len { let ho = ctx.clusters[ci].host_o; let hl = ctx.clusters[ci].host_l; let to = ctx.clusters[ci].title_o; let tl = ctx.clusters[ci].title_l; let so = ctx.clusters[ci].snip_o; let sl = ctx.clusters[ci].snip_l;
var n_fam: i32 = 0; var n_back: i32 = 0; var n_ev: i32 = 0; var best: i32 = 1000000; var rrf: f64 = 0.0; for ei in 0..ctx.ev.len { if ctx.ev[ei].cluster != (ci as i32) { continue; } n_ev++; let fam = ctx.ev[ei].family;
let back = ctx.ev[ei].backend; var seen_f = false; for ej in 0..ei { if ctx.ev[ej].cluster == (ci as i32) && ctx.ev[ej].family == fam { seen_f = true; break; } } if !seen_f { var minrank = ctx.ev[ei].rank; var ek = ei + 1;
while ek < ctx.ev.len { if ctx.ev[ek].cluster == (ci as i32) && ctx.ev[ek].family == fam && ctx.ev[ek].rank < minrank { minrank = ctx.ev[ek].rank; } ek++; } n_fam++; rrf += 1.0 / (60.0 + (minrank as f64));
if minrank < best { best = minrank; } } var seen_b = false; for ej in 0..ei { if ctx.ev[ej].cluster == (ci as i32) && ctx.ev[ej].backend == back { seen_b = true; break; } } if !seen_b { n_back++; } } if best == 1000000 { best = 1; }
let rank_sig = clamp(rrf * 61.0, 0.0, 1.0); let corr = if n_fam <= 1 { 0.0 } else { clamp(1.0 - 1.0 / (2.0 * ((n_fam - 1) as f64)), 0.0, 1.0) }; var wsum: f64 = 0.0; var gotten: f64 = 0.0; var tgotten: f64 = 0.0; var mask: u64 = 0;
var anchor_missing = false; for ti in 0..ctx.terms.len { let t = ctx.terms[ti]; let ft = term_in_field(ctx, to, tl, t.off, t.len); let fs = term_in_field(ctx, so, sl, t.off, t.len); let w = t.weight; wsum += w;
if ft { gotten += w; tgotten += w; } else if fs { gotten += w * 0.85; } if ft || fs { mask |= (1 as u64) << (ti as u64); } else if t.anchor { anchor_missing = true; } } let coverage = if wsum > 0.0 { gotten / wsum } else { 1.0 };
let tcoverage = if wsum > 0.0 { tgotten / wsum } else { 1.0 }; let grounding = if wsum > 0.0 { 0.65 * coverage + 0.35 * tcoverage } else { 1.0 }; let year = ctx.clusters[ci].pub_year; var fresh: f64 = 0.45; var known = false;
if year > 0 { known = true; let age = cur_year - year; if age <= 1 { fresh = 1.0; } else if age <= 3 { fresh = 0.8; } else if age <= 5 { fresh = 0.6; } else if age <= 10 { fresh = 0.4; } else { fresh = 0.25; } }
let sprior = source_prior_blob(ctx, ho, hl); var score = 0.48 * rank_sig + 0.30 * grounding + 0.14 * corr + fw * fresh + pw * sprior; if anchor_missing { score -= 0.08; } score = clamp(score, 0.0, 1.0);
let anchor_factor = if anchor_missing { 0.25 } else { 1.0 }; let conf_raw = clamp(0.40 * grounding + 0.25 * corr + 0.20 * rank_sig + 0.15 * anchor_factor, 0.0, 1.0); var conf = calibrate_conf(conf_raw);
let label: i32 = if conf >= 0.75 { 2 } else if conf >= 0.5 { 1 } else { 0 }; ctx.clusters[ci].n_fam = n_fam; ctx.clusters[ci].n_back = n_back; ctx.clusters[ci].n_ev = n_ev; ctx.clusters[ci].best_rank = best;
ctx.clusters[ci].coverage = coverage; ctx.clusters[ci].title_coverage = tcoverage; ctx.clusters[ci].grounding = grounding; ctx.clusters[ci].rank_sig = rank_sig; ctx.clusters[ci].corr = corr; ctx.clusters[ci].fresh = fresh;
ctx.clusters[ci].sprior = sprior; ctx.clusters[ci].score = score; ctx.clusters[ci].confidence = conf; ctx.clusters[ci].conf_raw = conf_raw; ctx.clusters[ci].label = label; ctx.clusters[ci].matched_mask = mask; ctx.clusters[ci].anchor_missing = anchor_missing;
ctx.clusters[ci].fresh_known = known; } }
fn host_selected_count(ctx: Work&, host_o: i32, host_l: i32) -> i64 { var hc: i64 = 0; for si in 0..ctx.selected.len { let k = ctx.selected[si] as i64; if blob_eq(ctx, ctx.clusters[k].host_o, ctx.clusters[k].host_l, host_o, host_l) { hc++; } } return hc; }
// transport wrapper, hop ledger and error mapping
fn single_site_mode(ctx: Work&) -> bool { if ctx.domain.len > 0 { return true; } return ctx.backends.len == 1 && ctx.backends[0] == 4; }
fn select_results(ctx: Work&) { ctx.selected.clear(); let pressure = !single_site_mode(ctx); var used: bool[>..] = []; for i in 0..ctx.clusters.len { used.push(false); } while ctx.selected.len < ctx.top { var best_i: i64 = -1; var best_score: f64 = -1.0;
var best_rank: i32 = 1000000; for ci in 0..ctx.clusters.len { if used[ci] { continue; } if pressure { let hc = host_selected_count(ctx, ctx.clusters[ci].host_o, ctx.clusters[ci].host_l); if hc >= 2 { continue; } } let sc = ctx.clusters[ci].score;
let br = ctx.clusters[ci].best_rank; if sc > best_score || (sc == best_score && br < best_rank) { best_i = ci; best_score = sc; best_rank = br; } } if best_i < 0 { break; } used[best_i] = true; ctx.selected.push(best_i as i32); }
var skipped: i64 = 0; if pressure { for ci in 0..ctx.clusters.len { if used[ci] { continue; } if host_selected_count(ctx, ctx.clusters[ci].host_o, ctx.clusters[ci].host_l) >= 2 { skipped++; } } } ctx.diversity_skipped = skipped; }
let E_OK: i32 = 0;
let E_TIMEOUT: i32 = 1;
let E_RATE: i32 = 2;
let E_BLOCKED: i32 = 3;
let E_CAPTCHA: i32 = 4;
let E_NO_RESULTS: i32 = 5;
let E_UNAVAILABLE: i32 = 6;
let S_VQD: i32 = 0;
let S_FETCH: i32 = 1;
let S_HTML: i32 = 2;
let S_LITE: i32 = 3;
let S_JSON: i32 = 4;
let S_CACHE: i32 = 5;
let S_YOUTUBE: i32 = 7;
let S_WARMUP: i32 = 8;
let S_MWMBL: i32 = 9;
let S_WIKIPEDIA: i32 = 10;
let S_HEALTH: i32 = 11;
let S_CAPTCHA: i32 = 12;
fn err_name(e: i32) -> const u8[:] { if e == E_TIMEOUT { return "TIMEOUT"; } if e == E_RATE { return "RATE_LIMITED"; } if e == E_BLOCKED { return "BLOCKED"; } if e == E_CAPTCHA { return "CAPTCHA"; }
if e == E_NO_RESULTS { return "NO_RESULTS"; } if e == E_UNAVAILABLE { return "BACKEND_UNAVAILABLE"; } return "OK"; }
fn outcome_name(o: i32) -> const u8[:] { if o == 0 { return "ok"; } if o == 2 { return "skipped"; } if o == 3 { return "empty"; } return "error"; }
fn remaining_ms(ctx: Work&) -> i64 { let d = ctx.deadline - clock_ns(); if d <= 0 { return 0; } return d / 1000000; }
fn http_call(ctx: Work&, method: const u8[:], url: const u8[:], headers: const u8[:], body: const u8[:], tls: const u8[:], follow: i32, max_bytes: i64, per_timeout: i64, resp: u8[>..]&, rh: u8[>..]&, status_out: i32&, transport_out: i32&,
err_out: u8[>..]&, elapsed_out: f64&) -> i32 { resp.clear(); rh.clear(); err_out.clear(); status_out = 0; transport_out = 0; elapsed_out = 0.0; let rem = remaining_ms(ctx);
if rem <= 25 { err_out.append("wall-clock budget exhausted before request"); transport_out = 1; return E_TIMEOUT; } var to = per_timeout; if to > rem { to = rem; } if to < 1 { to = 1; } let t = clock_ns();
let rc = triweb_net_http(method, url, headers, body, tls, to, max_bytes, follow, resp, rh, status_out, transport_out, err_out); elapsed_out = ((clock_ns() - t) as f64) / 1000000.0;
if rc != 0 { if transport_out == 1 { return E_TIMEOUT; } return E_UNAVAILABLE; } return 0; }
fn status_error(status: i32) -> i32 { if status == 200 { return 0; } if status == 202 { return E_CAPTCHA; } if status == 403 { return E_BLOCKED; } if status == 429 { return E_RATE; } if status == 408 { return E_TIMEOUT; }
if status >= 500 { return E_UNAVAILABLE; } return E_UNAVAILABLE; }
fn log_hop(ctx: Work&, backend: i32, attempt: i32, stage: i32, url: const u8[:], status: i32, transport: i32, code: i32, results: i32, msg: const u8[:], elapsed: f64, outcome: i32) { let uo, ul = blob_put_cap(ctx, url, 420);
let mo, ml = blob_put_cap(ctx, msg, 240); ctx.hops.push(Hop { backend: backend, attempt: attempt, stage: stage, status: status, transport: transport, err: code, results: results, outcome: outcome,
url_o: uo, url_l: ul, msg_o: mo, msg_l: ml, elapsed_ms: elapsed }); }
fn shell_quote(out: u8[>..]&, s: const u8[:]) { out.push('\''); for b in s { if b == '\'' { out.append("'\\''"); } else { out.push(b); } } out.push('\''); }
fn captcha_helper_path(ctx: Work&) -> u8[>..] { var v: u8[>..] = []; if env("TRIWEB_CAPTCHA_HELPER", v) && v.len > 0 { if file_exists(v) { return v; } return []; }
var out: u8[>..] = []; var home: u8[>..] = []; if env("HOME", home) && home.len > 0 { for b in home { out.push(b); } out.append("/.local/share/triweb/triweb_captcha.py"); if file_exists(out) { return out; } out.clear(); }
out.append("/usr/local/share/triweb/triweb_captcha.py"); if file_exists(out) { return out; } out.clear(); out.append("/usr/share/triweb/triweb_captcha.py"); if file_exists(out) { return out; } out.clear(); return out; }
fn captcha_command(helper: const u8[:]) -> u8[>..] { var py: u8[>..] = []; if !(env("TRIWEB_PYTHON", py) && py.len > 0) { py.append("python3"); } var cmd: u8[>..] = []; shell_quote(cmd, py); cmd.push(' '); shell_quote(cmd, helper); return cmd; }
fn captcha_mode_name(m: i32) -> const u8[:] { if m == 0 { return "off"; } if m == 2 { return "http"; } return "auto"; }
fn build_captcha_input(ctx: Work&) -> u8[>..] { var out: u8[>..] = []; out.append("{\"url\":"); json_str(out, ctx.chal_url); out.append(",\"status\":"); format_int(out, ctx.chal_status as i64);
out.append(",\"headers\":"); json_str(out, ctx.chal_rh); out.append(",\"html\":"); json_str(out, ctx.chal_body); out.append(",\"user_agent\":"); json_str(out, ctx.chal_ua);
out.append(",\"cookie\":"); json_str(out, ctx.cookie); out.append(",\"timeout_ms\":"); format_int(out, ctx.captcha_timeout); out.append(",\"mode\":"); json_str(out, captcha_mode_name(ctx.captcha_mode));
var proxy: u8[>..] = []; if env("TRIWEB_PROXY", proxy) && proxy.len > 0 { out.append(",\"proxy\":"); json_str(out, proxy); } out.append("}\n"); return out; }
fn try_solve_captcha(ctx: Work&, backend: i32) -> bool {
if ctx.captcha_mode == 0 || ctx.captcha_solved >= 2 { return false; }
let rem = remaining_ms(ctx); if rem < 400 { return false; }
let helper = captcha_helper_path(ctx); if helper.len == 0 { return false; }
var budget = ctx.captcha_timeout; if budget > rem - 100 { budget = rem - 100; } if budget < 250 { return false; }
let cmd = captcha_command(helper); let input = build_captcha_input(ctx); let t = clock_ns();
var out: u8[>..] = []; var err: u8[>..] = []; var ex: i32 = -1; var timed: i32 = 0;
let rc = triweb_proc_run(cmd, input, budget, out, err, ex, timed); let elapsed = ((clock_ns() - t) as f64) / 1000000.0;
if rc != 0 || timed != 0 || (ex != 0 && out.len == 0) { var msg: u8[>..] = []; if timed != 0 { msg.append("captcha helper timed out"); } else { msg.append("captcha helper failed"); }
if ex > 0 { msg.append(" (exit "); format_int(msg, ex as i64); msg.push(')'); } if err.len > 0 { msg.append(": "); let n = min(err.len, 240); for k in 0..n { msg.push(err[k]); } } log_hop(ctx, backend, 1, S_CAPTCHA, ctx.chal_url, ctx.chal_status, 0, E_CAPTCHA, 0, msg, elapsed, 1); return false; }
var doc: json::Node[>..] = []; var decoded: u8[>..] = []; let root, perr = json::parse(out, doc, decoded);
if !root { var msg: u8[>..] = []; msg.append("invalid captcha helper JSON: "); msg.append(perr); log_hop(ctx, backend, 1, S_CAPTCHA, ctx.chal_url, ctx.chal_status, 0, E_CAPTCHA, 0, msg, elapsed, 1); return false; }
let okn, okok = json::as_bool(json::member(root, "ok"));
if !okok || !okn { let emsg, eok = json::as_string(json::member(root, "error")); var msg: u8[>..] = []; msg.append("captcha solver failed"); if eok && emsg.len > 0 { msg.append(": "); msg.append(emsg); }
log_hop(ctx, backend, 1, S_CAPTCHA, ctx.chal_url, ctx.chal_status, 0, E_CAPTCHA, 0, msg, elapsed, 1); return false; }
let solver, sok = json::as_string(json::member(root, "solver")); let cookie, cok = json::as_string(json::member(root, "cookie")); let ua, uok = json::as_string(json::member(root, "user_agent")); let tok, tokok = json::as_string(json::member(root, "token"));
let got_cookie = cok && cookie.len > 0; let got_token = tokok && tok.len > 0;
if !got_cookie && !got_token { log_hop(ctx, backend, 1, S_CAPTCHA, ctx.chal_url, ctx.chal_status, 0, E_CAPTCHA, 0, "captcha solver returned no cookies or token", elapsed, 1); return false; }
var uabuf: u8[>..] = []; var cookiebuf: u8[>..] = []; var solverbuf: u8[>..] = []; var tokbuf: u8[>..] = [];
if uok { for b in ua { if uabuf.len < 512 { uabuf.push(b); } } }
if cok { for b in cookie { if cookiebuf.len < 4096 { cookiebuf.push(b); } } }
if sok { for b in solver { if solverbuf.len < 120 { solverbuf.push(b); } } }
if tokok { for b in tok { if tokbuf.len < 8192 { tokbuf.push(b); } } }
var msg: u8[>..] = []; msg.append("solved via "); if solverbuf.len > 0 { msg.append(solverbuf); } else { msg.append("helper"); }
if uabuf.len > 0 { set_bytes_cap(ctx.captcha_ua, uabuf, 512); } if cookiebuf.len > 0 { merge_cookie_string(ctx, cookiebuf); } if tokbuf.len > 0 { set_bytes_cap(ctx.captcha_token, tokbuf, 8192); } if got_cookie { msg.append("; cookies queued for replay"); } if got_token { msg.append("; token queued for form replay"); }
log_hop(ctx, backend, 1, S_CAPTCHA, ctx.chal_url, ctx.chal_status, 0, E_OK, 0, msg, elapsed, 0); ctx.captcha_solved++;
return true; }
fn remember_and_solve(ctx: Work&, backend: i32, url: const u8[:], body: const u8[:], rh: const u8[:], status: i32, ua: const u8[:]) {
remember_challenge(ctx, url, body, rh, status, ua); try_solve_captcha(ctx, backend); }
fn headers_are_challenge(rh: const u8[:]) -> bool { if find_ci(rh, "cf-mitigated: challenge", 0) >= 0 { return true; } if find_ci(rh, "cf-mitigated: managed_challenge", 0) >= 0 { return true; }
if find_ci(rh, "x-ddg-captcha:", 0) >= 0 { return true; } if find_ci(rh, "x-captcha:", 0) >= 0 { return true; } return false; }
fn body_has_challenge_interstitial(body: const u8[:]) -> bool { let n = min(body.len, 32768); let s = body[..n]; let ts = find_ci(s, "<title", 0);
if ts >= 0 { let te = find_ci(s, "</title>", ts); if te > ts { let title = s[ts..te]; if find_ci(title, "just a moment", 0) >= 0 { return true; }
if find_ci(title, "checking your browser", 0) >= 0 { return true; } if find_ci(title, "verifying you are human", 0) >= 0 { return true; } } } if find_ci(s, "cf-browser-verification", 0) >= 0 { return true; }
if find_ci(s, "_cfchlopt", 0) >= 0 { return true; } if find_ci(s, "id=\"cmsg\"", 0) >= 0 { return true; } if find_ci(s, "id=\"px-captcha\"", 0) >= 0 { return true; }
if find_ci(s, "px-captcha-error", 0) >= 0 { return true; } if find_ci(s, "robot or human?", 0) >= 0 { return true; } return false; }
fn body_has_blocked_interstitial(body: const u8[:]) -> bool { let n = min(body.len, 32768); let s = body[..n]; let ts = find_ci(s, "<title", 0);
if ts >= 0 { let te = find_ci(s, "</title>", ts); if te > ts { let title = s[ts..te]; if find_ci(title, "attention required", 0) >= 0 { return true; }
if find_ci(title, "access to this page has been denied", 0) >= 0 { return true; } if find_ci(title, "access denied", 0) >= 0 { return true; } } } return false; }
fn body_is_captcha(body: const u8[:]) -> bool { let n = min(body.len, 32768); let s = body[..n]; if body_has_challenge_interstitial(body) { return true; }
if find_ci(s, "anomaly-modal", 0) >= 0 { return true; } if find_ci(s, "challenge-form", 0) >= 0 { return true; } if find_ci(s, "bots use duckduckgo", 0) >= 0 { return true; }
if find_ci(s, "verify you are human", 0) >= 0 { return true; } if find_ci(s, "human verification", 0) >= 0 { return true; } if find_ci(s, "not a robot", 0) >= 0 { return true; }
if find_ci(s, "checking your browser", 0) >= 0 { return true; } if find_ci(s, "enable javascript and cookies to continue", 0) >= 0 { return true; }
if find_ci(s, "cf-chl", 0) >= 0 { return true; } if find_ci(s, "challenge-platform", 0) >= 0 { return true; } if find_ci(s, "cf-turnstile", 0) >= 0 { return true; }
if body.len < 8000 && find_ci(body, "captcha", 0) >= 0 { return true; } return false; }
fn body_is_blocked(body: const u8[:]) -> bool { let n = min(body.len, 32768); let s = body[..n]; if body_has_blocked_interstitial(body) { return true; }
if find_ci(s, "attention required", 0) >= 0 { return true; } if find_ci(s, "you have been blocked", 0) >= 0 { return true; } if find_ci(s, "request blocked", 0) >= 0 { return true; }
if find_ci(s, "cf-error-details", 0) >= 0 { return true; } if find_ci(s, "error 1020", 0) >= 0 { return true; } if find_ci(s, "access to this page has been denied", 0) >= 0 { return true; }
if find_ci(s, "access denied", 0) >= 0 && body.len < 8000 { return true; } if find_ci(s, "request unsuccessful", 0) >= 0 && body.len < 8000 { return true; } return false; }
fn html_valid(body: const u8[:]) -> bool { if find_ci(body, "<html", 0) >= 0 { return true; } if find_ci(body, "<!doctype", 0) >= 0 { return true; } if find_ci(body, "<table", 0) >= 0 { return true; }
if find_ci(body, "<div", 0) >= 0 { return true; } return false; }
fn tls_kind(profile: i32) -> const u8[:] { if profile % 3 == 1 { return "safari"; } if profile % 3 == 2 { return "firefox"; } return "chrome"; }
fn tls_arg_for_profile(ctx: Work&, profile: i32) -> const u8[:] { if ctx.tls_profile.len > 0 && !eq_lit(ctx.tls_profile, "auto") { return ctx.tls_profile; } return tls_kind(profile); }
fn profile_for_attempt(ctx: Work&, attempt: i32) -> i32 { if ctx.tls_profile.len > 0 && !eq_lit(ctx.tls_profile, "off") && !eq_lit(ctx.tls_profile, "auto") && !eq_lit(ctx.tls_profile, "none") && !eq_lit(ctx.tls_profile, "system") {
if bytes_starts_with(ctx.tls_profile, "safari") { return 1; } if bytes_starts_with(ctx.tls_profile, "ff") || bytes_starts_with(ctx.tls_profile, "firefox") { return 2; }
if bytes_starts_with(ctx.tls_profile, "chrome") || bytes_starts_with(ctx.tls_profile, "edge") { return 0; } } return (attempt - 1 + ((ctx.qhash % 3) as i32)) % 3; }
// Browser header profiles aligned with libcurl-impersonate's chrome116, safari15_5 and ff117 targets.
fn browser_user_agent(profile: i32) -> const u8[:] {
if profile % 3 == 1 { return "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/15.5 Safari/605.1.15"; }
if profile % 3 == 2 { return "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0) Gecko/20100101 Firefox/117.0"; }
return "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/116.0.0.0 Safari/537.36"; }
fn build_browser_headers(out: u8[>..]&, profile: i32, mode: i32) { out.clear(); out.append("User-Agent: "); out.append(browser_user_agent(profile)); out.push('\n'); if profile % 3 == 1 {
if mode == 3 { out.append("Accept: application/json\n"); } else {
out.append("Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8\n"); } out.append("Accept-Language: en-GB,en-US;q=0.9,en;q=0.8\n"); } else if profile % 3 == 2 {
if mode == 3 { out.append("Accept: application/json\n"); } else {
out.append("Accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8\n"); } out.append("Accept-Language: en-US,en;q=0.5\n"); } else {
out.append("Sec-CH-UA: \"Chromium\";v=\"116\", \"Not)A;Brand\";v=\"24\", \"Google Chrome\";v=\"116\"\n"); out.append("Sec-CH-UA-Mobile: ?0\n"); out.append("Sec-CH-UA-Platform: \"Windows\"\n");
if mode == 3 { out.append("Accept: application/json\n"); } else { out.append("Accept: text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7\n"); }
out.append("Accept-Language: en-US,en;q=0.9\n"); } if mode == 3 { out.append("Sec-Fetch-Dest: empty\nSec-Fetch-Mode: cors\nSec-Fetch-Site: same-origin\n"); } else {
out.append("Upgrade-Insecure-Requests: 1\n"); if mode == 1 { out.append("Content-Type: application/x-www-form-urlencoded\n"); out.append("Origin: https://html.duckduckgo.com\n"); out.append("Referer: https://html.duckduckgo.com/\n");
out.append("Sec-Fetch-Dest: document\nSec-Fetch-Mode: navigate\nSec-Fetch-Site: same-origin\nSec-Fetch-User: ?1\n"); } else if mode == 2 { out.append("Content-Type: application/x-www-form-urlencoded\n"); out.append("Origin: https://lite.duckduckgo.com\n");
out.append("Referer: https://lite.duckduckgo.com/lite/\n"); out.append("Sec-Fetch-Dest: document\nSec-Fetch-Mode: navigate\nSec-Fetch-Site: same-origin\nSec-Fetch-User: ?1\n"); } else {
out.append("Sec-Fetch-Dest: document\nSec-Fetch-Mode: navigate\nSec-Fetch-Site: none\nSec-Fetch-User: ?1\n"); } if profile % 3 == 2 { out.append("TE: Trailers\n"); } } out.append("Cache-Control: no-cache\nPragma: no-cache\n"); }
fn apply_captcha_ua(out: u8[>..]&, ctx: Work&) { if ctx.captcha_ua.len == 0 { return; } var rebuilt: u8[>..] = []; var replaced = false; var i = 0;
while i <= out.len { var e = i; while e < out.len && out[e] != '\n' { e++; } if find_ci(out[i..e], "user-agent:", 0) == 0 { rebuilt.append("User-Agent: "); for b in ctx.captcha_ua { rebuilt.push(b); } rebuilt.push('\n'); replaced = true; }
else { for k in i..e { rebuilt.push(out[k]); } if e < out.len { rebuilt.push('\n'); } } if e >= out.len { break; } i = e + 1; }
if !replaced { rebuilt.append("User-Agent: "); for b in ctx.captcha_ua { rebuilt.push(b); } rebuilt.push('\n'); } out.clear(); for b in rebuilt { out.push(b); } }
fn set_bytes_cap(dst: u8[>..]&, src: const u8[:], cap: i64) { dst.clear(); let n = min(src.len, cap); for k in 0..n { dst.push(src[k]); } }
fn remember_challenge(ctx: Work&, url: const u8[:], body: const u8[:], rh: const u8[:], status: i32, ua: const u8[:]) {
set_bytes_cap(ctx.chal_url, url, 2048); set_bytes_cap(ctx.chal_body, body, 262144); set_bytes_cap(ctx.chal_rh, rh, 16384); set_bytes_cap(ctx.chal_ua, ua, 512); ctx.chal_status = status; }
fn cookie_file_path(ctx: Work&, kind: i32, profile: i32) -> u8[>..] { var dir = cache_dir_path(ctx); var out: u8[>..] = []; if dir.len == 0 { return out; } for b in dir { out.push(b); } out.append("/"); if kind == 0 { out.append("ddg_html_cookie_"); } else { out.append("ddg_lite_cookie_"); } out.push((48 + (profile % 3)) as u8); out.append(".txt"); return out; }
fn load_profile_cookies(ctx: Work&, kind: i32, profile: i32) { ctx.cookie.clear(); let path = cookie_file_path(ctx, kind, profile); if path.len == 0 || !file_exists(path) { return; } var data: u8[>..] = []; if !read_file(path, data) { return; } for b in data { if b >= 0x20 && b < 0x7f && ctx.cookie.len < 4096 { ctx.cookie.push(b); } } }
fn save_profile_cookies(ctx: Work&, kind: i32, profile: i32) { if ctx.cookie.len == 0 { return; } var dir = cache_dir_path(ctx); if dir.len == 0 { return; } if !is_dir(dir) { make_dir(dir); } if !is_dir(dir) { return; } let path = cookie_file_path(ctx, kind, profile); if path.len == 0 { return; } write_file_atomic(path, ctx.cookie); }
fn clear_profile_cookies(ctx: Work&, kind: i32, profile: i32) { let path = cookie_file_path(ctx, kind, profile); if path.len > 0 && file_exists(path) { delete_file(path); } ctx.cookie.clear(); }
// persistent per-backend health/cooldown state (cascade auto only; disabled with TRIWEB_HEALTH=0)
fn health_enabled() -> bool { var v: u8[>..] = []; if env("TRIWEB_HEALTH", v) && v.len == 1 && v[0] == '0' { return false; } return true; }
fn health_file_path(ctx: Work&, b: i32) -> u8[>..] { var out: u8[>..] = []; let dir = cache_dir_path(ctx); if dir.len == 0 { return out; } for x in dir { out.push(x); } out.append("/health_"); let name = backend_name(b);
for x in name { out.push(x); } out.append(".txt"); return out; }
fn health_clear(ctx: Work&, b: i32) { if !health_enabled() { return; } let p = health_file_path(ctx, b); if p.len > 0 && file_exists(p) { delete_file(p); } }
fn health_active_secs(ctx: Work&, b: i32) -> i64 { if !health_enabled() { return 0; } let p = health_file_path(ctx, b); if p.len == 0 || !file_exists(p) { return 0; } var data: u8[>..] = [];
if !read_file(p, data) { return 0; } let exp, ok = parse_int(data); if !ok { return 0; } let left = exp - (time() as i64); if left > 0 { return left; } return 0; }
fn health_record_failure(ctx: Work&, b: i32, code: i32) { if !health_enabled() || !ctx.cascade || code == E_NO_RESULTS { return; } var dur: i64 = 8; if code == E_CAPTCHA { dur = 45; } else if code == E_BLOCKED { dur = 90; }
else if code == E_RATE { dur = 25; } else if code == E_TIMEOUT { dur = 15; } var dir = cache_dir_path(ctx); if dir.len == 0 { return; } if !is_dir(dir) { make_dir(dir); } if !is_dir(dir) { return; }
let p = health_file_path(ctx, b); if p.len == 0 { return; } var out: u8[>..] = []; format_int(out, (time() as i64) + dur); write_file_atomic(p, out); }
fn cookie_set_into(jar: u8[>..]&, pair: const u8[:]) { if pair.len < 2 || pair.len > 1024 { return; } var name_end = 0; while name_end < pair.len && pair[name_end] != '=' { name_end++; } if name_end <= 0 || name_end >= pair.len { return; } var rebuilt: u8[>..] = []; var i = 0;
while i < jar.len { var e = i; while e < jar.len && jar[e] != ';' { e++; } var a = i; while a < e && is_ws_byte(jar[a]) { a++; } var b = e; while b > a && is_ws_byte(jar[b - 1]) { b--; }
var key_end = a; while key_end < b && jar[key_end] != '=' { key_end++; } var same = false; if key_end > a && key_end - a == name_end { same = true; var k = 0; while k < name_end { if jar[a + k] != pair[k] { same = false; break; } k++; } }
if !same && b > a { if rebuilt.len > 0 { rebuilt.push(';'); rebuilt.push(' '); } for k in a..b { rebuilt.push(jar[k]); } } i = e + 1; }
if rebuilt.len > 0 { rebuilt.push(';'); rebuilt.push(' '); } for b in pair { rebuilt.push(b); } jar.clear(); if rebuilt.len <= 4096 { for b in rebuilt { jar.push(b); } } else { for b in pair { if jar.len < 4096 { jar.push(b); } } } }
fn cookie_set(ctx: Work&, pair: const u8[:]) { cookie_set_into(ctx.cookie, pair); }
fn merge_cookie_string(ctx: Work&, s: const u8[:]) { var i = 0; while i <= s.len { var e = i; while e < s.len && s[e] != ';' { e++; } var a = i; while a < e && is_ws_byte(s[a]) { a++; }
var b = e; while b > a && is_ws_byte(s[b - 1]) { b--; } if b > a && b - a <= 1024 { cookie_set_into(ctx.captcha_cookie, s[a..b]); } if e >= s.len { break; } i = e + 1; } }
fn remember_cookies(ctx: Work&, rh: const u8[:]) { var i = 0; while i < rh.len { var e = i; while e < rh.len && rh[e] != '\n' { e++; } let line = rh[i..e]; let p0 = find_ci(line, "set-cookie:", 0); if p0 >= 0 {
var p = p0 + 11; while p < line.len && is_ws_byte(line[p]) { p++; } var end = p; while end < line.len && line[end] != ';' { end++; } while end > p && is_ws_byte(line[end - 1]) { end--; } var eq = p; var has_eq = false; while eq < end { if line[eq] == '=' { has_eq = true; break; } eq++; }
if has_eq && end > p && end - p < 1024 { var pair: u8[>..] = []; for k in p..end { pair.push(line[k]); } cookie_set(ctx, pair); } } i = e + 1; } }
fn append_cookie_header(out: u8[>..]&, ctx: Work&) { if ctx.cookie.len > 0 || ctx.captcha_cookie.len > 0 { out.append("Cookie: "); if ctx.cookie.len > 0 { for b in ctx.cookie { out.push(b); } }
if ctx.cookie.len > 0 && ctx.captcha_cookie.len > 0 { out.append("; "); } if ctx.captcha_cookie.len > 0 { for b in ctx.captcha_cookie { out.push(b); } } out.push('\n'); } }
fn finalize_headers(out: u8[>..]&, ctx: Work&) { apply_captcha_ua(out, ctx); append_cookie_header(out, ctx); }
fn join_query(base: const u8[:], suffix: const u8[:]) -> u8[>..] { var out: u8[>..] = []; var en = base.len; while en > 0 && is_ws_byte(base[en - 1]) { en--; } for k in 0..en { out.push(base[k]); }
if out.len > 0 && (out[out.len - 1] == '?' || out[out.len - 1] == '&') { } else if find_sub_b(base[..en], "?", 0) >= 0 { out.push('&'); } else { out.push('?'); } for b in suffix { out.push(b); } return out; }
fn env_or(name: const u8[:], fallback: const u8[:]) -> u8[>..] { var v: u8[>..] = []; if env(name, v) && v.len > 0 { return v; } var f: u8[>..] = []; for b in fallback { f.push(b); } return f; }
fn build_query_with_domain(ctx: Work&, out: u8[>..]&) { out.clear(); for b in ctx.qtext { out.push(b); } if ctx.domain.len > 0 { out.append(" site:"); for b in ctx.domain { out.push(b); } } }
fn freshness_ddg(f: i32) -> const u8[:] { if f == 1 { return "d"; } if f == 2 { return "w"; } if f == 3 { return "m"; } if f == 4 { return "y"; } return ""; }
// HTML extraction helpers and DDG parsers
fn freshness_searx(f: i32) -> const u8[:] { if f == 1 { return "day"; } if f == 2 { return "week"; } if f == 3 { return "month"; } if f == 4 { return "year"; } return ""; }
fn tag_start_before(body: const u8[:], pos: i64, lo: i64) -> i64 { var i = pos; while i >= lo { if body[i] == '<' { return i; } i--; } return -1; }
fn extract_attr(tag: const u8[:], name: const u8[:], out: u8[>..]&) -> bool { out.clear(); let p = find_ci(tag, name, 0); if p < 0 { return false; } var i = p + name.len; while i < tag.len && is_ws_byte(tag[i]) { i++; }
if i >= tag.len || tag[i] != '=' { return false; } i++; while i < tag.len && is_ws_byte(tag[i]) { i++; } if i >= tag.len { return false; } let q = tag[i];
if q == '"' || q == '\'' { i++; while i < tag.len && tag[i] != q { out.push(tag[i]); i++; } } else { while i < tag.len && !is_ws_byte(tag[i]) && tag[i] != '>' { out.push(tag[i]); i++; } } return out.len > 0; }
fn extract_vqd(body: const u8[:], out: u8[>..]&) -> bool { out.clear(); var pos = 0; while true { let p = find_sub_b(body, "vqd", pos); if p < 0 { return false; } var i = p + 3;
while i < body.len && (body[i] == ' ' || body[i] == '\t') { i++; } if i < body.len && body[i] == '=' { i++; while i < body.len && (body[i] == ' ' || body[i] == '\t' || body[i] == '"' || body[i] == '\'') { i++; } out.clear();
while i < body.len { let b = body[i]; if is_alpha(b) || is_digit(b) || b == '-' || b == '_' { out.push(b); i++; } else { break; } } if out.len >= 4 { return true; } } pos = p + 3; } return false; }
fn parse_ddg_html(ctx: Work&, body: const u8[:], rh: const u8[:], backend: i32) -> i32 { ctx.last_count = 0; var count: i32 = 0; var pos: i64 = 0; while pos < body.len {
let p = find_sub_b(body, "result__a", pos); if p < 0 { break; } let astart = tag_start_before(body, p, 0); var next_pos = p + 9; if astart >= 0 { var aend = find_sub_b(body, ">", astart); if aend < 0 { aend = -1; } if aend > 0 {
var href: u8[>..] = []; if extract_attr(body[astart..aend + 1], "href", href) && href.len > 0 { let aclose = find_sub_b(body, "</a>", aend + 1); if aclose > aend { let nextp = find_sub_b(body, "result__a", aclose + 4);
var bend = min(body.len, aclose + 12000); if nextp >= 0 && nextp < bend { bend = nextp; } var snip: u8[>..] = []; let sp = find_sub_b(body, "result__snippet", aclose + 4); if sp >= 0 && sp < bend {
let ts = tag_start_before(body, sp, aclose + 4); let te = find_sub_b(body, ">", sp); if ts >= 0 && te > 0 && te < bend { let c1 = find_sub_b(body, "</a>", te + 1); let c2 = find_sub_b(body, "</td>", te + 1); var ce = -1;
if c1 > te && c1 < bend { ce = c1; } if c2 > te && c2 < bend && (ce < 0 || c2 < ce) { ce = c2; } if ce > te { for k in te + 1..ce { snip.push(body[k]); } } } }
if add_raw(ctx, backend, count + 1, body[aend + 1..aclose], href, snip, "duckduckgo", 0) { count++; } if nextp >= 0 { next_pos = nextp; } else { pos = body.len; break; } pos = next_pos; continue; } } } } pos = next_pos; }
ctx.last_count = count; if count > 0 { return 0; } if headers_are_challenge(rh) || body_is_captcha(body) { return E_CAPTCHA; } if body_is_blocked(body) { return E_BLOCKED; } if html_valid(body) { return E_NO_RESULTS; } return E_UNAVAILABLE; }
// backend adapters
fn parse_ddg_lite(ctx: Work&, body: const u8[:], rh: const u8[:], backend: i32) -> i32 { ctx.last_count = 0; var count: i32 = 0; var pos: i64 = 0; while pos < body.len {
let p = find_sub_b(body, "result-link", pos); if p < 0 { break; } let astart = tag_start_before(body, p, 0); var next_pos = p + 11; if astart >= 0 { let aend = find_sub_b(body, ">", astart); if aend > 0 { var href: u8[>..] = [];
if extract_attr(body[astart..aend + 1], "href", href) && href.len > 0 { let aclose = find_sub_b(body, "</a>", aend + 1); if aclose > aend { let nextp = find_sub_b(body, "result-link", aclose + 4); var bend = min(body.len, aclose + 12000);
if nextp >= 0 && nextp < bend { bend = nextp; } var snip: u8[>..] = []; let sp = find_sub_b(body, "result-snippet", aclose + 4); if sp >= 0 && sp < bend { let ts = tag_start_before(body, sp, aclose + 4); let te = find_sub_b(body, ">", sp);
if ts >= 0 && te > 0 && te < bend { let ce = find_sub_b(body, "</td>", te + 1); if ce > te && ce < bend { for k in te + 1..ce { snip.push(body[k]); } } } }
if add_raw(ctx, backend, count + 1, body[aend + 1..aclose], href, snip, "duckduckgo", 0) { count++; } if nextp >= 0 { next_pos = nextp; } else { pos = body.len; break; } pos = next_pos; continue; } } } } pos = next_pos; }
ctx.last_count = count; if count > 0 { return 0; } if headers_are_challenge(rh) || body_is_captcha(body) { return E_CAPTCHA; } if body_is_blocked(body) { return E_BLOCKED; } if html_valid(body) { return E_NO_RESULTS; } return E_UNAVAILABLE; }
fn run_searxng(ctx: Work&, attempt: i32) -> i32 {
if ctx.searx_url.len == 0 { log_hop(ctx, 0, attempt, S_FETCH, "", 0, 0, E_UNAVAILABLE, 0, "SearXNG URL not configured (set SEARXNG_URL or run scripts/searxng.sh ensure)", 0.0, 2); return E_UNAVAILABLE; } var base: u8[>..] = [];
var blen = ctx.searx_url.len; while blen > 0 && is_ws_byte(ctx.searx_url[blen - 1]) { blen--; } for k in 0..blen { base.push(ctx.searx_url[k]); } while base.len > 0 && base[base.len - 1] == '/' { base.pop(); }
if bytes_ends_with(base, "/search") { base.push('?'); } else { base.append("/search?"); } var qq: u8[>..] = []; build_query_with_domain(ctx, qq); var qe: u8[>..] = []; url_encode(qe, qq, true);
base.append("q="); for b in qe { base.push(b); } base.append("&format=json&language=en&safesearch=0"); let fr = freshness_searx(ctx.freshness); if fr.len > 0 { base.append("&time_range="); for b in fr { base.push(b); } }
var headers: u8[>..] = []; headers.append("User-Agent: triweb/1.6 (Goose keyless triangulated search)\nAccept: application/json\n"); finalize_headers(headers, ctx); var resp: u8[>..] = []; var rh: u8[>..] = []; var errm: u8[>..] = []; var status: i32 = 0;
var transport: i32 = 0; var elapsed: f64 = 0.0; let hc = http_call(ctx, "GET", base, headers, "", tls_arg_for_profile(ctx, 0), 1, MAX_BODY, 3400, resp, rh, status, transport, errm, elapsed);
if hc != 0 { log_hop(ctx, 0, attempt, S_JSON, base, status, transport, hc, 0, errm, elapsed, 1); return hc; }
if headers_are_challenge(rh) || body_has_challenge_interstitial(resp) { log_hop(ctx, 0, attempt, S_JSON, base, status, 0, E_CAPTCHA, 0, "CAPTCHA / challenge marker from SearXNG", elapsed, 1); remember_and_solve(ctx, 0, base, resp, rh, status, "triweb/1.6 (Goose keyless triangulated search)"); return E_CAPTCHA; } let se = status_error(status);
if se != 0 { log_hop(ctx, 0, attempt, S_JSON, base, status, 0, se, 0, errm, elapsed, 1); if se == E_CAPTCHA || ((se == E_BLOCKED || se == E_RATE) && (headers_are_challenge(rh) || body_has_challenge_interstitial(resp))) { remember_and_solve(ctx, 0, base, resp, rh, status, "triweb/1.6 (Goose keyless triangulated search)"); } return se; } var doc: json::Node[>..] = []; var decoded: u8[>..] = []; let root, perr = json::parse(resp, doc, decoded);
if !root { log_hop(ctx, 0, attempt, S_JSON, base, status, 0, E_UNAVAILABLE, 0, perr, elapsed, 1); return E_UNAVAILABLE; } let arr = json::member(root, "results");
if !arr { log_hop(ctx, 0, attempt, S_JSON, base, status, 0, E_UNAVAILABLE, 0, "malformed SearXNG JSON: missing results array", elapsed, 1); return E_UNAVAILABLE; } let before = ctx.raw.len; var idx: i64 = 0; json::each(arr) { item => idx++;
if idx <= 80 { let url, uok = json::as_string(json::member(item, "url")); if uok && url.len > 0 { let title, _tok = json::as_string(json::member(item, "title")); let content, _cok = json::as_string(json::member(item, "content"));
let engine, _eok = json::as_string(json::member(item, "engine")); var py: i32 = 0; let pd, pdok = json::as_string(json::member(item, "publishedDate")); if pdok { py = year_from_text(pd); } var added_any = false;
let engines = json::member(item, "engines"); if engines { json::each(engines) { en => let es, eok2 = json::as_string(en); if eok2 && es.len > 0 { if add_raw(ctx, 0, idx as i32, title, url, content, es, py) { added_any = true; } } }; }
if !added_any && engine.len > 0 { if add_raw(ctx, 0, idx as i32, title, url, content, engine, py) { added_any = true; } } } } }; let added = (ctx.raw.len - before) as i32; ctx.last_count = added;
if added > 0 { log_hop(ctx, 0, attempt, S_JSON, base, status, 0, E_OK, added, "", elapsed, 0); return E_OK; } log_hop(ctx, 0, attempt, S_JSON, base, status, 0, E_NO_RESULTS, 0, "valid SearXNG JSON with no matching results", elapsed, 3);
return E_NO_RESULTS; }
fn run_ddg_html(ctx: Work&, attempt: i32) -> i32 { let profile = profile_for_attempt(ctx, attempt); load_profile_cookies(ctx, 0, profile); var qq: u8[>..] = []; build_query_with_domain(ctx, qq); var qe: u8[>..] = []; url_encode(qe, qq, true);
var vbase = env_or("TRIWEB_DDG_VQD_URL", "https://duckduckgo.com/"); var vsuffix: u8[>..] = []; vsuffix.append("q="); for b in qe { vsuffix.push(b); } vsuffix.append("&ia=web"); let vurl = join_query(vbase, vsuffix);
var headers: u8[>..] = []; build_browser_headers(headers, profile, 0); finalize_headers(headers, ctx); var resp: u8[>..] = []; var rh: u8[>..] = []; var errm: u8[>..] = []; var status: i32 = 0; var transport: i32 = 0; var elapsed: f64 = 0.0;
let hc = http_call(ctx, "GET", vurl, headers, "", tls_arg_for_profile(ctx, profile), 1, MAX_BODY, 2200, resp, rh, status, transport, errm, elapsed); if hc != 0 { log_hop(ctx, 1, attempt, S_VQD, vurl, status, transport, hc, 0, errm, elapsed, 1); return hc; }
let se = status_error(status); if se != 0 { if se == E_CAPTCHA || se == E_BLOCKED { clear_profile_cookies(ctx, 0, profile); } log_hop(ctx, 1, attempt, S_VQD, vurl, status, 0, se, 0, errm, elapsed, 1); if se == E_CAPTCHA || ((se == E_BLOCKED || se == E_RATE) && (headers_are_challenge(rh) || body_has_challenge_interstitial(resp))) { remember_and_solve(ctx, 1, vurl, resp, rh, status, browser_user_agent(profile)); } return se; }
if headers_are_challenge(rh) || body_is_captcha(resp) { clear_profile_cookies(ctx, 0, profile); log_hop(ctx, 1, attempt, S_VQD, vurl, status, 0, E_CAPTCHA, 0, "CAPTCHA on vqd page", elapsed, 1); remember_and_solve(ctx, 1, vurl, resp, rh, status, browser_user_agent(profile)); return E_CAPTCHA; }
if body_is_blocked(resp) { clear_profile_cookies(ctx, 0, profile); log_hop(ctx, 1, attempt, S_VQD, vurl, status, 0, E_BLOCKED, 0, "blocked page on vqd", elapsed, 1); return E_BLOCKED; } var vqd: u8[>..] = [];
if !extract_vqd(resp, vqd) { log_hop(ctx, 1, attempt, S_VQD, vurl, status, 0, E_UNAVAILABLE, 0, "vqd token not found", elapsed, 1); return E_UNAVAILABLE; } remember_cookies(ctx, rh); save_profile_cookies(ctx, 0, profile);
log_hop(ctx, 1, attempt, S_VQD, vurl, status, 0, E_OK, 0, "", elapsed, 0); var ve: u8[>..] = []; url_encode(ve, vqd, true); var form: u8[>..] = []; form.append("q="); for b in qe { form.push(b); }
form.append("&vqd="); for b in ve { form.push(b); } form.append("&kl=us-en&b="); let df = freshness_ddg(ctx.freshness); if df.len > 0 { form.append("&df="); for b in df { form.push(b); } } if ctx.captcha_token.len > 0 { var cte: u8[>..] = []; url_encode(cte, ctx.captcha_token, true); form.append("&g-recaptcha-response="); for b in cte { form.push(b); } }
let hurl = env_or("TRIWEB_DDG_HTML_URL", "https://html.duckduckgo.com/html/"); var post_headers: u8[>..] = []; build_browser_headers(post_headers, profile, 1); finalize_headers(post_headers, ctx); var resp2: u8[>..] = [];
var rh2: u8[>..] = []; var errm2: u8[>..] = []; status = 0; transport = 0; elapsed = 0.0; let hc2 = http_call(ctx, "POST", hurl, post_headers, form, tls_arg_for_profile(ctx, profile), 1, MAX_BODY, 2200, resp2, rh2, status, transport, errm2, elapsed);
if hc2 != 0 { log_hop(ctx, 1, attempt, S_HTML, hurl, status, transport, hc2, 0, errm2, elapsed, 1); return hc2; } let se2 = status_error(status);
if se2 != 0 { if se2 == E_CAPTCHA || se2 == E_BLOCKED { clear_profile_cookies(ctx, 0, profile); } log_hop(ctx, 1, attempt, S_HTML, hurl, status, 0, se2, 0, errm2, elapsed, 1); if se2 == E_CAPTCHA || ((se2 == E_BLOCKED || se2 == E_RATE) && (headers_are_challenge(rh2) || body_has_challenge_interstitial(resp2))) { remember_and_solve(ctx, 1, hurl, resp2, rh2, status, browser_user_agent(profile)); } return se2; } let pc = parse_ddg_html(ctx, resp2, rh2, 1); let cnt = ctx.last_count; if pc == 0 {
remember_cookies(ctx, rh2); save_profile_cookies(ctx, 0, profile); log_hop(ctx, 1, attempt, S_HTML, hurl, status, 0, E_OK, cnt, "", elapsed, 0); } else if pc == E_NO_RESULTS { log_hop(ctx, 1, attempt, S_HTML, hurl, status, 0, pc, 0, "valid HTML with no results", elapsed, 3); } else if pc == E_CAPTCHA {
clear_profile_cookies(ctx, 0, profile); log_hop(ctx, 1, attempt, S_HTML, hurl, status, 0, pc, 0, "CAPTCHA / human verification marker in HTML", elapsed, 1); remember_and_solve(ctx, 1, hurl, resp2, rh2, status, browser_user_agent(profile)); } else if pc == E_BLOCKED {
clear_profile_cookies(ctx, 0, profile); log_hop(ctx, 1, attempt, S_HTML, hurl, status, 0, pc, 0, "blocked / access denied page in HTML", elapsed, 1); } else { log_hop(ctx, 1, attempt, S_HTML, hurl, status, 0, pc, 0, "malformed or unrecognised HTML body", elapsed, 1); } return pc;
}
fn run_ddg_lite(ctx: Work&, attempt: i32) -> i32 { let profile = profile_for_attempt(ctx, attempt); load_profile_cookies(ctx, 1, profile); let base = env_or("TRIWEB_DDG_LITE_URL", "https://lite.duckduckgo.com/lite/");
// Warm the Lite form page first, as a person would, carrying the profile cookie jar forward to the POST.
var warm_headers: u8[>..] = []; build_browser_headers(warm_headers, profile, 0); finalize_headers(warm_headers, ctx); var resp: u8[>..] = []; var rh: u8[>..] = []; var errm: u8[>..] = []; var status: i32 = 0; var transport: i32 = 0; var elapsed: f64 = 0.0;
let hw = http_call(ctx, "GET", base, warm_headers, "", tls_arg_for_profile(ctx, profile), 1, MAX_BODY, 1500, resp, rh, status, transport, errm, elapsed); if hw != 0 { log_hop(ctx, 2, attempt, S_WARMUP, base, status, transport, hw, 0, errm, elapsed, 1); return hw; }
let swe = status_error(status); if swe != 0 { if swe == E_CAPTCHA || swe == E_BLOCKED { clear_profile_cookies(ctx, 1, profile); } log_hop(ctx, 2, attempt, S_WARMUP, base, status, 0, swe, 0, errm, elapsed, 1); if swe == E_CAPTCHA || ((swe == E_BLOCKED || swe == E_RATE) && (headers_are_challenge(rh) || body_has_challenge_interstitial(resp))) { remember_and_solve(ctx, 2, base, resp, rh, status, browser_user_agent(profile)); } return swe; }
if headers_are_challenge(rh) || body_is_captcha(resp) { clear_profile_cookies(ctx, 1, profile); log_hop(ctx, 2, attempt, S_WARMUP, base, status, 0, E_CAPTCHA, 0, "CAPTCHA on Lite warmup page", elapsed, 1); remember_and_solve(ctx, 2, base, resp, rh, status, browser_user_agent(profile)); return E_CAPTCHA; }
if body_is_blocked(resp) { clear_profile_cookies(ctx, 1, profile); log_hop(ctx, 2, attempt, S_WARMUP, base, status, 0, E_BLOCKED, 0, "blocked Lite warmup page", elapsed, 1); return E_BLOCKED; }
remember_cookies(ctx, rh); save_profile_cookies(ctx, 1, profile); log_hop(ctx, 2, attempt, S_WARMUP, base, status, 0, E_OK, 0, "", elapsed, 0);
var qq: u8[>..] = []; build_query_with_domain(ctx, qq); var qe: u8[>..] = []; url_encode(qe, qq, true); var form: u8[>..] = []; form.append("q="); for b in qe { form.push(b); } form.append("&kl=us-en&df=");
let df = freshness_ddg(ctx.freshness); if df.len > 0 { for b in df { form.push(b); } } if ctx.captcha_token.len > 0 { var cte: u8[>..] = []; url_encode(cte, ctx.captcha_token, true); form.append("&g-recaptcha-response="); for b in cte { form.push(b); } }
var post_headers: u8[>..] = []; build_browser_headers(post_headers, profile, 2); finalize_headers(post_headers, ctx); resp.clear(); rh.clear(); errm.clear(); status = 0; transport = 0; elapsed = 0.0;
let hc = http_call(ctx, "POST", base, post_headers, form, tls_arg_for_profile(ctx, profile), 1, MAX_BODY, 2000, resp, rh, status, transport, errm, elapsed); if hc != 0 { log_hop(ctx, 2, attempt, S_LITE, base, status, transport, hc, 0, errm, elapsed, 1); return hc; }
let se = status_error(status); if se != 0 { if se == E_CAPTCHA || se == E_BLOCKED { clear_profile_cookies(ctx, 1, profile); } log_hop(ctx, 2, attempt, S_LITE, base, status, 0, se, 0, errm, elapsed, 1); if se == E_CAPTCHA || ((se == E_BLOCKED || se == E_RATE) && (headers_are_challenge(rh) || body_has_challenge_interstitial(resp))) { remember_and_solve(ctx, 2, base, resp, rh, status, browser_user_agent(profile)); } return se; }
let pc = parse_ddg_lite(ctx, resp, rh, 2); let cnt = ctx.last_count; if pc == 0 { remember_cookies(ctx, rh); save_profile_cookies(ctx, 1, profile); log_hop(ctx, 2, attempt, S_LITE, base, status, 0, E_OK, cnt, "", elapsed, 0); }
else if pc == E_NO_RESULTS { log_hop(ctx, 2, attempt, S_LITE, base, status, 0, pc, 0, "valid Lite HTML with no results", elapsed, 3); } else if pc == E_CAPTCHA { clear_profile_cookies(ctx, 1, profile);
log_hop(ctx, 2, attempt, S_LITE, base, status, 0, pc, 0, "CAPTCHA / human verification marker in Lite HTML", elapsed, 1); remember_and_solve(ctx, 2, base, resp, rh, status, browser_user_agent(profile)); } else if pc == E_BLOCKED { clear_profile_cookies(ctx, 1, profile);
log_hop(ctx, 2, attempt, S_LITE, base, status, 0, pc, 0, "blocked / access denied page in Lite HTML", elapsed, 1); } else { log_hop(ctx, 2, attempt, S_LITE, base, status, 0, pc, 0, "malformed or unrecognised Lite HTML body", elapsed, 1); } return pc; }
// keyless independent-index backends: Mwmbl JSON API and Wikipedia MediaWiki search API
fn first_nonws_byte(s: const u8[:]) -> u8 { var i = 0; while i < s.len { let b = s[i]; if !is_ws_byte(b) { return b; } i++; } return 0; }
fn json_join_values(node: json::Node?, out: u8[>..]&) { out.clear(); if node { json::each(node) { seg => let v, ok = json::as_string(json::member(seg, "value")); if ok { out.append(v); } } } }
fn run_mwmbl(ctx: Work&, attempt: i32) -> i32 { let profile = profile_for_attempt(ctx, attempt); var qe: u8[>..] = []; url_encode(qe, ctx.qtext, true);
let base = env_or("TRIWEB_MWMBL_URL", "https://api.mwmbl.org/api/v1/search/"); var suffix: u8[>..] = []; suffix.append("s="); for b in qe { suffix.push(b); } let url = join_query(base, suffix);
var headers: u8[>..] = []; build_browser_headers(headers, profile, 3); finalize_headers(headers, ctx); var resp: u8[>..] = []; var rh: u8[>..] = []; var errm: u8[>..] = []; var status: i32 = 0; var transport: i32 = 0; var elapsed: f64 = 0.0;
let hc = http_call(ctx, "GET", url, headers, "", tls_arg_for_profile(ctx, profile), 1, MAX_BODY, 3200, resp, rh, status, transport, errm, elapsed); if hc != 0 { log_hop(ctx, 5, attempt, S_MWMBL, url, status, transport, hc, 0, errm, elapsed, 1); return hc; }
let se = status_error(status); if se != 0 { log_hop(ctx, 5, attempt, S_MWMBL, url, status, 0, se, 0, errm, elapsed, 1); if se == E_CAPTCHA || ((se == E_BLOCKED || se == E_RATE) && (headers_are_challenge(rh) || body_has_challenge_interstitial(resp))) { remember_and_solve(ctx, 5, url, resp, rh, status, browser_user_agent(profile)); } return se; }
var doc: json::Node[>..] = []; var decoded: u8[>..] = []; let root, perr = json::parse(resp, doc, decoded); var count: i32 = 0; var valid = false;
if root && first_nonws_byte(resp) == '[' { valid = true; var idx: i64 = 0; json::each(root) { item => idx++; if idx <= 80 { let u, uok = json::as_string(json::member(item, "url")); if uok && u.len > 0 {
var title_buf: u8[>..] = []; json_join_values(json::member(item, "title"), title_buf); if title_buf.len > 0 { var snip_buf: u8[>..] = []; json_join_values(json::member(item, "extract"), snip_buf); if add_raw(ctx, 5, count + 1, title_buf, u, snip_buf, "mwmbl", 0) { count++; } } } } }; }
ctx.last_count = count; if count > 0 { log_hop(ctx, 5, attempt, S_MWMBL, url, status, 0, E_OK, count, "", elapsed, 0); return E_OK; }
if headers_are_challenge(rh) || body_is_captcha(resp) { log_hop(ctx, 5, attempt, S_MWMBL, url, status, 0, E_CAPTCHA, 0, "CAPTCHA / human verification marker from Mwmbl", elapsed, 1); remember_and_solve(ctx, 5, url, resp, rh, status, browser_user_agent(profile)); return E_CAPTCHA; }
if body_is_blocked(resp) { log_hop(ctx, 5, attempt, S_MWMBL, url, status, 0, E_BLOCKED, 0, "blocked page from Mwmbl", elapsed, 1); return E_BLOCKED; }
if valid { log_hop(ctx, 5, attempt, S_MWMBL, url, status, 0, E_NO_RESULTS, 0, "valid Mwmbl JSON with no matching results", elapsed, 3); return E_NO_RESULTS; }
let msg = if root { "unexpected Mwmbl JSON body" } else { perr }; log_hop(ctx, 5, attempt, S_MWMBL, url, status, 0, E_UNAVAILABLE, 0, msg, elapsed, 1); return E_UNAVAILABLE; }
fn wiki_url(title: const u8[:]) -> u8[>..] { var tmp: u8[>..] = []; for b in title { if b == ' ' { tmp.push('_'); } else { tmp.push(b); } } var enc: u8[>..] = []; url_encode(enc, tmp, false);
var out: u8[>..] = []; out.append("https://en.wikipedia.org/wiki/"); for b in enc { out.push(b); } return out; }
fn run_wikipedia(ctx: Work&, attempt: i32) -> i32 { let profile = profile_for_attempt(ctx, attempt); var qe: u8[>..] = []; url_encode(qe, ctx.qtext, true);
let base = env_or("TRIWEB_WIKIPEDIA_URL", "https://en.wikipedia.org/w/api.php"); var suffix: u8[>..] = []; suffix.append("action=query&list=search&format=json&utf8=1&srsearch="); for b in qe { suffix.push(b); } suffix.append("&srlimit=10");
let url = join_query(base, suffix); var headers: u8[>..] = []; build_browser_headers(headers, profile, 3); finalize_headers(headers, ctx); var resp: u8[>..] = []; var rh: u8[>..] = []; var errm: u8[>..] = []; var status: i32 = 0; var transport: i32 = 0; var elapsed: f64 = 0.0;
let hc = http_call(ctx, "GET", url, headers, "", tls_arg_for_profile(ctx, profile), 1, MAX_BODY, 2800, resp, rh, status, transport, errm, elapsed); if hc != 0 { log_hop(ctx, 6, attempt, S_WIKIPEDIA, url, status, transport, hc, 0, errm, elapsed, 1); return hc; }
let se = status_error(status); if se != 0 { log_hop(ctx, 6, attempt, S_WIKIPEDIA, url, status, 0, se, 0, errm, elapsed, 1); if se == E_CAPTCHA || ((se == E_BLOCKED || se == E_RATE) && (headers_are_challenge(rh) || body_has_challenge_interstitial(resp))) { remember_and_solve(ctx, 6, url, resp, rh, status, browser_user_agent(profile)); } return se; }
var doc: json::Node[>..] = []; var decoded: u8[>..] = []; let root, perr = json::parse(resp, doc, decoded); var count: i32 = 0; var valid = false;
if root { let qn = json::member(root, "query"); if qn { let arr = json::member(qn, "search"); if arr { valid = true; var idx: i64 = 0; json::each(arr) { item => idx++; if idx <= 80 {
let t, tok = json::as_string(json::member(item, "title")); let snip, _sok = json::as_string(json::member(item, "snippet")); if tok && t.len > 0 { let u = wiki_url(t); if add_raw(ctx, 6, count + 1, t, u, snip, "wikipedia", 0) { count++; } } } }; } } }
ctx.last_count = count; if count > 0 { log_hop(ctx, 6, attempt, S_WIKIPEDIA, url, status, 0, E_OK, count, "", elapsed, 0); return E_OK; }
if headers_are_challenge(rh) || body_is_captcha(resp) { log_hop(ctx, 6, attempt, S_WIKIPEDIA, url, status, 0, E_CAPTCHA, 0, "CAPTCHA / human verification marker from Wikipedia", elapsed, 1); remember_and_solve(ctx, 6, url, resp, rh, status, browser_user_agent(profile)); return E_CAPTCHA; }
if body_is_blocked(resp) { log_hop(ctx, 6, attempt, S_WIKIPEDIA, url, status, 0, E_BLOCKED, 0, "blocked page from Wikipedia", elapsed, 1); return E_BLOCKED; }
if valid { log_hop(ctx, 6, attempt, S_WIKIPEDIA, url, status, 0, E_NO_RESULTS, 0, "valid Wikipedia search JSON with no matching results", elapsed, 3); return E_NO_RESULTS; }
let msg = if root { "unexpected Wikipedia JSON body" } else { perr }; log_hop(ctx, 6, attempt, S_WIKIPEDIA, url, status, 0, E_UNAVAILABLE, 0, msg, elapsed, 1); return E_UNAVAILABLE; }
// persistent search cache + full-page extraction helpers
fn fnv1a(s: const u8[:]) -> u64 { var h: u64 = 1469598103934665603; for b in s { h = h ^ (b as u64); h = h * 1099511628211; } return h; }
fn hex64(v: u64) -> u8[>..] { let hx = "0123456789abcdef"; var out: u8[>..] = []; var shift: i64 = 60; while shift >= 0 { out.push(hx[((v >> (shift as u64)) & 15) as i64] as u8); shift -= 4; } return out; }
fn cache_key(ctx: Work&) -> u64 { var k: u8[>..] = []; k.append(VERSION); k.push(31); for b in ctx.qtext { k.push(lower_b(b)); } k.push(31); for b in ctx.domain { k.push(b); } k.push(31);
for b in ctx.backend_sel { k.push(lower_b(b)); } k.push(31); for b in ctx.searx_url { k.push(b); } k.push(31); var n1: u8[>..] = []; format_int(n1, ctx.top); k.append(","); for b in n1 { k.push(b); }
k.push(31); var n2: u8[>..] = []; format_int(n2, ctx.retries); for b in n2 { k.push(b); } k.push(31); var n3: u8[>..] = []; format_int(n3, ctx.extract_n); for b in n3 { k.push(b); }
k.push(31); k.push((48 + ctx.freshness) as u8); k.push((48 + ctx.mode) as u8); k.push(31); var vd = env_or("TRIWEB_DDG_VQD_URL", ""); for b in vd { k.push(b); } k.push(31);
var vh = env_or("TRIWEB_DDG_HTML_URL", ""); for b in vh { k.push(b); } k.push(31); var vl = env_or("TRIWEB_DDG_LITE_URL", ""); for b in vl { k.push(b); } k.push(31);
var vy = env_or("TRIWEB_YOUTUBE_URL", ""); for b in vy { k.push(b); } k.push(31); var vm = env_or("TRIWEB_MWMBL_URL", ""); for b in vm { k.push(b); } k.push(31);
var vw = env_or("TRIWEB_WIKIPEDIA_URL", ""); for b in vw { k.push(b); } k.push(31);
var px: u8[>..] = []; if env("TRIWEB_PROXY", px) { for b in px { k.push(b); } } k.push(31); for b in ctx.tls_profile { k.push(b); } k.push(31); k.push((48 + ctx.captcha_mode) as u8); var ki: u8[>..] = []; if env("TRIWEB_IMPERSONATE", ki) { k.push(31); for b in ki { k.push(b); } } ki.clear(); if env("TRIWEB_IMPERSONATE_PROFILE", ki) { k.push(31); for b in ki { k.push(b); } } return fnv1a(k); }
fn cache_dir_path(ctx: Work&) -> u8[>..] { var dir: u8[>..] = []; if ctx.cache_dir.len > 0 { for b in ctx.cache_dir { dir.push(b); } return dir; }
var v: u8[>..] = []; if env("TRIWEB_CACHE_DIR", v) && v.len > 0 { for b in v { dir.push(b); } return dir; }
var home: u8[>..] = []; if env("HOME", home) && home.len > 0 { for b in home { dir.push(b); } var mid: u8[>..] = []; for b in dir { mid.push(b); } mid.append("/.cache"); if !is_dir(mid) { make_dir(mid); }
dir.append("/.cache/triweb"); return dir; } return dir; }
fn cache_file_path(ctx: Work&) -> u8[>..] { var dir = cache_dir_path(ctx); var out: u8[>..] = []; for b in dir { out.push(b); } let hex = hex64(cache_key(ctx)); out.append("/"); for b in hex { out.push(b); } out.append(".json"); return out; }
fn replace_first(s: const u8[:], old: const u8[:], nw: const u8[:]) -> u8[>..] { var out: u8[>..] = []; let p = find_sub_b(s, old, 0); if p < 0 { for b in s { out.push(b); } return out; }
for i in 0..p { out.push(s[i]); } for b in nw { out.push(b); } for i in p + old.len..s.len { out.push(s[i]); } return out; }
fn cache_try_load(ctx: Work&) -> bool { if ctx.cache_ttl <= 0 || ctx.cache_refresh || ctx.jsonl || ctx.graph_on { return false; } let path = cache_file_path(ctx); if path.len == 0 || !file_exists(path) { return false; }
var data: u8[>..] = []; if !read_file(path, data) || data.len < 32 { return false; } let nl = find_sub_b(data, "\n", 0); if nl < 16 { return false; } let prefix = "TRIWEB_CACHE_V1 "; if !bytes_starts_with(data, prefix) { return false; }
let exp, ok = parse_int(data[16..nl]); if !ok { return false; } if exp <= (time() as i64) { return false; } let body = data[nl + 1..]; if body.len < 2 || body[0] != '{' { return false; }
let patched = replace_first(body, "\"cached\":false,\"cache_ttl\"", "\"cached\":true ,\"cache_ttl\""); ctx.cache_hit = true; write_stdout(patched); return true; }
fn cache_store(ctx: Work&, body: const u8[:]) { if ctx.cache_ttl <= 0 || ctx.jsonl || ctx.graph_on || body.len == 0 { return; } var dir = cache_dir_path(ctx); if dir.len == 0 { return; }
if !is_dir(dir) { make_dir(dir); } if !is_dir(dir) { return; } let path = cache_file_path(ctx); if path.len == 0 { return; } var out: u8[>..] = []; out.append("TRIWEB_CACHE_V1 "); format_int(out, (time() as i64) + ctx.cache_ttl); out.push('\n'); out.append(body); write_file_atomic(path, out); }
fn tag_is_at(body: const u8[:], st: i64, en: i64, lit: const u8[:]) -> bool { if en - st != lit.len { return false; } for k in 0..lit.len { if lower_b(body[st + k]) != lit[k] { return false; } } return true; }
fn strip_noncontent(body: const u8[:]) -> u8[>..] { var out: u8[>..] = []; var i: i64 = 0; while i < body.len { if body[i] == '<' {
if i + 3 < body.len && body[i + 1] == '!' && body[i + 2] == '-' && body[i + 3] == '-' { let ce = find_sub_b(body, "-->", i + 4); if ce < 0 { i = body.len; } else { i = ce + 3; } continue; }
if i + 1 < body.len && (body[i + 1] == '!' || body[i + 1] == '?') { let gt = find_sub_b(body, ">", i + 1); if gt < 0 { i = body.len; } else { i = gt + 1; out.push(' '); } continue; }
var j = i + 1; var closing = false; if j < body.len && body[j] == '/' { closing = true; j++; } while j < body.len && is_ws_byte(body[j]) { j++; }
let ns = j; while j < body.len && is_alpha(body[j]) { j++; } let ne = j;
if ne > ns && !closing && (tag_is_at(body, ns, ne, "script") || tag_is_at(body, ns, ne, "style") || tag_is_at(body, ns, ne, "noscript") || tag_is_at(body, ns, ne, "template") || tag_is_at(body, ns, ne, "nav") || tag_is_at(body, ns, ne, "footer") || tag_is_at(body, ns, ne, "aside") || tag_is_at(body, ns, ne, "form") || tag_is_at(body, ns, ne, "svg")) { var close: u8[>..] = []; close.append("</"); for k in ns..ne { close.push(lower_b(body[k])); }
let cp = find_ci(body, close, j); if cp < 0 { i = body.len; } else { let gt = find_sub_b(body, ">", cp + close.len); if gt < 0 { i = body.len; } else { i = gt + 1; out.push(' '); } } continue; }
if ne > ns { var q: u8 = 0; var gt: i64 = -1; var k = ne; while k < body.len { let c = body[k]; if q != 0 { if c == q { q = 0; } } else if c == '"' || c == '\'' { q = c; } else if c == '>' { gt = k; break; } k++; }
if gt >= 0 { i = gt + 1; out.push(' '); continue; } }
out.push('<'); i++; continue; } out.push(body[i]); i++; } return out; }
fn normalize_text(s: const u8[:]) -> u8[>..] { var out: u8[>..] = []; var i: i64 = 0; var pending = false; while i < s.len { let b = s[i]; if b == '&' { var ent: u8[>..] = []; let used = decode_entity(ent, s, i); if used > 0 {
if ent.len > 0 { for x in ent { if is_ws_byte(x) { if out.len > 0 { pending = true; } } else { if pending && out.len > 0 { out.push(' '); } pending = false; out.push(x); } } } i += used; continue; } }
if is_ws_byte(b) { if out.len > 0 { pending = true; } i++; continue; } if pending && out.len > 0 { out.push(' '); } pending = false; out.push(b); i++; } return out; }
fn trim_utf8_head(s: const u8[:], max: i64) -> u8[>..] { var n = min(s.len, max); if n < s.len { while n > 0 && (s[n] & 0xC0) == 0x80 { n--; } } var out: u8[>..] = []; for k in 0..n { out.push(s[k]); } return out; }
fn count_words(s: const u8[:]) -> i64 { var n: i64 = 0; var inw = false; for b in s { if is_ws_byte(b) { inw = false; } else if !inw { n++; inw = true; } } return n; }
fn find_page(ctx: Work&, ci: i32) -> i64 { for pi in 0..ctx.pages.len { if ctx.pages[pi].ci == ci { return pi as i64; } } return -1; }
fn extract_region(body: const u8[:], tag: const u8[:], out: u8[>..]&) -> bool { out.clear(); var open: u8[>..] = []; open.push('<'); for b in tag { open.push(b); } let p = find_ci(body, open, 0); if p < 0 { return false; }
let gt = find_sub_b(body, ">", p); if gt < 0 { return false; } var close: u8[>..] = []; close.append("</"); for b in tag { close.push(b); } close.push('>'); let ce = find_ci(body, close, gt + 1); if ce < 0 { return false; }
for k in gt + 1..ce { out.push(body[k]); } return true; }
fn extract_pages(ctx: Work&) { let want = min(ctx.extract_n, ctx.selected.len as i64); for si in 0..want { let ci = ctx.selected[si] as i64; let uo = ctx.clusters[ci].url_o; let ul = ctx.clusters[ci].url_l; var url: u8[>..] = []; for k in 0..ul { url.push(ctx.blob[uo + k]); }
var headers: u8[>..] = []; build_browser_headers(headers, 0, 0); finalize_headers(headers, ctx); var resp: u8[>..] = []; var rh: u8[>..] = []; var errm: u8[>..] = [];
var status: i32 = 0; var transport: i32 = 0; var elapsed: f64 = 0.0; let hc = http_call(ctx, "GET", url, headers, "", tls_arg_for_profile(ctx, 0), 1, MAX_PAGE_BODY, 1800, resp, rh, status, transport, errm, elapsed); var code = if hc != 0 { hc } else { status_error(status) };
var text: u8[>..] = []; var ok = false; var truncated = false; if code == 0 { var binary = false; for b in resp { if b == 0 { binary = true; break; } } if binary { code = E_UNAVAILABLE; errm.clear(); errm.append("binary page content"); }
else { let stripped = strip_noncontent(resp); let cleaned = normalize_text(stripped); var challenged = false;
if headers_are_challenge(rh) || body_has_challenge_interstitial(resp) { challenged = true; code = E_CAPTCHA; }
else if body_has_blocked_interstitial(resp) { challenged = true; code = E_BLOCKED; }
else if cleaned.len < 600 && body_is_captcha(resp) { challenged = true; code = E_CAPTCHA; }
else if cleaned.len < 600 && body_is_blocked(resp) { challenged = true; code = E_BLOCKED; }
if challenged { errm.clear(); if code == E_CAPTCHA { errm.append("challenge page detected"); } else { errm.append("blocked page detected"); } } else {
var chosen: u8[>..] = []; var region: u8[>..] = []; if extract_region(resp, "article", region) { var rc = normalize_text(strip_noncontent(region)); if rc.len >= 200 { for x in rc { chosen.push(x); } } }
if chosen.len == 0 { region.clear(); if extract_region(resp, "main", region) { var rc2 = normalize_text(strip_noncontent(region)); if rc2.len >= 200 { for x in rc2 { chosen.push(x); } } } }
var final_text: u8[>..] = []; if chosen.len > 0 { for x in chosen { final_text.push(x); } } else { for x in cleaned { final_text.push(x); } }
truncated = final_text.len > MAX_EXTRACT; text = trim_utf8_head(final_text, MAX_EXTRACT); if text.len == 0 { code = E_NO_RESULTS; errm.clear(); errm.append("no extractable text"); } else { ok = true; } } } }
let words = count_words(text); let to, tl = blob_put_cap(ctx, text, MAX_EXTRACT + 4); var em: u8[>..] = []; if !ok { em.append(err_name(code)); if errm.len > 0 { em.append(": "); em.append(errm); } }
let eo, el = blob_put_cap(ctx, em, 200); let puo, pul = blob_put_cap(ctx, url, 420); ctx.pages.push(Page { ci: ci as i32, ok: ok, status: status, truncated: truncated, cached: false, ctype: 0, url_o: puo, url_l: pul, text_o: to, text_l: tl, err_o: eo, err_l: el, words: words, elapsed: elapsed });
log_hop(ctx, 3, 1, S_EXTRACT, url, status, transport, if ok { E_OK } else { code }, 1, em, elapsed, if ok { 0 } else { 1 }); } }
fn append_page_field(out: u8[>..]&, ctx: Work&, ci: i32) { let pi = find_page(ctx, ci); if pi < 0 { return; } let p = ctx.pages[pi]; out.append(",\"page\":{\"ok\":"); out.append(if p.ok { "true" } else { "false" }); out.append(",\"status\":"); format_int(out, p.status as i64);
out.append(",\"url\":"); json_str(out, ctx.blob[p.url_o..p.url_o + p.url_l]); out.append(",\"text\":"); json_str(out, ctx.blob[p.text_o..p.text_o + p.text_l]); out.append(",\"truncated\":"); out.append(if p.truncated { "true" } else { "false" });
out.append(",\"words\":"); format_int(out, p.words); out.append(",\"content_type\":\"text/html\""); out.append(",\"cached\":"); out.append(if p.cached { "true" } else { "false" }); out.append(",\"elapsed_ms\":"); json_num(out, p.elapsed, 1);
out.append(",\"error\":"); let el = p.err_l; if el == 0 { out.append("null"); } else { json_str(out, ctx.blob[p.err_o..p.err_o + el]); } out.push('}'); }
// direct YouTube HTML search (CamoFox @youtube_search macro concept; keyless site search)
fn yt_extract_json(body: const u8[:], out: u8[>..]&) -> bool { out.clear(); var marker = find_sub_b(body, "\"ytInitialData\"", 0); if marker < 0 { marker = find_sub_b(body, "ytInitialData", 0); } if marker < 0 { return false; }
var i = marker + 1; var steps = 0; while i < body.len && body[i] != '=' { i++; steps++; if steps > 96 { return false; } } if i >= body.len { return false; } i++; while i < body.len && is_ws_byte(body[i]) { i++; }
if i >= body.len || body[i] != '{' { return false; } let start = i; var depth = 0; var in_str = false; var esc = false;
while i < body.len { let b = body[i]; if in_str { if esc { esc = false; } else if b == '\\' { esc = true; } else if b == '"' { in_str = false; } } else { if b == '"' { in_str = true; } else if b == '{' { depth++; } else if b == '}' { depth--; if depth == 0 { let end = i + 1; for k in start..end { out.push(body[k]); } return true; } } } i++; } return false; }
fn yt_text_node(node: json::Node?, out: u8[>..]&) { out.clear(); if !node { return; } let runs = json::member(node, "runs"); if runs { json::each(runs) { r => let t, ok = json::as_string(json::member(r, "text")); if ok { out.append(t); } } } else { let t, ok = json::as_string(json::member(node, "simpleText")); if ok { out.append(t); } } }
fn run_youtube(ctx: Work&, attempt: i32) -> i32 { let profile = profile_for_attempt(ctx, attempt); var qe: u8[>..] = []; url_encode(qe, ctx.qtext, true);
let base = env_or("TRIWEB_YOUTUBE_URL", "https://www.youtube.com/results"); var suffix: u8[>..] = []; suffix.append("search_query="); for b in qe { suffix.push(b); } let url = join_query(base, suffix);
var headers: u8[>..] = []; build_browser_headers(headers, profile, 0); headers.append("Referer: https://www.youtube.com/\n"); finalize_headers(headers, ctx);
var resp: u8[>..] = []; var rh: u8[>..] = []; var errm: u8[>..] = []; var status: i32 = 0; var transport: i32 = 0; var elapsed: f64 = 0.0;
let hc = http_call(ctx, "GET", url, headers, "", tls_arg_for_profile(ctx, profile), 1, MAX_BODY, 3000, resp, rh, status, transport, errm, elapsed); if hc != 0 { log_hop(ctx, 4, attempt, S_YOUTUBE, url, status, transport, hc, 0, errm, elapsed, 1); return hc; }
let se = status_error(status); if se != 0 { log_hop(ctx, 4, attempt, S_YOUTUBE, url, status, 0, se, 0, errm, elapsed, 1); if se == E_CAPTCHA || ((se == E_BLOCKED || se == E_RATE) && (headers_are_challenge(rh) || body_has_challenge_interstitial(resp))) { remember_and_solve(ctx, 4, url, resp, rh, status, browser_user_agent(profile)); } return se; }
if body_is_captcha(resp) { log_hop(ctx, 4, attempt, S_YOUTUBE, url, status, 0, E_CAPTCHA, 0, "CAPTCHA / human verification marker in YouTube HTML", elapsed, 1); remember_and_solve(ctx, 4, url, resp, rh, status, browser_user_agent(profile)); return E_CAPTCHA; }
var jbody: u8[>..] = []; if !yt_extract_json(resp, jbody) { if body_is_blocked(resp) { log_hop(ctx, 4, attempt, S_YOUTUBE, url, status, 0, E_BLOCKED, 0, "blocked page or missing YouTube ytInitialData", elapsed, 1); return E_BLOCKED; } log_hop(ctx, 4, attempt, S_YOUTUBE, url, status, 0, E_UNAVAILABLE, 0, "ytInitialData not found in YouTube HTML", elapsed, 1); return E_UNAVAILABLE; }
var ydoc: json::Node[>..] = []; var ydec: u8[>..] = []; let yroot, yerr = json::parse(jbody, ydoc, ydec); if !yroot { log_hop(ctx, 4, attempt, S_YOUTUBE, url, status, 0, E_UNAVAILABLE, 0, "malformed YouTube ytInitialData JSON", elapsed, 1); return E_UNAVAILABLE; }
let conts = json::member(json::member(json::member(json::member(json::member(yroot, "contents"), "twoColumnSearchResultsRenderer"), "primaryContents"), "sectionListRenderer"), "contents");
if !conts { log_hop(ctx, 4, attempt, S_YOUTUBE, url, status, 0, E_UNAVAILABLE, 0, "unexpected YouTube result structure", elapsed, 1); return E_UNAVAILABLE; }
var count: i32 = 0; var saw_section = false;
json::each(conts) { sec => let isr = json::member(sec, "itemSectionRenderer"); if isr { let items = json::member(isr, "contents"); if items { saw_section = true; json::each(items) { cell =>
let v = json::member(cell, "videoRenderer"); if v { let vid, vok = json::as_string(json::member(v, "videoId")); if vok && vid.len > 0 { var title: u8[>..] = []; yt_text_node(json::member(v, "title"), title);
if title.len > 0 { var vurl: u8[>..] = []; vurl.append("https://www.youtube.com/watch?v="); for bb in vid { vurl.push(bb); } var snip: u8[>..] = []; var part: u8[>..] = [];
yt_text_node(json::member(v, "ownerText"), part); if part.len > 0 { snip.append(part); } yt_text_node(json::member(v, "lengthText"), part); if part.len > 0 { if snip.len > 0 { snip.append(" | "); } snip.append(part); }
yt_text_node(json::member(v, "viewCountText"), part); if part.len > 0 { if snip.len > 0 { snip.append(" | "); } snip.append(part); } yt_text_node(json::member(v, "publishedTimeText"), part); if part.len > 0 { if snip.len > 0 { snip.append(" | "); } snip.append(part); }
if add_raw(ctx, 4, count + 1, title, vurl, snip, "youtube", 0) { count++; } } } } } } } };
ctx.last_count = count; if count > 0 { log_hop(ctx, 4, attempt, S_YOUTUBE, url, status, 0, E_OK, count, "", elapsed, 0); return E_OK; }
if saw_section { log_hop(ctx, 4, attempt, S_YOUTUBE, url, status, 0, E_NO_RESULTS, 0, "valid YouTube results page with no videos", elapsed, 3); return E_NO_RESULTS; }
log_hop(ctx, 4, attempt, S_YOUTUBE, url, status, 0, E_UNAVAILABLE, 0, "no videoRenderer entries in YouTube JSON", elapsed, 1); return E_UNAVAILABLE; }
// headless graph connections: append-only JSONL evidence graph (no daemon/browser/DB)
struct GEvent { kind: i32, observed_at: i64, expires_at: i64, pub_year: i32, id_o: i32, id_l: i32, obs_o: i32, obs_l: i32, subj_o: i32, subj_l: i32, skey_o: i32, skey_l: i32, pred_o: i32, pred_l: i32, obj_o: i32, obj_l: i32, okey_o: i32, okey_l: i32, quote_o: i32, quote_l: i32, src_o: i32, src_l: i32, host_o: i32, host_l: i32, be_o: i32, be_l: i32, fam_o: i32, fam_l: i32, query_o: i32, query_l: i32, origin_o: i32, origin_l: i32, }
root struct Graph { blob: u8[>..] = [], events: GEvent[>..] = [], path: u8[>..] = [], space: u8[>..] = [], added: i64 = 0, corrupt: i64 = 0, }
fn graph_space_valid(s: const u8[:]) -> bool { if s.len == 0 || s.len > 32 { return false; } if eq_lit(s, ".") || eq_lit(s, "..") { return false; }
for b in s { if !(is_alpha(b) || is_digit(b) || b == '_' || b == '-' || b == '.') { return false; } } return true; }
fn graph_space_path(ctx: Work&, space: const u8[:]) -> u8[>..] { var out: u8[>..] = []; let dir = cache_dir_path(ctx); for b in dir { out.push(b); } out.append("/graph/"); for b in space { out.push(b); } return out; }
fn graph_file_path(ctx: Work&, space: const u8[:]) -> u8[>..] { var out = graph_space_path(ctx, space); out.append("/events.jsonl"); return out; }
fn graph_ensure_dirs(ctx: Work&, space: const u8[:]) { let dir = cache_dir_path(ctx); if dir.len == 0 { return; } if !is_dir(dir) { make_dir(dir); }
var root: u8[>..] = []; for b in dir { root.push(b); } root.append("/graph"); if !is_dir(root) { make_dir(root); }
let sp = graph_space_path(ctx, space); if !is_dir(sp) { make_dir(sp); } }
fn gblob_put(g: Graph&, s: const u8[:], cap: i64) -> i32, i32 { var n = s.len; if n > cap { n = cap; while n > 0 && (s[n - 1] & 0xC0) == 0x80 { n--; } }
let o = g.blob.len as i32; for k in 0..n { g.blob.push(s[k]); } return o, n as i32; }
fn gblob_get(g: Graph&, o: i32, l: i32) -> const u8[:] { let a = o as i64; let b = a + (l as i64); return g.blob[a..b]; }
fn graph_entity_key(s: const u8[:]) -> u8[>..] { var out: u8[>..] = []; var pending = false; for b in s { if is_ws_byte(b) || b == '_' { if out.len > 0 { pending = true; } continue; } if pending && out.len > 0 { out.push(' '); } pending = false; if b >= 'A' && b <= 'Z' { out.push(b + 32); } else { out.push(b); } }
while out.len > 0 && (out[out.len - 1] == ' ' || out[out.len - 1] == '.' || out[out.len - 1] == ',') { out.pop(); } return out; }
fn graph_edge_id(sk: const u8[:], pred: const u8[:], ok: const u8[:]) -> u8[>..] { var b: u8[>..] = []; for x in sk { b.push(x); } b.push(31); for x in pred { b.push(x); } b.push(31); for x in ok { b.push(x); }
let hx = hex64(fnv1a(b)); var out: u8[>..] = []; out.append("e_"); for k in 0..16 { out.push(hx[k]); } return out; }
fn graph_obs_id(id: const u8[:], src: const u8[:], quote: const u8[:], query: const u8[:]) -> u8[>..] { var b: u8[>..] = []; for x in id { b.push(x); } b.push(31); for x in src { b.push(x); } b.push(31); for x in query { b.push(x); } b.push(31); for x in quote { b.push(x); }
return hex64(fnv1a(b)); }
fn graph_ev_json(g: Graph&, ev: GEvent, out: u8[>..]&) { out.append("{\"id\":"); json_str(out, gblob_get(g, ev.id_o, ev.id_l)); out.append(",\"obs\":"); json_str(out, gblob_get(g, ev.obs_o, ev.obs_l));
out.append(",\"kind\":"); json_str(out, if ev.kind == 1 { "no_evidence" } else { "relation" }); out.append(",\"subject\":"); json_str(out, gblob_get(g, ev.subj_o, ev.subj_l)); out.append(",\"subject_key\":"); json_str(out, gblob_get(g, ev.skey_o, ev.skey_l));
out.append(",\"predicate\":"); json_str(out, gblob_get(g, ev.pred_o, ev.pred_l)); out.append(",\"object\":"); json_str(out, gblob_get(g, ev.obj_o, ev.obj_l)); out.append(",\"object_key\":"); json_str(out, gblob_get(g, ev.okey_o, ev.okey_l));
out.append(",\"quote\":"); json_str(out, gblob_get(g, ev.quote_o, ev.quote_l)); out.append(",\"source_url\":"); json_str(out, gblob_get(g, ev.src_o, ev.src_l)); out.append(",\"host\":"); json_str(out, gblob_get(g, ev.host_o, ev.host_l)); out.append(",\"backend\":"); json_str(out, gblob_get(g, ev.be_o, ev.be_l)); out.append(",\"family\":"); json_str(out, gblob_get(g, ev.fam_o, ev.fam_l));
out.append(",\"query\":"); json_str(out, gblob_get(g, ev.query_o, ev.query_l)); out.append(",\"origin\":"); json_str(out, gblob_get(g, ev.origin_o, ev.origin_l)); out.append(",\"observed_at\":"); format_int(out, ev.observed_at);
out.append(",\"expires_at\":"); format_int(out, ev.expires_at); out.append(",\"pub_year\":"); format_int(out, ev.pub_year as i64); out.push('}'); }
fn graph_contains_obs(g: Graph&, id: const u8[:], obs: const u8[:], now: i64) -> bool { for i in 0..g.events.len { let e = g.events[i];
if blobs_eq(g, gblob_get(g, e.id_o, e.id_l), id) && blobs_eq(g, gblob_get(g, e.obs_o, e.obs_l), obs) { if e.kind != 1 || e.expires_at > now { return true; } } } return false; }
fn blobs_eq(g: Graph&, a: const u8[:], b: const u8[:]) -> bool { if a.len != b.len { return false; } for k in 0..a.len { if a[k] != b[k] { return false; } } return true; }
fn graph_compact(g: Graph&) { if g.path.len == 0 || g.events.len == 0 { return; } let keep = GRAPH_MAX_EVENTS / 2; var st = 0; if g.events.len > keep { st = g.events.len - keep; }
var out: u8[>..] = []; for i in st..g.events.len { if i > st { out.push('\n'); } graph_ev_json(g, g.events[i], out); } if out.len > 0 { out.push('\n'); } write_file_atomic(g.path, out); }
fn graph_append_raw(g: Graph&, line: const u8[:]) -> bool { var rc = triweb_graph_append(g.path, line, GRAPH_MAX_BYTES); if rc == 1 { graph_compact(g); rc = triweb_graph_append(g.path, line, GRAPH_MAX_BYTES); }
if rc != 0 { return false; } g.added++; return true; }
fn graph_add_event(g: Graph&, kind: i32, subject: const u8[:], predicate: const u8[:], object: const u8[:], quote: const u8[:], source_url: const u8[:], host: const u8[:], backend: const u8[:], family: const u8[:], query: const u8[:], origin: const u8[:], pub_year: i32, observed_at: i64, expires_at: i64) -> bool {
if g.added >= GRAPH_MAX_QUERY_EVENTS { return false; } if g.path.len == 0 { return false; }
let sk = graph_entity_key(subject); let ok = graph_entity_key(object); if sk.len == 0 || ok.len == 0 || predicate.len == 0 { return false; }
let id = graph_edge_id(sk, predicate, ok); let obs = graph_obs_id(id, source_url, quote, query); if graph_contains_obs(g, id, obs, observed_at) { return false; }
var line: u8[>..] = []; line.append("{\"id\":"); json_str(line, id); line.append(",\"obs\":"); json_str(line, obs); line.append(",\"kind\":"); json_str(line, if kind == 1 { "no_evidence" } else { "relation" });
line.append(",\"subject\":"); json_str(line, subject); line.append(",\"subject_key\":"); json_str(line, sk); line.append(",\"predicate\":"); json_str(line, predicate); line.append(",\"object\":"); json_str(line, object);
line.append(",\"object_key\":"); json_str(line, ok); line.append(",\"quote\":"); json_str(line, quote); line.append(",\"source_url\":"); json_str(line, source_url); line.append(",\"host\":"); json_str(line, host); line.append(",\"backend\":"); json_str(line, backend); line.append(",\"family\":"); json_str(line, family);
line.append(",\"query\":"); json_str(line, query); line.append(",\"origin\":"); json_str(line, origin); line.append(",\"observed_at\":"); format_int(line, observed_at); line.append(",\"expires_at\":"); format_int(line, expires_at);
line.append(",\"pub_year\":"); format_int(line, pub_year as i64); line.push('}'); line.push('\n');
if !graph_append_raw(g, line) { return false; }
let id_o, id_l = gblob_put(g, id, 48); let obs_o, obs_l = gblob_put(g, obs, 64); let s_o, s_l = gblob_put(g, subject, 80); let sk_o, sk_l = gblob_put(g, sk, 80); let p_o, p_l = gblob_put(g, predicate, 40);
let o_o, o_l = gblob_put(g, object, 80); let ok_o, ok_l = gblob_put(g, ok, 80); let q_o, q_l = gblob_put(g, quote, 240); let u_o, u_l = gblob_put(g, source_url, 420); let h_o, h_l = gblob_put(g, host, 120);
let be_o, be_l = gblob_put(g, backend, 24); let fa_o, fa_l = gblob_put(g, family, 40); let qu_o, qu_l = gblob_put(g, query, 200); let or_o, or_l = gblob_put(g, origin, 24);
g.events.push(GEvent { kind: kind, observed_at: observed_at, expires_at: expires_at, pub_year: pub_year, id_o: id_o, id_l: id_l, obs_o: obs_o, obs_l: obs_l, subj_o: s_o, subj_l: s_l, skey_o: sk_o, skey_l: sk_l,
pred_o: p_o, pred_l: p_l, obj_o: o_o, obj_l: o_l, okey_o: ok_o, okey_l: ok_l, quote_o: q_o, quote_l: q_l, src_o: u_o, src_l: u_l, host_o: h_o, host_l: h_l, be_o: be_o, be_l: be_l, fam_o: fa_o, fam_l: fa_l, query_o: qu_o, query_l: qu_l, origin_o: or_o, origin_l: or_l }); return true; }
fn graph_load(g: Graph&, ctx: Work&, space: const u8[:]) { g.blob.clear(); g.events.clear(); g.added = 0; g.corrupt = 0; g.space.clear(); for b in space { g.space.push(b); } let p = graph_file_path(ctx, space); g.path.clear(); for b in p { g.path.push(b); }
if !file_exists(g.path) { return; } var data: u8[>..] = []; if !read_file(g.path, data) { return; } var st: i64 = 0;
while st < data.len { var en = st; while en < data.len && data[en] != '\n' { en++; } if en > st { let lv = data[st..en]; var doc: json::Node[>..] = []; var dec: u8[>..] = []; let root, perr = json::parse(lv, doc, dec);
if root { let ks, ksok = json::as_string(json::member(root, "kind")); let kind: i32 = if ksok && eq_lit(ks, "no_evidence") { 1 } else { 0 }; let obs, _o = json::as_i64(json::member(root, "observed_at")); let exp, _e = json::as_i64(json::member(root, "expires_at"));
let py, _p = json::as_i64(json::member(root, "pub_year"));
let id_o, id_l = gtake(g, root, "id", 48); let ob_o, ob_l = gtake(g, root, "obs", 64); let s_o, s_l = gtake(g, root, "subject", 80); let sk_o, sk_l = gtake(g, root, "subject_key", 80); let p_o, p_l = gtake(g, root, "predicate", 40);
let o_o, o_l = gtake(g, root, "object", 80); let ok_o, ok_l = gtake(g, root, "object_key", 80); let q_o, q_l = gtake(g, root, "quote", 240); let u_o, u_l = gtake(g, root, "source_url", 420); let h_o, h_l = gtake(g, root, "host", 120);
let be_o, be_l = gtake(g, root, "backend", 24); let fa_o, fa_l = gtake(g, root, "family", 40); let qu_o, qu_l = gtake(g, root, "query", 200); let or_o, or_l = gtake(g, root, "origin", 24);
if id_l > 0 && sk_l > 0 && ok_l > 0 { g.events.push(GEvent { kind: kind, observed_at: obs, expires_at: exp, pub_year: py as i32, id_o: id_o, id_l: id_l, obs_o: ob_o, obs_l: ob_l, subj_o: s_o, subj_l: s_l, skey_o: sk_o, skey_l: sk_l,
pred_o: p_o, pred_l: p_l, obj_o: o_o, obj_l: o_l, okey_o: ok_o, okey_l: ok_l, quote_o: q_o, quote_l: q_l, src_o: u_o, src_l: u_l, host_o: h_o, host_l: h_l, be_o: be_o, be_l: be_l, fam_o: fa_o, fam_l: fa_l, query_o: qu_o, query_l: qu_l, origin_o: or_o, origin_l: or_l }); } }
else { g.corrupt++; } } st = en + 1; } }
fn gtake(g: Graph&, root: json::Node?, key: const u8[:], cap: i64) -> i32, i32 { let s, ok = json::as_string(json::member(root, key)); if !ok || s.len == 0 { return 0, 0; } return gblob_put(g, s, cap); }
// deterministic high-precision relation extraction over retrieved title/snippet/page text
fn is_entity_punct(b: u8) -> bool { return b == '.' || b == ',' || b == ';' || b == ':' || b == '!' || b == '?' || b == '(' || b == ')' || b == '[' || b == ']' || b == '{' || b == '}' || b == '"'; }
fn list_has_word_ci(w: const u8[:], list: const u8[:]) -> bool { if w.len == 0 { return false; } var start: i64 = 0; var i: i64 = 0;
while i <= list.len { if i == list.len || list[i] == ' ' { if i > start && (i - start) == w.len { var ok = true; for k in 0..w.len { if lower_b(w[k]) != list[start + k] { ok = false; break; } } if ok { return true; } } start = i + 1; } i++; } return false; }
fn all_digits_slice(s: const u8[:]) -> bool { if s.len == 0 { return false; } for b in s { if !is_digit(b) { return false; } } return true; }
fn trim_entity(out: u8[>..]&) { var st: i64 = 0; var en = out.len; let lead = "a an the this that these those its their his her our your my in on at by for from with and but or nor so yet while when where after before during since as of to into over under about across amid via per than then also today yesterday recently now according reportedly officials sources data report reports";
let trail = "has have had having will would shall should can could may might must is are was were be been being to also recently today yesterday announced announces said says reports reported confirmed confirms according";
while true { while st < en && (is_ws_byte(out[st]) || is_entity_punct(out[st])) { st++; } var we = st; while we < en && !is_ws_byte(out[we]) { we++; }
if we <= st || we >= en { break; } let w = out[st..we]; if !list_has_word_ci(w, lead) && !all_digits_slice(w) { break; } st = we; }
while true { while en > st && (is_ws_byte(out[en - 1]) || is_entity_punct(out[en - 1])) { en--; } var ws = en; while ws > st && !is_ws_byte(out[ws - 1]) { ws--; }
if ws >= en || ws == st { break; } let w = out[ws..en]; if !list_has_word_ci(w, trail) { break; } en = ws; }
while st < en && (is_ws_byte(out[st]) || is_entity_punct(out[st])) { st++; } while en > st && (is_ws_byte(out[en - 1]) || is_entity_punct(out[en - 1])) { en--; }
if st == 0 && en == out.len { return; } var tmp: u8[>..] = []; for k in st..en { tmp.push(out[k]); } out.clear(); for b in tmp { out.push(b); } }
fn entity_bad(s: const u8[:]) -> bool { if s.len < 2 || s.len > 80 { return true; } let bad = "it they them he she we you i this that these those company companies firm firms startup startups business businesses report reports news article source sources page site website update updates announcement deal today yesterday recently here there what which who a an the"; var i: i64 = 0;
while i <= s.len { if i == s.len || is_ws_byte(s[i]) { if i > 0 { var st = i - 1; while st > 0 && !is_ws_byte(s[st - 1]) { st--; } if list_has_word_ci(s[st..i], bad) { return true; } } } i++; } return false; }
fn entity_before(s: const u8[:], end: i64, out: u8[>..]&) -> bool { out.clear(); var e = end; while e > 0 && is_ws_byte(s[e - 1]) { e--; } if e <= 0 { return false; } var i = e; var words: i64 = 0; var inw = false;
while i > 0 { let b = s[i - 1]; if b == ',' || b == ';' || b == ':' || b == '(' || b == ')' || b == '[' || b == ']' || b == '{' || b == '}' || b == '"' || b == '\n' { break; }
if is_ws_byte(b) { if inw { words++; inw = false; if words >= 5 { break; } } } else { inw = true; } i--; }
var st = i; while st < e && is_ws_byte(s[st]) { st++; } for k in st..e { out.push(s[k]); } trim_entity(out); return out.len > 0 && !entity_bad(out); }
fn entity_boundary_word(w: const u8[:]) -> bool { let list = "for in on at by with from to after before as and or but which that who when while amid via using including according says said reports reported announced acquires partnered invested released founded launched born located headquartered based"; return list_has_word_ci(w, list); }
fn entity_after(s: const u8[:], start: i64, out: u8[>..]&) -> bool { out.clear(); var i = start; while i < s.len && is_ws_byte(s[i]) { i++; } let st = i; var words: i64 = 0; var inw = false;
while i < s.len { let b = s[i]; if b == ',' || b == ';' || b == ':' || b == '(' || b == ')' || b == '[' || b == ']' || b == '{' || b == '}' || b == '"' || b == '\n' { break; }
if is_ws_byte(b) { if inw { words++; inw = false; if words >= 5 { break; } var j = i; while j < s.len && is_ws_byte(s[j]) { j++; } var we = j; while we < s.len && !is_ws_byte(s[we]) && !is_entity_punct(s[we]) { we++; }
if we > j && entity_boundary_word(s[j..we]) { break; } i = j; continue; } i++; continue; } inw = true; i++; }
var en = i; while en > st && is_ws_byte(s[en - 1]) { en--; } for k in st..en { out.push(s[k]); } trim_entity(out); return out.len > 0 && !entity_bad(out); }
fn is_sentence_end(b: u8) -> bool { return b == '.' || b == '!' || b == '?' || b == ';' || b == '\n'; }
fn sentence_abbrev(w: const u8[:]) -> bool { let list = "mr mrs ms dr prof st"; return list_has_word_ci(w, list); }
fn sentence_break_at(text: const u8[:], i: i64) -> bool { let b = text[i]; if b == '!' || b == '?' || b == ';' || b == '\n' { return true; } if b != '.' { return false; }
var j = i + 1; while j < text.len && (text[j] == ' ' || text[j] == '\t') { j++; } if j < text.len && text[j] >= 'a' && text[j] <= 'z' { return false; }
var we = i; while we > 0 && !is_ws_byte(text[we - 1]) && !is_entity_punct(text[we - 1]) { we--; } if we < i && sentence_abbrev(text[we..i]) { return false; } return true; }
fn sentence_bounds(text: const u8[:], pos: i64, cue_len: i64) -> i64, i64 { var st = pos; while st > 0 && !sentence_break_at(text, st - 1) { st--; } var en = pos + cue_len; while en < text.len && !sentence_break_at(text, en) { en++; }
if en < text.len && text[en] != '\n' { en++; } while st < en && is_ws_byte(text[st]) { st++; } while en > st && is_ws_byte(text[en - 1]) { en--; } return st, en; }
fn quote_from_bounds(text: const u8[:], qs: i64, qe: i64, pos: i64, out: u8[>..]&) { out.clear(); var st = qs; var en = qe; let cap: i64 = 240;
if en - st > cap { var half: i64 = 80; st = if pos > half { pos - half } else { qs }; if st < qs { st = qs; } en = st + cap; if en > qe { en = qe; st = if en > cap { en - cap } else { qs }; } while en > st && (text[en] & 0xC0) == 0x80 { en--; } while st < en && (text[st] & 0xC0) == 0x80 { st++; } }
while st < en && is_ws_byte(text[st]) { st++; } while en > st && is_ws_byte(text[en - 1]) { en--; } for k in st..en { out.push(text[k]); } }
fn cue_word_at(s: const u8[:], a: i64, b: i64, lit: const u8[:]) -> bool { if b - a != lit.len { return false; } for k in 0..lit.len { if lower_b(s[a + k]) != lit[k] { return false; } } return true; }
fn cue_prev_is_passive(s: const u8[:], at: i64) -> bool { var e = at; while e > 0 && is_ws_byte(s[e - 1]) { e--; } var a = e; while a > 0 && !is_ws_byte(s[a - 1]) && !is_entity_punct(s[a - 1]) { a--; } if a == e { return false; }
return cue_word_at(s, a, e, "was") || cue_word_at(s, a, e, "were") || cue_word_at(s, a, e, "is") || cue_word_at(s, a, e, "are") || cue_word_at(s, a, e, "been") || cue_word_at(s, a, e, "being") || cue_word_at(s, a, e, "be") || cue_word_at(s, a, e, "got"); }
fn cue_next_is_by(s: const u8[:], at: i64) -> bool { var i = at; while i < s.len && is_ws_byte(s[i]) { i++; } if i + 2 > s.len { return false; } if lower_b(s[i]) != 'b' || lower_b(s[i + 1]) != 'y' { return false; } if i + 2 == s.len { return true; } return is_ws_byte(s[i + 2]) || is_entity_punct(s[i + 2]); }
fn graph_try_cue(g: Graph&, text: const u8[:], cue: const u8[:], pred: const u8[:], reverse: bool, url: const u8[:], host: const u8[:], backend: const u8[:], family: const u8[:], query: const u8[:], origin: const u8[:], pub_year: i32, now: i64, emitted: i64&) { if cue.len == 0 { return; } var pos: i64 = 0;
while emitted < 6 && g.added < GRAPH_MAX_QUERY_EVENTS { let p = find_ci(text, cue, pos); if p < 0 { break; } pos = p + cue.len; let qs, qe = sentence_bounds(text, p, cue.len); if qe - qs < cue.len || p < qs || p + cue.len > qe { continue; }
var sent: u8[>..] = []; for k in qs..qe { sent.push(text[k]); } let rel = p - qs; if !reverse { if graph_cue_passive_pred(pred) && (cue_prev_is_passive(sent, rel) || cue_next_is_by(sent, rel + cue.len)) { continue; } }
var subj: u8[>..] = []; var obj: u8[>..] = []; var ok = false;
if !reverse { if entity_before(sent, rel, subj) && entity_after(sent, rel + cue.len, obj) { ok = true; } }
else { if entity_after(sent, rel + cue.len, subj) && entity_before(sent, rel, obj) { ok = true; } }
if !ok { continue; } var quote: u8[>..] = []; quote_from_bounds(text, qs, qe, p, quote); if quote.len == 0 { continue; }
if graph_add_event(g, 0, subj, pred, obj, quote, url, host, backend, family, query, origin, pub_year, now, 0) { emitted++; } } }
fn graph_extract_text(g: Graph&, text: const u8[:], url: const u8[:], host: const u8[:], backend: const u8[:], family: const u8[:], query: const u8[:], origin: const u8[:], pub_year: i32, now: i64) { if text.len < 8 { return; } var t: u8[>..] = []; t.push(' '); for b in text { t.push(b); } t.push(' '); var emitted: i64 = 0;
graph_try_cue(g, t, " was acquired by ", "acquired", true, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " acquired by ", "acquired", true, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " was bought by ", "acquired", true, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " bought by ", "acquired", true, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " acquired ", "acquired", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " acquires ", "acquired", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " bought ", "acquired", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " buys ", "acquired", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " was founded by ", "founded", true, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " was co-founded by ", "founded", true, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " founded by ", "founded", true, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " co-founded by ", "founded", true, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " founded ", "founded", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " co-founded ", "founded", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " cofounded ", "founded", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " works at ", "works_at", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " works for ", "works_at", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " joined ", "works_at", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " ceo of ", "ceo_of", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " appointed ceo of ", "ceo_of", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " invested in ", "invested_in", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " invests in ", "invested_in", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " partnered with ", "partnered_with", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " partners with ", "partnered_with", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " released ", "released", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " launched ", "released", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " headquartered in ", "located_in", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " based in ", "located_in", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " was born in ", "born_in", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " born in ", "born_in", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " published ", "published", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " cites ", "cites", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " developed ", "developed", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " owns ", "owns", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " operates ", "operates", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " is a member of ", "member_of", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " also known as ", "same_as", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " formerly known as ", "same_as", false, url, host, backend, family, query, origin, pub_year, now, emitted);
graph_try_cue(g, t, " also called ", "same_as", false, url, host, backend, family, query, origin, pub_year, now, emitted); graph_try_cue(g, t, " aka ", "same_as", false, url, host, backend, family, query, origin, pub_year, now, emitted); }
// output: JSON and JSONL contracts
fn retry_backoff_ms(code: i32, attempt: i64) -> i64 { var d: i64 = 100; if code == E_RATE { d = 250; } else if code == E_CAPTCHA || code == E_BLOCKED { d = 150; } else if code == E_TIMEOUT { d = 80; }
d = d * attempt; if d > 600 { d = 600; } return d; }
fn run_with_retries(ctx: Work&, backend: i32) -> i32 { if backend == 0 && ctx.searx_url.len == 0 { return run_searxng(ctx, 1); } var last = E_UNAVAILABLE; let max_attempts = ctx.retries + 1; var attempt: i64 = 1;
while attempt <= max_attempts { if attempt > 1 && remaining_ms(ctx) < 250 { break; } var code = E_UNAVAILABLE; var solve_retries = 0;
while true { let solved_before = ctx.captcha_solved; if backend == 0 { code = run_searxng(ctx, attempt as i32); } else if backend == 1 { code = run_ddg_html(ctx, attempt as i32); }
else if backend == 2 { code = run_ddg_lite(ctx, attempt as i32); } else if backend == 4 { code = run_youtube(ctx, attempt as i32); } else if backend == 5 { code = run_mwmbl(ctx, attempt as i32); } else { code = run_wikipedia(ctx, attempt as i32); }
if ctx.captcha_solved > solved_before && solve_retries < 2 && remaining_ms(ctx) > 250 { solve_retries++; continue; } break; }
if code == 0 { health_clear(ctx, backend); return 0; } last = code; if code == E_NO_RESULTS || code == E_TIMEOUT { break; } attempt++; if attempt <= max_attempts {
let delay = retry_backoff_ms(code, attempt - 1); if remaining_ms(ctx) > delay + 130 { sleep_ms(delay); } else { break; } } }
if last != E_NO_RESULTS { health_record_failure(ctx, backend, last); } return last; }
fn mode_name(m: i32) -> const u8[:] { if m == 1 { return "primary"; } if m == 2 { return "recent"; } return "balanced"; }
fn freshness_name(f: i32) -> const u8[:] { if f == 1 { return "day"; } if f == 2 { return "week"; } if f == 3 { return "month"; } if f == 4 { return "year"; } return "any"; }
fn conf_label(l: i32) -> const u8[:] { if l == 2 { return "high"; } if l == 1 { return "medium"; } return "low"; }
fn ev_same_label(ctx: Work&, ei: i64, ej: i64, kind: i32) -> bool { let a = ctx.ev[ei]; let b = ctx.ev[ej]; if a.cluster != b.cluster { return false; } if kind == 2 { return a.backend == b.backend; }
let ao = if kind == 0 { a.engine_o } else { a.fam_o }; let al = if kind == 0 { a.engine_l } else { a.fam_l }; let bo = if kind == 0 { b.engine_o } else { b.fam_o }; let bl = if kind == 0 { b.engine_l } else { b.fam_l };
return blob_eq(ctx, ao, al, bo, bl); }
fn ev_first_label(ctx: Work&, ei: i64, ci: i32, kind: i32) -> bool { if ctx.ev[ei].cluster != ci { return false; } for ej in 0..ei { if ctx.ev[ej].cluster == ci && ev_same_label(ctx, ei, ej, kind) { return false; } } return true; }
fn append_ev_label_plain(out: u8[>..]&, ctx: Work&, ei: i64, kind: i32) { if kind == 2 { let bn = backend_name(ctx.ev[ei].backend); for b in bn { out.push(b); } return; }
let o = if kind == 0 { ctx.ev[ei].engine_o } else { ctx.ev[ei].fam_o }; let l = if kind == 0 { ctx.ev[ei].engine_l } else { ctx.ev[ei].fam_l }; for k in 0..l { out.push(ctx.blob[o + k]); } }
fn append_ev_label_json(out: u8[>..]&, ctx: Work&, ei: i64, kind: i32) { if kind == 2 { json_str(out, backend_name(ctx.ev[ei].backend)); return; } let o = if kind == 0 { ctx.ev[ei].engine_o } else { ctx.ev[ei].fam_o };
let l = if kind == 0 { ctx.ev[ei].engine_l } else { ctx.ev[ei].fam_l }; json_str(out, ctx.blob[o..o + l]); }
fn append_cluster_join(out: u8[>..]&, ctx: Work&, ci: i32, kind: i32) { var first = true; for ei in 0..ctx.ev.len { if ev_first_label(ctx, ei, ci, kind) { if !first { out.append(", "); } append_ev_label_plain(out, ctx, ei, kind); first = false; } } }
fn append_cluster_labels_array(out: u8[>..]&, ctx: Work&, ci: i32, kind: i32) { out.push('['); var first = true;
for ei in 0..ctx.ev.len { if ev_first_label(ctx, ei, ci, kind) { if !first { out.push(','); } append_ev_label_json(out, ctx, ei, kind); first = false; } } out.push(']'); }
fn append_terms_query_array(out: u8[>..]&, ctx: Work&) { out.push('['); for ti in 0..ctx.terms.len { if ti > 0 { out.push(','); } let t = ctx.terms[ti]; json_str(out, ctx.qbuf[t.off..t.off + t.len]); } out.push(']'); }
fn append_missing_terms(out: u8[>..]&, ctx: Work&, ci: i64) { out.push('['); var first = true; let mask = ctx.clusters[ci].matched_mask;
for ti in 0..ctx.terms.len { if ((mask >> (ti as u64)) & 1) == 0 { if !first { out.push(','); } let t = ctx.terms[ti]; json_str(out, ctx.qbuf[t.off..t.off + t.len]); first = false; } } out.push(']'); }
fn append_query_obj(out: u8[>..]&, ctx: Work&) { out.append("{\"text\":"); json_str(out, ctx.qtext); out.append(",\"domain\":"); if ctx.domain.len == 0 { out.append("null"); } else { json_str(out, ctx.domain); }
out.append(",\"top\":"); format_int(out, ctx.top); out.append(",\"freshness\":"); json_str(out, freshness_name(ctx.freshness)); out.append(",\"mode\":"); json_str(out, mode_name(ctx.mode));
out.append(",\"backends\":"); json_str(out, if ctx.backend_sel.len == 0 { "auto" } else { ctx.backend_sel }); out.append(",\"analyzed_terms\":"); append_terms_query_array(out, ctx); out.append(",\"retries\":"); format_int(out, ctx.retries);
out.append(",\"max_time_ms\":"); format_int(out, ctx.max_ms); out.push('}'); }
fn append_result_fields(out: u8[>..]&, ctx: Work&, ci: i64, rank: i64) { let c = ctx.clusters[ci]; out.append("\"rank\":"); format_int(out, rank); out.append(",\"title\":"); json_str(out, ctx.blob[c.title_o..c.title_o + c.title_l]);
out.append(",\"url\":"); json_str(out, ctx.blob[c.url_o..c.url_o + c.url_l]); out.append(",\"snippet\":"); json_str(out, ctx.blob[c.snip_o..c.snip_o + c.snip_l]); var joined: u8[>..] = []; append_cluster_join(joined, ctx, ci as i32, 0);
out.append(",\"engine\":"); json_str(out, joined); out.append(",\"engines\":"); append_cluster_labels_array(out, ctx, ci as i32, 0); out.append(",\"backends\":"); append_cluster_labels_array(out, ctx, ci as i32, 2);
out.append(",\"source_families\":"); append_cluster_labels_array(out, ctx, ci as i32, 1); out.append(",\"score\":"); json_num(out, c.score, 4); out.append(",\"confidence\":"); json_num(out, c.confidence, 4); out.append(",\"confidence_raw\":"); json_num(out, c.conf_raw, 4);
out.append(",\"confidence_label\":"); json_str(out, conf_label(c.label)); out.append(",\"corroborated\":"); out.append(if c.n_fam >= 2 { "true" } else { "false" }); out.append(",\"coverage\":"); json_num(out, c.coverage, 4);
out.append(",\"grounding\":"); json_num(out, c.grounding, 4); out.append(",\"missing_terms\":"); append_missing_terms(out, ctx, ci); out.append(",\"published_year\":");
if c.pub_year > 0 { format_int(out, c.pub_year as i64); } else { out.append("null"); } out.append(",\"provenance\":{\"canonical_url\":\"https://"); for k in 0..c.canon_l { out.push(ctx.blob[c.canon_o + k]); }
out.append("\",\"host\":"); json_str(out, ctx.blob[c.host_o..c.host_o + c.host_l]); out.append(",\"publisher\":"); json_str(out, ctx.blob[c.host_o..c.host_o + c.host_l]); out.append(",\"backend_count\":"); format_int(out, c.n_back as i64);
out.append(",\"family_count\":"); format_int(out, c.n_fam as i64); out.append(",\"evidence\":["); var first = true; for ei in 0..ctx.ev.len { if ctx.ev[ei].cluster != (ci as i32) { continue; } if !first { out.push(','); }
out.append("{\"backend\":"); append_ev_label_json(out, ctx, ei, 2); out.append(",\"engine\":"); append_ev_label_json(out, ctx, ei, 0); out.append(",\"family\":"); append_ev_label_json(out, ctx, ei, 1);
out.append(",\"rank\":"); format_int(out, ctx.ev[ei].rank as i64); out.push('}'); first = false; } out.push(']'); out.push('}'); append_page_field(out, ctx, ci as i32); out.append(",\"components\":{\"rank_signal\":"); json_num(out, c.rank_sig, 4);
out.append(",\"coverage\":"); json_num(out, c.coverage, 4); out.append(",\"title_coverage\":"); json_num(out, c.title_coverage, 4); out.append(",\"corroboration\":"); json_num(out, c.corr, 4);
out.append(",\"freshness\":"); json_num(out, c.fresh, 4); out.append(",\"freshness_known\":"); out.append(if c.fresh_known { "true" } else { "false" }); out.append(",\"source_prior\":"); json_num(out, c.sprior, 4);
out.append(",\"anchor_missing\":"); out.append(if c.anchor_missing { "true" } else { "false" }); out.append(",\"confidence_raw\":"); json_num(out, c.conf_raw, 4); out.push('}'); }
fn backend_has_raw(ctx: Work&, b: i32) -> bool { for ri in 0..ctx.raw.len { if ctx.raw[ri].backend == b { return true; } } return false; }
fn backend_has_error(ctx: Work&, b: i32) -> bool { for hi in 0..ctx.hops.len { let h = ctx.hops[hi]; if h.backend == b && h.outcome == 1 && h.err != E_OK { return true; } } return false; }
fn append_backends_used(out: u8[>..]&, ctx: Work&) { out.push('['); var first = true; for bi in 0..7 { let b = bi as i32; if b == 3 { continue; } if backend_has_raw(ctx, b) { if !first { out.push(','); } json_str(out, backend_name(b)); first = false; } } out.push(']'); }
fn append_backends_failed(out: u8[>..]&, ctx: Work&) { out.push('['); var first = true;
for bi in 0..7 { let b = bi as i32; if b == 3 { continue; } if backend_has_error(ctx, b) && !backend_has_raw(ctx, b) { if !first { out.push(','); } json_str(out, backend_name(b)); first = false; } } out.push(']'); }
fn append_triangulation(out: u8[>..]&, ctx: Work&) { var corr: i64 = 0; var multi: i64 = 0; var confsum: f64 = 0.0;
for si in 0..ctx.selected.len { let c = ctx.clusters[ctx.selected[si] as i64]; if c.n_fam >= 2 { corr++; } if c.n_back >= 2 { multi++; } confsum += c.confidence; }
let mean = if ctx.selected.len > 0 { confsum / (ctx.selected.len as f64) } else { 0.0 }; out.append("{\"candidate_evidence\":"); format_int(out, ctx.raw.len); out.append(",\"cluster_count\":"); format_int(out, ctx.clusters.len);
out.append(",\"returned\":"); format_int(out, ctx.selected.len); out.append(",\"corroborated_results\":"); format_int(out, corr); out.append(",\"multi_backend_results\":"); format_int(out, multi);
out.append(",\"mean_confidence\":"); json_num(out, mean, 4); out.append(",\"backends_used\":"); append_backends_used(out, ctx); out.append(",\"backends_failed\":"); append_backends_failed(out, ctx);
out.append(",\"diversity_skipped\":"); format_int(out, ctx.diversity_skipped); out.push('}'); }
fn append_hops(out: u8[>..]&, ctx: Work&) { out.push('['); for hi in 0..ctx.hops.len { if hi > 0 { out.push(','); } let h = ctx.hops[hi]; out.append("{\"backend\":"); json_str(out, backend_name(h.backend));
out.append(",\"attempt\":"); format_int(out, h.attempt as i64); out.append(",\"stage\":"); json_str(out, stage_name(h.stage)); out.append(",\"status\":"); format_int(out, h.status as i64);
out.append(",\"outcome\":"); json_str(out, outcome_name(h.outcome)); out.append(",\"error\":"); if h.err == E_OK { out.append("null"); } else { json_str(out, err_name(h.err)); }
out.append(",\"results\":"); format_int(out, h.results as i64); out.append(",\"elapsed_ms\":"); json_num(out, h.elapsed_ms, 1); out.append(",\"url\":"); json_str(out, ctx.blob[h.url_o..h.url_o + h.url_l]);
out.append(",\"message\":"); json_str(out, ctx.blob[h.msg_o..h.msg_o + h.msg_l]); out.push('}'); } out.push(']'); }
fn append_stats(out: u8[>..]&, ctx: Work&) { let elapsed = ((clock_ns() - ctx.t0) as f64) / 1000000.0; out.append("{\"elapsed_ms\":"); json_num(out, elapsed, 2); out.append(",\"max_time_ms\":"); format_int(out, ctx.max_ms);
out.append(",\"returned\":"); format_int(out, ctx.selected.len); out.append(",\"candidate_evidence\":"); format_int(out, ctx.raw.len); out.append(",\"cached\":false"); out.append(",\"cache_ttl\":"); format_int(out, ctx.cache_ttl); out.append(",\"extract_requested\":"); format_int(out, ctx.extract_n); var pok: i64 = 0; var pbad: i64 = 0; for pi in 0..ctx.pages.len { if ctx.pages[pi].ok { pok++; } else { pbad++; } } out.append(",\"pages_ok\":"); format_int(out, pok); out.append(",\"pages_failed\":"); format_int(out, pbad); var tinfo: u8[>..] = []; triweb_net_info(tinfo); out.append(",\"transport\":"); json_str(out, tinfo); if ctx.tls_profile.len == 0 { out.append(",\"tls_profile\":\"auto\""); } else { out.append(",\"tls_profile\":"); json_str(out, ctx.tls_profile); } out.append(",\"captcha_mode\":"); json_str(out, captcha_mode_name(ctx.captcha_mode)); out.append(",\"captcha_solved\":"); format_int(out, ctx.captcha_solved); out.append(",\"captcha_timeout_ms\":"); format_int(out, ctx.captcha_timeout); out.push('}'); }
fn error_priority(e: i32) -> i32 { if e == E_CAPTCHA { return 6; } if e == E_RATE { return 5; } if e == E_BLOCKED { return 4; } if e == E_TIMEOUT { return 3; } if e == E_UNAVAILABLE { return 2; } if e == E_NO_RESULTS { return 1; } return 0; }
fn aggregate_error(ctx: Work&) -> i32 { var best = E_UNAVAILABLE; var bestp = 0; for hi in 0..ctx.hops.len { let h = ctx.hops[hi]; if h.outcome != 2 && h.err != E_OK { let p = error_priority(h.err); if p > bestp { bestp = p; best = h.err; } } }
if bestp == 0 { for hi in 0..ctx.hops.len { let h = ctx.hops[hi]; if h.outcome == 2 && h.err != E_OK { let p = error_priority(h.err); if p > bestp { bestp = p; best = h.err; } } } } return best; }
fn append_error_obj(out: u8[>..]&, code: i32) { out.append("{\"code\":"); json_str(out, err_name(code)); out.append(",\"message\":");
if code == E_NO_RESULTS { json_str(out, "selected backends returned no results; see hops for per-backend outcomes"); }
else { var m: u8[>..] = []; m.append("all selected backends failed or were unavailable; resolved error "); for b in err_name(code) { m.push(b); } json_str(out, m); } out.append(",\"retryable\":");
out.append(if code == E_NO_RESULTS || code == E_BLOCKED { "false" } else { "true" }); out.push('}'); }
fn write_json_output(ctx: Work&, ok: bool, code: i32) { var out: u8[>..] = []; out.append("{\"schema\":\"triweb.result.v1\",\"ok\":"); out.append(if ok { "true" } else { "false" });
if !ok { out.append(",\"error\":"); append_error_obj(out, code); } out.append(",\"query\":"); append_query_obj(out, ctx); out.append(",\"results\":[");
if ok { for si in 0..ctx.selected.len { if si > 0 { out.push(','); } out.push('{'); append_result_fields(out, ctx, ctx.selected[si] as i64, si + 1); out.push('}'); } } out.append("],\"triangulation\":"); append_triangulation(out, ctx);
out.append(",\"hops\":"); append_hops(out, ctx); out.append(",\"stats\":"); append_stats(out, ctx); if ctx.graph_summary.len > 0 { out.append(",\"graph\":"); for b in ctx.graph_summary { out.push(b); } } out.append("}\n"); if ok { cache_store(ctx, out); } write_stdout(out); }
fn write_jsonl_output(ctx: Work&, ok: bool, code: i32) { var out: u8[>..] = []; out.append("{\"type\":\"meta\",\"schema\":\"triweb.result.v1\",\"ok\":"); out.append(if ok { "true" } else { "false" });
if !ok { out.append(",\"error\":"); append_error_obj(out, code); } out.append(",\"query\":"); append_query_obj(out, ctx); out.append(",\"triangulation\":"); append_triangulation(out, ctx); out.append(",\"hops\":"); append_hops(out, ctx);
out.append(",\"stats\":"); append_stats(out, ctx); if ctx.graph_summary.len > 0 { out.append(",\"graph\":"); for b in ctx.graph_summary { out.push(b); } } out.append("}\n");
if ok { for si in 0..ctx.selected.len { out.append("{\"type\":\"result\",\"schema\":\"triweb.result.v1\","); append_result_fields(out, ctx, ctx.selected[si] as i64, si + 1); out.append("}\n"); } } write_stdout(out); }
// CLI
fn write_output(ctx: Work&, ok: bool, code: i32) { if ctx.jsonl { write_jsonl_output(ctx, ok, code); } else { write_json_output(ctx, ok, code); } }
fn write_help() { print("triweb - keyless, provenance-aware, triangulated web search (Goose)"); print(""); print("Usage:"); print("  triweb query <query words...> [options]"); print("  triweb query --query \"<query>\" [options]");
print("  triweb version"); print(""); print("Options:"); print("  --top N                 results to return, 1..25 (default 8)"); print("  --domain D              restrict results to D and its subdomains");
print("  --freshness any|day|week|month|year   freshness hint (default any)"); print("  --mode balanced|primary|recent        scoring weights (default balanced)"); print("  --backends auto|all|searxng,ddg_html,ddg_lite,youtube,mwmbl,wikipedia");
print("                          auto = cascade SearXNG -> YouTube (for youtube.com only) -> DDG HTML -> DDG Lite -> Mwmbl -> Wikipedia (default);"); print("                          all / explicit list = merge evidence from listed backends");
print("  --searxng-url URL       SearXNG base URL (else SEARXNG_URL, then companion url file)"); print("  --retries N             extra attempts per backend on retryable errors, 0..3 (default 1)");
print("  env TRIWEB_PROXY=http://host:port   optional HTTP(S)/SOCKS proxy for transport"); print("  --tls-profile P         TLS/HTTP2 fingerprint: auto, off, chrome, safari, firefox, or a libcurl-impersonate target (default auto; env TRIWEB_TLS_PROFILE)"); print("                          optional libcurl-impersonate is loaded from TRIWEB_IMPERSONATE_LIB/DIR, ~/.local/share/triweb/tls or system paths; TRIWEB_IMPERSONATE=0 disables it"); print("  --max-time MS           wall-clock budget, 100..5000 (default 5000, hard cap 5000)"); print("  --captcha off|auto|http automatic CAPTCHA/challenge solving via optional local helper (default auto; env TRIWEB_CAPTCHA)"); print("  --captcha-timeout MS    max time for one CAPTCHA helper solve, 100..60000 (default 12000; env TRIWEB_CAPTCHA_TIMEOUT)");
print("  --format json|jsonl     output format (default json); --jsonl is an alias"); print("  --extract N             fetch/extract readable text for top N results, 0..25 (default 0)"); print("  --cache-ttl SECONDS     persistent JSON search cache TTL, 0..86400 (default 300; 0 disables)"); print("  --no-cache              disable cache read/write for this call; --refresh-cache bypasses reads"); print("  --cache-dir DIR         cache directory (default TRIWEB_CACHE_DIR or ~/.cache/triweb)"); print("  --                      end of options; remaining arguments are query words"); print("");
print("  --graph on|off          ingest query evidence into the local headless evidence graph (default off; env TRIWEB_GRAPH)"); print("  --graph-space NAME      graph space to read/write, 1..32 safe chars (default default; env TRIWEB_GRAPH_SPACE)"); print(""); print("Headless graph connections (triweb.graph.v1, local JSONL, no daemon/browser/DB):"); print("  triweb graph stats [--graph-space NAME] [--cache-dir DIR]"); print("  triweb graph entities [--limit N]"); print("  triweb graph expand ENTITY [--depth 1..3] [--relations r1,r2] [--evidence] [--limit N]"); print("  triweb graph path FROM TO [--max-hops 1..5] [--relations r1,r2] [--evidence]"); print("  triweb graph explain EDGE_ID"); print("  triweb graph contradictions [--evidence]"); print("  triweb graph diff [--since EPOCH|YYYY-MM-DD] [--limit N] [--evidence]"); print("  triweb graph connect FROM TO [--max-hops N] [--budget-ms MS] [--backends ...] [--extract N] [--evidence]"); print("  triweb graph export [--format jsonl|json|mermaid]"); print("  triweb graph forget"); print("  Graph state lives under <cache-dir>/graph/<space>/events.jsonl with locked appends, dedup and compact caps."); print("  Every edge stores an exact source quote/URL/host, backend/origin, query, timestamps and pub year; no LLM-generated edges."); print("  Query --graph on bypasses the response cache so fresh evidence can be ingested/mined per call."); print(""); print("Exit: 0 when ok=true, 2 on error. Errors are typed JSON on stdout."); }
fn emit_usage(msg: const u8[:]) { var out: u8[>..] = []; out.append("{\"schema\":\"triweb.result.v1\",\"ok\":false,\"error\":{\"code\":\"USAGE\",\"message\":"); json_str(out, msg); out.append("},\"results\":[]}\n"); write_stdout(out); exit(2); }
fn set_str(dst: u8[>..]&, src: const u8[:]) { dst.clear(); for b in src { dst.push(b); } }
fn copy_trim(dst: u8[>..]&, src: const u8[:]) { var st = 0; var en = src.len; while st < en && is_ws_byte(src[st]) { st++; } while en > st && is_ws_byte(src[en - 1]) { en--; } dst.clear(); for k in st..en { dst.push(src[k]); } }
fn youtube_domain(ctx: Work&) -> bool { return eq_lit(ctx.domain, "youtube.com") || eq_lit(ctx.domain, "www.youtube.com") || eq_lit(ctx.domain, "m.youtube.com"); }
fn parse_backends(ctx: Work&) -> bool { ctx.backends.clear(); var sel: u8[>..] = []; if ctx.backend_sel.len == 0 { sel.append("auto"); ctx.backend_sel.append("auto"); } else { for b in ctx.backend_sel { sel.push(lower_b(b)); } }
if eq_lit(sel, "auto") { ctx.cascade = true; ctx.backends.push(0); if youtube_domain(ctx) { ctx.backends.push(4); } ctx.backends.push(1); ctx.backends.push(2); ctx.backends.push(5); ctx.backends.push(6); return true; }
if eq_lit(sel, "all") { ctx.cascade = false; ctx.backends.push(0); if youtube_domain(ctx) { ctx.backends.push(4); } ctx.backends.push(1); ctx.backends.push(2); ctx.backends.push(5); ctx.backends.push(6); return true; } ctx.cascade = false; var start = 0; var i = 0; while i <= sel.len { if i == sel.len || sel[i] == ',' {
var tok: u8[>..] = []; var a = start; var b = i; while a < b && is_ws_byte(sel[a]) { a++; } while b > a && is_ws_byte(sel[b - 1]) { b--; } for k in a..b { tok.push(sel[k]); } if tok.len == 0 { return false; } var id: i32 = -1;
if eq_lit(tok, "searxng") { id = 0; } else if eq_lit(tok, "ddg_html") { id = 1; } else if eq_lit(tok, "ddg_lite") { id = 2; } else if eq_lit(tok, "youtube") { id = 4; } else if eq_lit(tok, "mwmbl") { id = 5; } else if eq_lit(tok, "wikipedia") { id = 6; } else { return false; } var dup = false;
for bi in 0..ctx.backends.len { if ctx.backends[bi] == id { dup = true; } } if !dup { ctx.backends.push(id); } start = i + 1; } i++; } return ctx.backends.len > 0; }
fn load_searxng_url(ctx: Work&) { if ctx.searx_url.len > 0 { return; } var tmp: u8[>..] = []; tmp.clear(); if env("SEARXNG_URL", tmp) && tmp.len > 0 { copy_trim(ctx.searx_url, tmp); if ctx.searx_url.len > 0 { return; } } tmp.clear();
if env("TRIWEB_SEARXNG_URL", tmp) && tmp.len > 0 { copy_trim(ctx.searx_url, tmp); if ctx.searx_url.len > 0 { return; } } var home: u8[>..] = [];
if env("HOME", home) && home.len > 0 { var path: u8[>..] = []; for b in home { path.push(b); } path.append("/.local/share/triweb/searxng.url"); tmp.clear(); if read_file(path, tmp) && tmp.len > 0 { copy_trim(ctx.searx_url, tmp); } } }
fn append_query_arg(ctx: Work&, arg: const u8[:]) { if ctx.qtext.len > 0 { ctx.qtext.push(' '); } for b in arg { ctx.qtext.push(b); } }
fn tls_profile_valid(p: const u8[:]) -> bool { if p.len == 0 || p.len > 40 { return false; }
if eq_lit(p, "auto") || eq_lit(p, "off") || eq_lit(p, "none") || eq_lit(p, "system") || eq_lit(p, "chrome") || eq_lit(p, "safari") || eq_lit(p, "firefox") || eq_lit(p, "ff") { return true; }
if bytes_starts_with(p, "chrome") || bytes_starts_with(p, "edge") || bytes_starts_with(p, "safari") || bytes_starts_with(p, "ff") || bytes_starts_with(p, "firefox") {
for b in p { if !(is_alpha(b) || is_digit(b) || b == '_' || b == '-' || b == '.') { return false; } } return true; } return false; }
fn captcha_mode_from_str(v: const u8[:]) -> i32 { if eq_lit(v, "off") || eq_lit(v, "0") || eq_lit(v, "none") { return 0; } if eq_lit(v, "http") { return 2; } if eq_lit(v, "auto") || eq_lit(v, "1") || eq_lit(v, "on") { return 1; } return -1; }
// graph analysis, query integration and CLI
fn graph_days_from_civil(y: i64, m: i64, d: i64) -> i64 { var yy = y; if m <= 2 { yy--; } let era = (if yy >= 0 { yy } else { yy - 399 }) / 400; let yoe = yy - era * 400; let mp = if m > 2 { m - 3 } else { m + 9 };
let doy = (153 * mp + 2) / 5 + d - 1; let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy; return era * 146097 + doe - 719468; }
fn graph_parse_since(v: const u8[:]) -> i64 { let n, ok = parse_int(v); if ok { return n; } if v.len >= 10 && v[4] == '-' && v[7] == '-' { let y, yok = parse_int(v[0..4]); let m, mok = parse_int(v[5..7]); let d, dok = parse_int(v[8..10]); if yok && mok && dok && y >= 1970 && m >= 1 && m <= 12 && d >= 1 && d <= 31 { return graph_days_from_civil(y, m, d) * 86400; } } return -1; }
fn graph_iso_time(epoch: i64, out: u8[>..]&) { let days = epoch / 86400; var secs = epoch % 86400; if secs < 0 { secs += 86400; } let z = days + 719468; let era = (if z >= 0 { z } else { z - 146096 }) / 146097; let doe = z - era * 146097;
let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365; let y = yoe + era * 400; let doy = doe - (365 * yoe + yoe / 4 - yoe / 100); let mp = (5 * doy + 2) / 153; let d = doy - (153 * mp + 2) / 5 + 1; let m = if mp < 10 { mp + 3 } else { mp - 9 }; let yr = if m <= 2 { y + 1 } else { y };
if yr < 1000 { out.push('0'); } if yr < 100 { out.push('0'); } if yr < 10 { out.push('0'); } format_int(out, yr); out.push('-'); if m < 10 { out.push('0'); } format_int(out, m); out.push('-'); if d < 10 { out.push('0'); } format_int(out, d); out.push('T');
let hh = secs / 3600; let mm = (secs % 3600) / 60; let ss = secs % 60; if hh < 10 { out.push('0'); } format_int(out, hh); out.push(':'); if mm < 10 { out.push('0'); } format_int(out, mm); out.push(':'); if ss < 10 { out.push('0'); } format_int(out, ss); out.push('Z'); }
fn graph_key_eq_ev(g: Graph&, ao: i32, al: i32, bo: i32, bl: i32) -> bool { let a = gblob_get(g, ao, al); let b = gblob_get(g, bo, bl); return blobs_eq(g, a, b); }
fn graph_node_seen_before(g: Graph&, idx: i64, ko: i32, kl: i32) -> bool { for j in 0..idx { let e = g.events[j]; if e.kind != 0 { continue; } if graph_key_eq_ev(g, e.skey_o, e.skey_l, ko, kl) || graph_key_eq_ev(g, e.okey_o, e.okey_l, ko, kl) { return true; } } return false; }
fn graph_node_count(g: Graph&) -> i64 { var n: i64 = 0; for i in 0..g.events.len { let e = g.events[i]; if e.kind != 0 { continue; } if !graph_node_seen_before(g, i, e.skey_o, e.skey_l) { n++; } if !graph_node_seen_before(g, i, e.okey_o, e.okey_l) && !graph_key_eq_ev(g, e.skey_o, e.skey_l, e.okey_o, e.okey_l) { n++; } } return n; }
fn graph_first_edge(g: Graph&, idx: i64) -> bool { let e = g.events[idx]; for j in 0..idx { if g.events[j].kind == 0 && graph_key_eq_ev(g, g.events[j].id_o, g.events[j].id_l, e.id_o, e.id_l) { return false; } } return true; }
fn graph_edge_count(g: Graph&) -> i64 { var n: i64 = 0; for i in 0..g.events.len { if g.events[i].kind == 0 && graph_first_edge(g, i) { n++; } } return n; }
fn graph_edge_observations(g: Graph&, idx: i64) -> i64 { let e = g.events[idx]; var n: i64 = 0; for j in 0..g.events.len { if g.events[j].kind == 0 && graph_key_eq_ev(g, g.events[j].id_o, g.events[j].id_l, e.id_o, e.id_l) { n++; } } return n; }
fn graph_edge_domains(g: Graph&, idx: i64) -> i64 { let e = g.events[idx]; var n: i64 = 0; for j in 0..g.events.len { let b = g.events[j]; if b.kind != 0 || !graph_key_eq_ev(g, b.id_o, b.id_l, e.id_o, e.id_l) { continue; } var seen = false;
for k in 0..j { let c = g.events[k]; if c.kind == 0 && graph_key_eq_ev(g, c.id_o, c.id_l, b.id_o, b.id_l) && graph_key_eq_ev(g, c.host_o, c.host_l, b.host_o, b.host_l) { seen = true; break; } } if !seen { n++; } } return n; }
fn graph_corroborated(g: Graph&, idx: i64) -> bool { return graph_edge_domains(g, idx) >= 2; }
fn graph_pred_is_functional(p: const u8[:]) -> bool { return eq_lit(p, "ceo_of") || eq_lit(p, "born_in") || eq_lit(p, "located_in"); }
fn graph_cue_passive_pred(p: const u8[:]) -> bool { return eq_lit(p, "acquired") || eq_lit(p, "founded"); }
fn graph_pred_inverse_functional(p: const u8[:]) -> bool { return eq_lit(p, "ceo_of"); }
fn graph_edges_conflict(g: Graph&, i: i64, j: i64) -> bool { let a = g.events[i]; let b = g.events[j]; if graph_key_eq_ev(g, a.id_o, a.id_l, b.id_o, b.id_l) { return false; }
let ap = gblob_get(g, a.pred_o, a.pred_l); let bp = gblob_get(g, b.pred_o, b.pred_l);
if eq_lit(ap, "acquired") && eq_lit(bp, "acquired") && graph_key_eq_ev(g, a.skey_o, a.skey_l, b.okey_o, b.okey_l) && graph_key_eq_ev(g, a.okey_o, a.okey_l, b.skey_o, b.skey_l) { return true; }
if eq_lit(ap, bp) && graph_pred_is_functional(ap) && graph_key_eq_ev(g, a.skey_o, a.skey_l, b.skey_o, b.skey_l) && !graph_key_eq_ev(g, a.okey_o, a.okey_l, b.okey_o, b.okey_l) { return true; }
if eq_lit(ap, bp) && graph_pred_inverse_functional(ap) && graph_key_eq_ev(g, a.okey_o, a.okey_l, b.okey_o, b.okey_l) && !graph_key_eq_ev(g, a.skey_o, a.skey_l, b.skey_o, b.skey_l) { return true; } return false; }
fn graph_edge_contradicted(g: Graph&, idx: i64) -> bool { for j in 0..g.events.len { if g.events[j].kind != 0 || !graph_first_edge(g, j) { continue; } if graph_edges_conflict(g, idx, j) { return true; } } return false; }
fn graph_conflict_count(g: Graph&) -> i64 { var n: i64 = 0; for i in 0..g.events.len { if g.events[i].kind != 0 || !graph_first_edge(g, i) { continue; } for j in i + 1..g.events.len { if g.events[j].kind != 0 || !graph_first_edge(g, j) { continue; } if graph_edges_conflict(g, i, j) { n++; } } } return n; }
fn graph_distinct_sources(g: Graph&) -> i64 { var n: i64 = 0; for i in 0..g.events.len { let e = g.events[i]; if e.kind != 0 || e.host_l == 0 { continue; } var seen = false; for j in 0..i { let b = g.events[j]; if b.kind == 0 && graph_key_eq_ev(g, b.host_o, b.host_l, e.host_o, e.host_l) { seen = true; break; } } if !seen { n++; } } return n; }
fn graph_distinct_queries(g: Graph&) -> i64 { var n: i64 = 0; for i in 0..g.events.len { let e = g.events[i]; if e.query_l == 0 { continue; } var seen = false; for j in 0..i { let b = g.events[j]; if graph_key_eq_ev(g, b.query_o, b.query_l, e.query_o, e.query_l) { seen = true; break; } } if !seen { n++; } } return n; }
fn graph_live_events(g: Graph&, now: i64) -> i64 { var n: i64 = 0; for i in 0..g.events.len { let e = g.events[i]; if e.kind == 1 && e.expires_at > 0 && e.expires_at <= now { continue; } n++; } return n; }
fn graph_display_for_key(g: Graph&, ko: i32, kl: i32, out_o: i32&, out_l: i32&) -> bool { for i in 0..g.events.len { let e = g.events[i]; if e.kind != 0 { continue; } if graph_key_eq_ev(g, e.skey_o, e.skey_l, ko, kl) { out_o = e.subj_o; out_l = e.subj_l; return true; }
if graph_key_eq_ev(g, e.okey_o, e.okey_l, ko, kl) { out_o = e.obj_o; out_l = e.obj_l; return true; } } out_o = 0; out_l = 0; return false; }
fn graph_pred_allowed(g: Graph&, ev: GEvent, relations: const u8[:]) -> bool { if relations.len == 0 { return true; } let p = gblob_get(g, ev.pred_o, ev.pred_l); var st: i64 = 0; var i: i64 = 0;
while i <= relations.len { if i == relations.len || relations[i] == ',' { var a = st; var b = i; while a < b && is_ws_byte(relations[a]) { a++; } while b > a && is_ws_byte(relations[b - 1]) { b--; } if b > a && p.len == b - a { var ok = true; for k in 0..p.len { if lower_b(p[k]) != lower_b(relations[a + k]) { ok = false; break; } } if ok { return true; } } st = i + 1; } i++; } return false; }
fn graph_write_node_display(g: Graph&, o: i32, l: i32, out: u8[>..]&) { json_str(out, gblob_get(g, o, l)); }
fn graph_write_edge_json(g: Graph&, out: u8[>..]&, idx: i64, evidence: bool, traversal: i32) { let e = g.events[idx]; let now = time() as i64; let corr = graph_corroborated(g, idx); let contra = graph_edge_contradicted(g, idx);
out.append("{\"id\":"); json_str(out, gblob_get(g, e.id_o, e.id_l)); out.append(",\"subject\":"); json_str(out, gblob_get(g, e.subj_o, e.subj_l)); out.append(",\"predicate\":"); json_str(out, gblob_get(g, e.pred_o, e.pred_l));
out.append(",\"object\":"); json_str(out, gblob_get(g, e.obj_o, e.obj_l)); out.append(",\"quote\":"); json_str(out, gblob_get(g, e.quote_o, e.quote_l)); out.append(",\"source_url\":"); json_str(out, gblob_get(g, e.src_o, e.src_l));
out.append(",\"source_host\":"); json_str(out, gblob_get(g, e.host_o, e.host_l)); out.append(",\"source_family\":"); json_str(out, gblob_get(g, e.fam_o, e.fam_l)); out.append(",\"backend\":"); json_str(out, gblob_get(g, e.be_o, e.be_l)); out.append(",\"origin\":"); json_str(out, gblob_get(g, e.origin_o, e.origin_l)); out.append(",\"observed_at\":"); format_int(out, e.observed_at);
out.append(",\"observed_at_iso\":"); var iso: u8[>..] = []; graph_iso_time(e.observed_at, iso); json_str(out, iso); var age = (now - e.observed_at) / 86400; if age < 0 { age = 0; } out.append(",\"age_days\":"); format_int(out, age);
out.append(",\"pub_year\":"); if e.pub_year > 0 { format_int(out, e.pub_year as i64); } else { out.append("null"); }
out.append(",\"confidence\":"); json_str(out, if contra { "contested" } else if corr { "corroborated" } else { "single_source" }); out.append(",\"status\":"); json_str(out, if contra { "contradicted" } else { "supported" });
out.append(",\"freshness\":"); json_str(out, if age <= 7 { "fresh" } else if age <= 90 { "aging" } else { "stale" }); out.append(",\"observation_count\":"); format_int(out, graph_edge_observations(g, idx));
if traversal >= 0 { out.append(",\"traversal\":"); json_str(out, if traversal == 1 { "reverse" } else { "forward" }); }
if evidence { out.append(",\"evidence\":["); var first = true; for j in 0..g.events.len { let b = g.events[j]; if b.kind != 0 || !graph_key_eq_ev(g, b.id_o, b.id_l, e.id_o, e.id_l) { continue; } if !first { out.push(','); }
out.append("{\"obs\":"); json_str(out, gblob_get(g, b.obs_o, b.obs_l)); out.append(",\"source_url\":"); json_str(out, gblob_get(g, b.src_o, b.src_l)); out.append(",\"source_host\":"); json_str(out, gblob_get(g, b.host_o, b.host_l)); out.append(",\"source_family\":"); json_str(out, gblob_get(g, b.fam_o, b.fam_l)); out.append(",\"backend\":"); json_str(out, gblob_get(g, b.be_o, b.be_l)); out.append(",\"origin\":"); json_str(out, gblob_get(g, b.origin_o, b.origin_l));
out.append(",\"quote\":"); json_str(out, gblob_get(g, b.quote_o, b.quote_l)); out.append(",\"observed_at\":"); format_int(out, b.observed_at); out.push('}'); first = false; } out.push(']'); }
out.push('}'); }
fn graph_path_json(g: Graph&, from_s: const u8[:], to_s: const u8[:], max_hops: i64, relations: const u8[:], evidence: bool) -> u8[>..] { var out: u8[>..] = []; let src_key = graph_entity_key(from_s); let dst_key = graph_entity_key(to_s); if src_key.len == 0 || dst_key.len == 0 { out.append("[]"); return out; }
let src_o, src_l = gblob_put(g, src_key, 80); let dst_o, dst_l = gblob_put(g, dst_key, 80); let same = graph_key_eq_ev(g, src_o, src_l, dst_o, dst_l);
var q_o: i32[>..] = []; var q_l: i32[>..] = []; var q_depth: i64[>..] = []; var q_parent: i64[>..] = []; var q_edge: i64[>..] = []; var q_dir: i32[>..] = []; var q_do: i32[>..] = []; var q_dl: i32[>..] = [];
var v_o: i32[>..] = []; var v_l: i32[>..] = []; var sdo: i32 = 0; var sdl: i32 = 0; if !graph_display_for_key(g, src_o, src_l, sdo, sdl) { let tdo, tdl = gblob_put(g, from_s, 80); sdo = tdo; sdl = tdl; }
q_o.push(src_o); q_l.push(src_l); q_depth.push(0); q_parent.push(-1); q_edge.push(-1); q_dir.push(-1); q_do.push(sdo); q_dl.push(sdl); v_o.push(src_o); v_l.push(src_l);
var found = same; var found_idx: i64 = 0; var head: i64 = 0;
while head < q_o.len && !found { if q_depth[head] < max_hops { for ei in 0..g.events.len { let e = g.events[ei]; if e.kind != 0 || !graph_first_edge(g, ei) || !graph_pred_allowed(g, e, relations) { continue; }
var fwd = graph_key_eq_ev(g, e.skey_o, e.skey_l, q_o[head], q_l[head]); var rev = graph_key_eq_ev(g, e.okey_o, e.okey_l, q_o[head], q_l[head]); if !fwd && !rev { continue; }
var no: i32 = 0; var nl: i32 = 0; var ndo: i32 = 0; var ndl: i32 = 0; var dir: i32 = 0; if fwd { no = e.okey_o; nl = e.okey_l; ndo = e.obj_o; ndl = e.obj_l; dir = 0; } else { no = e.skey_o; nl = e.skey_l; ndo = e.subj_o; ndl = e.subj_l; dir = 1; }
var seen = false; for vi in 0..v_o.len { if graph_key_eq_ev(g, v_o[vi], v_l[vi], no, nl) { seen = true; break; } } if seen { continue; }
v_o.push(no); v_l.push(nl); q_o.push(no); q_l.push(nl); q_depth.push(q_depth[head] + 1); q_parent.push(head); q_edge.push(ei as i64); q_dir.push(dir); q_do.push(ndo); q_dl.push(ndl);
if graph_key_eq_ev(g, no, nl, dst_o, dst_l) { found = true; found_idx = q_o.len - 1; break; } } } head++; }
if !found { out.append("[]"); return out; }
var steps: i64[>..] = []; var cur = found_idx; while q_parent[cur] >= 0 { steps.push(cur); cur = q_parent[cur]; }
out.append("[{\"hop_count\":"); if same { out.append("0"); } else { format_int(out, steps.len); } out.append(",\"nodes\":[");
if same { graph_write_node_display(g, q_do[0], q_dl[0], out); } else { graph_write_node_display(g, q_do[0], q_dl[0], out); var si = steps.len - 1; while si >= 0 { out.push(','); let st = steps[si]; graph_write_node_display(g, q_do[st], q_dl[st], out); si--; } }
out.append("],\"edges\":["); var first = true; if !same { var sj = steps.len - 1; while sj >= 0 { if !first { out.push(','); } let st = steps[sj]; graph_write_edge_json(g, out, q_edge[st], evidence, q_dir[st]); first = false; sj--; } }
out.append("]}]"); return out; }
fn graph_expand_json(g: Graph&, entity: const u8[:], depth: i64, relations: const u8[:], evidence: bool, limit: i64) -> u8[>..] { var out: u8[>..] = []; let ek = graph_entity_key(entity); if ek.len == 0 { out.append("{\"entity\":\"\",\"nodes\":[],\"edges\":[],\"truncated\":false}"); return out; }
let eo, el = gblob_put(g, ek, 80); var q_o: i32[>..] = []; var q_l: i32[>..] = []; var q_depth: i64[>..] = []; var q_do: i32[>..] = []; var q_dl: i32[>..] = [];
var sdo: i32 = 0; var sdl: i32 = 0; if !graph_display_for_key(g, eo, el, sdo, sdl) { let tdo, tdl = gblob_put(g, entity, 80); sdo = tdo; sdl = tdl; }
q_o.push(eo); q_l.push(el); q_depth.push(0); q_do.push(sdo); q_dl.push(sdl); var eidx: i64[>..] = []; var truncated = false; var head: i64 = 0;
while head < q_o.len { if q_depth[head] < depth { for ei in 0..g.events.len { let e = g.events[ei]; if e.kind != 0 || !graph_first_edge(g, ei) || !graph_pred_allowed(g, e, relations) { continue; }
var fwd = graph_key_eq_ev(g, e.skey_o, e.skey_l, q_o[head], q_l[head]); var rev = graph_key_eq_ev(g, e.okey_o, e.okey_l, q_o[head], q_l[head]); if !fwd && !rev { continue; }
if eidx.len >= limit { truncated = true; break; } var already = false; for xi in 0..eidx.len { if graph_key_eq_ev(g, g.events[eidx[xi]].id_o, g.events[eidx[xi]].id_l, e.id_o, e.id_l) { already = true; break; } }
if !already { eidx.push(ei as i64); let no = if fwd { e.okey_o } else { e.skey_o }; let nl = if fwd { e.okey_l } else { e.skey_l }; let ndo = if fwd { e.obj_o } else { e.subj_o }; let ndl = if fwd { e.obj_l } else { e.subj_l };
var seen = false; for vi in 0..q_o.len { if graph_key_eq_ev(g, q_o[vi], q_l[vi], no, nl) { seen = true; break; } } if !seen { q_o.push(no); q_l.push(nl); q_depth.push(q_depth[head] + 1); q_do.push(ndo); q_dl.push(ndl); } } } } head++; }
out.append("{\"entity\":"); graph_write_node_display(g, sdo, sdl, out); out.append(",\"nodes\":["); for ni in 0..q_o.len { if ni > 0 { out.push(','); } graph_write_node_display(g, q_do[ni], q_dl[ni], out); }
out.append("],\"edges\":["); for xi in 0..eidx.len { if xi > 0 { out.push(','); } graph_write_edge_json(g, out, eidx[xi], evidence, -1); } out.append("],\"truncated\":"); out.append(if truncated { "true" } else { "false" }); out.push('}'); return out; }
fn graph_stats_json(g: Graph&, now: i64) -> u8[>..] { var out: u8[>..] = []; out.append("{\"nodes\":"); format_int(out, graph_node_count(g)); out.append(",\"edges\":"); format_int(out, graph_edge_count(g)); out.append(",\"relation_observations\":"); var ro: i64 = 0; var neg: i64 = 0; var exp: i64 = 0;
for i in 0..g.events.len { let e = g.events[i]; if e.kind == 1 { if e.expires_at > 0 && e.expires_at <= now { exp++; } else { neg++; } } else { ro++; } } format_int(out, ro); out.append(",\"corroborated_edges\":"); var ce: i64 = 0; var single: i64 = 0;
for i in 0..g.events.len { if g.events[i].kind == 0 && graph_first_edge(g, i) { if graph_corroborated(g, i) { ce++; } else { single++; } } } format_int(out, ce); out.append(",\"single_source_edges\":"); format_int(out, single); out.append(",\"contradictions\":"); format_int(out, graph_conflict_count(g));
out.append(",\"negative_evidence\":"); format_int(out, neg); out.append(",\"expired_negative_evidence\":"); format_int(out, exp); out.append(",\"sources\":"); format_int(out, graph_distinct_sources(g)); out.append(",\"queries\":"); format_int(out, graph_distinct_queries(g));
out.append(",\"total_events\":"); format_int(out, g.events.len as i64); out.append(",\"active_events\":"); format_int(out, graph_live_events(g, now)); out.append(",\"corrupt_lines\":"); format_int(out, g.corrupt); out.push('}'); return out; }
fn graph_entities_json(g: Graph&, limit: i64) -> u8[>..] { var out: u8[>..] = []; out.append("{\"entities\":["); var count: i64 = 0; var truncated = false;
for i in 0..g.events.len { let e = g.events[i]; if e.kind != 0 { continue; }
if !graph_node_seen_before(g, i, e.skey_o, e.skey_l) { if count >= limit { truncated = true; break; } if count > 0 { out.push(','); } out.append("{\"name\":"); json_str(out, gblob_get(g, e.subj_o, e.subj_l)); out.append(",\"key\":"); json_str(out, gblob_get(g, e.skey_o, e.skey_l)); out.append(",\"first_seen\":"); format_int(out, e.observed_at); out.push('}'); count++; }
if !graph_node_seen_before(g, i, e.okey_o, e.okey_l) && !graph_key_eq_ev(g, e.skey_o, e.skey_l, e.okey_o, e.okey_l) { if count >= limit { truncated = true; break; } if count > 0 { out.push(','); } out.append("{\"name\":"); json_str(out, gblob_get(g, e.obj_o, e.obj_l)); out.append(",\"key\":"); json_str(out, gblob_get(g, e.okey_o, e.okey_l)); out.append(",\"first_seen\":"); format_int(out, e.observed_at); out.push('}'); count++; } }
out.append("],\"truncated\":"); out.append(if truncated { "true" } else { "false" }); out.push('}'); return out; }
fn graph_contradictions_json(g: Graph&, evidence: bool) -> u8[>..] { var out: u8[>..] = []; out.append("{\"contradictions\":["); var first = true;
for i in 0..g.events.len { if g.events[i].kind != 0 || !graph_first_edge(g, i) { continue; } for j in i + 1..g.events.len { if g.events[j].kind != 0 || !graph_first_edge(g, j) { continue; } if !graph_edges_conflict(g, i, j) { continue; }
if !first { out.push(','); } let ap = gblob_get(g, g.events[i].pred_o, g.events[i].pred_l); let bp = gblob_get(g, g.events[j].pred_o, g.events[j].pred_l); var reason = "conflicting_claim";
if eq_lit(ap, "acquired") && eq_lit(bp, "acquired") { reason = "reverse_acquisition"; } else if eq_lit(ap, bp) { reason = "functional_relation_conflict"; }
out.append("{\"reason\":"); json_str(out, reason); out.append(",\"edge_a\":"); graph_write_edge_json(g, out, i, evidence, -1); out.append(",\"edge_b\":"); graph_write_edge_json(g, out, j, evidence, -1); out.push('}'); first = false; } }
out.append("]}"); return out; }
fn graph_diff_json(g: Graph&, since: i64, evidence: bool, limit: i64) -> u8[>..] { var out: u8[>..] = []; var total: i64 = 0; for i in 0..g.events.len { let e = g.events[i]; if e.kind == 0 && e.observed_at >= since { total++; } }
out.append("{\"since\":"); format_int(out, since); out.append(",\"since_iso\":"); var si: u8[>..] = []; graph_iso_time(since, si); json_str(out, si); out.append(",\"new_observations\":"); format_int(out, total); out.append(",\"changes\":["); var count: i64 = 0; var first = true;
for i in 0..g.events.len { let e = g.events[i]; if e.kind != 0 || e.observed_at < since { continue; } var seen = false; for j in 0..i { let b = g.events[j]; if b.kind == 0 && b.observed_at >= since && graph_key_eq_ev(g, b.id_o, b.id_l, e.id_o, e.id_l) { seen = true; break; } } if seen { continue; }
if count >= limit { break; } if !first { out.push(','); } graph_write_edge_json(g, out, i, evidence, -1); first = false; count++; }
out.append("]}"); return out; }
fn graph_export_jsonl(g: Graph&, now: i64, out: u8[>..]&) { for i in 0..g.events.len { let e = g.events[i]; if e.kind == 1 && e.expires_at > 0 && e.expires_at <= now { continue; } graph_ev_json(g, e, out); out.push('\n'); } }
fn graph_export_mermaid(g: Graph&, out: u8[>..]&) { out.append("graph LR\n"); var k_o: i32[>..] = []; var k_l: i32[>..] = []; var n_o: i32[>..] = []; var n_l: i32[>..] = [];
for i in 0..g.events.len { let e = g.events[i]; if e.kind != 0 || !graph_first_edge(g, i) { continue; } var ai: i64 = -1; var bi: i64 = -1;
for v in 0..k_o.len { if graph_key_eq_ev(g, k_o[v], k_l[v], e.skey_o, e.skey_l) { ai = v; } if graph_key_eq_ev(g, k_o[v], k_l[v], e.okey_o, e.okey_l) { bi = v; } }
if ai < 0 { ai = k_o.len; k_o.push(e.skey_o); k_l.push(e.skey_l); n_o.push(e.subj_o); n_l.push(e.subj_l); } if bi < 0 { bi = k_o.len; k_o.push(e.okey_o); k_l.push(e.okey_l); n_o.push(e.obj_o); n_l.push(e.obj_l); }
out.append("  n"); format_int(out, ai); out.append("[\""); let an = gblob_get(g, n_o[ai], n_l[ai]); for b in an { if b == '"' || b == '[' || b == ']' { out.push('\''); } else { out.push(b); } }
out.append("\"] -->|"); let p = gblob_get(g, e.pred_o, e.pred_l); for b in p { if b == '|' { out.push('/'); } else { out.push(b); } } out.append("| n"); format_int(out, bi); out.append("[\""); let bn = gblob_get(g, n_o[bi], n_l[bi]); for b in bn { if b == '"' || b == '[' || b == ']' { out.push('\''); } else { out.push(b); } } out.append("\"]\n"); } }
fn graph_cluster_backend(ctx: Work&, ci: i32) -> u8[>..] { var out: u8[>..] = []; for ei in 0..ctx.ev.len { if ctx.ev[ei].cluster == ci { let bn = backend_name(ctx.ev[ei].backend); for b in bn { out.push(b); } return out; } } return out; }
fn graph_cluster_family(ctx: Work&, ci: i32) -> u8[>..] { var out: u8[>..] = []; for ei in 0..ctx.ev.len { if ctx.ev[ei].cluster == ci { let e = ctx.ev[ei]; for k in 0..e.fam_l { out.push(ctx.blob[e.fam_o + k]); } return out; } } return out; }
fn graph_ingest_work(g: Graph&, ctx: Work&) { let before = g.events.len; g.added = 0; let now = time() as i64; let query = ctx.qtext;
for si in 0..ctx.selected.len { let ci = ctx.selected[si] as i64; let c = ctx.clusters[ci]; var url: u8[>..] = []; for k in 0..c.url_l { url.push(ctx.blob[c.url_o + k]); } var host: u8[>..] = []; for k in 0..c.host_l { host.push(ctx.blob[c.host_o + k]); }
let bk = graph_cluster_backend(ctx, ci as i32); let fm = graph_cluster_family(ctx, ci as i32);
var title_text: u8[>..] = []; for k in 0..c.title_l { title_text.push(ctx.blob[c.title_o + k]); } var snip_text: u8[>..] = []; for k in 0..c.snip_l { snip_text.push(ctx.blob[c.snip_o + k]); }
let nt = normalize_text(title_text); graph_extract_text(g, nt, url, host, bk, fm, query, "snippet", c.pub_year, now); let ns = normalize_text(snip_text); graph_extract_text(g, ns, url, host, bk, fm, query, "snippet", c.pub_year, now);
let pi = find_page(ctx, ci as i32); if pi >= 0 && ctx.pages[pi].ok { let p = ctx.pages[pi]; let pt = normalize_text(gblob_get_work(ctx, p.text_o, p.text_l)); graph_extract_text(g, pt, url, host, bk, fm, query, "page", c.pub_year, now); } }
if ctx.graph_on { graph_build_query_summary(ctx, g, before); } }
fn gblob_get_work(ctx: Work&, o: i32, l: i32) -> const u8[:] { let a = o as i64; let b = a + (l as i64); return ctx.blob[a..b]; }
fn graph_build_query_summary(ctx: Work&, g: Graph&, before: i64) { ctx.graph_summary.clear(); let now = time() as i64; let added = g.events.len - before;
ctx.graph_summary.append("{\"enabled\":true,\"space\":"); json_str(ctx.graph_summary, g.space); ctx.graph_summary.append(",\"events_added\":"); format_int(ctx.graph_summary, added); ctx.graph_summary.append(",\"nodes\":"); format_int(ctx.graph_summary, graph_node_count(g));
ctx.graph_summary.append(",\"edges\":"); format_int(ctx.graph_summary, graph_edge_count(g)); ctx.graph_summary.append(",\"new_edges\":["); var count: i64 = 0; var first = true; var last_id_o: i32 = 0; var last_id_l: i32 = 0; var have_last = false;
var st = before; if st < 0 { st = 0; } for i in st..g.events.len { let e = g.events[i]; if e.kind != 0 { continue; } var seen = false; for j in st..i { if g.events[j].kind == 0 && graph_key_eq_ev(g, g.events[j].id_o, g.events[j].id_l, e.id_o, e.id_l) { seen = true; break; } } if seen { continue; } if count >= 8 { break; }
if !first { ctx.graph_summary.push(','); } ctx.graph_summary.append("{\"id\":"); json_str(ctx.graph_summary, gblob_get(g, e.id_o, e.id_l)); ctx.graph_summary.append(",\"subject\":"); json_str(ctx.graph_summary, gblob_get(g, e.subj_o, e.subj_l)); ctx.graph_summary.append(",\"predicate\":"); json_str(ctx.graph_summary, gblob_get(g, e.pred_o, e.pred_l));
ctx.graph_summary.append(",\"object\":"); json_str(ctx.graph_summary, gblob_get(g, e.obj_o, e.obj_l)); ctx.graph_summary.append(",\"source_url\":"); json_str(ctx.graph_summary, gblob_get(g, e.src_o, e.src_l)); ctx.graph_summary.append(",\"source_family\":"); json_str(ctx.graph_summary, gblob_get(g, e.fam_o, e.fam_l)); ctx.graph_summary.append(",\"backend\":"); json_str(ctx.graph_summary, gblob_get(g, e.be_o, e.be_l)); ctx.graph_summary.append(",\"confidence\":"); json_str(ctx.graph_summary, if graph_edge_contradicted(g, i) { "contested" } else if graph_corroborated(g, i) { "corroborated" } else { "single_source" }); ctx.graph_summary.push('}'); first = false; count++; }
ctx.graph_summary.append("]}"); }
fn graph_have_negative(g: Graph&, from_s: const u8[:], to_s: const u8[:], now: i64) -> i64 { let a = graph_entity_key(from_s); let b = graph_entity_key(to_s);
for i in 0..g.events.len { let e = g.events[i]; if e.kind != 1 || e.expires_at <= now { continue; } let sk = gblob_get(g, e.skey_o, e.skey_l); let ok = gblob_get(g, e.okey_o, e.okey_l); if blobs_eq(g, sk, a) && blobs_eq(g, ok, b) { return e.expires_at; } if blobs_eq(g, sk, b) && blobs_eq(g, ok, a) { return e.expires_at; } } return 0; }
fn graph_run_connect_search(g: Graph&, ctx: Work&, from_s: const u8[:], to_s: const u8[:]) -> i32 { ctx.qtext.clear(); for b in from_s { ctx.qtext.push(b); } ctx.qtext.push(' '); for b in to_s { ctx.qtext.push(b); }
if !parse_backends(ctx) { return -1; } load_searxng_url(ctx); let safety = min(80, ctx.max_ms / 10); ctx.deadline = ctx.t0 + (ctx.max_ms - safety) * 1000000; var qcopy: u8[>..] = []; for b in ctx.qtext { qcopy.push(b); } analyze_query(ctx, qcopy);
for bi in 0..ctx.backends.len { let b = ctx.backends[bi]; if ctx.cascade { let cs = health_active_secs(ctx, b); if cs > 0 { var hm: u8[>..] = []; hm.append("recent failures; backend cooling down for "); format_int(hm, cs); hm.append(" seconds"); log_hop(ctx, b, 1, S_HEALTH, "", 0, 0, E_RATE, 0, hm, 0.0, 2); continue; } }
let code = run_with_retries(ctx, b); if ctx.cascade && code == E_OK { break; } }
if ctx.raw.len == 0 { return aggregate_error(ctx); } build_clusters(ctx); score_clusters(ctx); select_results(ctx); if ctx.extract_n > 0 { extract_pages(ctx); } graph_ingest_work(g, ctx); return 0; }
fn graph_emit_usage(msg: const u8[:]) { var out: u8[>..] = []; out.append("{\"schema\":\"triweb.graph.v1\",\"ok\":false,\"error\":{\"code\":\"USAGE\",\"message\":"); json_str(out, msg); out.append("},\"paths\":[]}\n"); write_stdout(out); exit(2); }
fn graph_emit_ok(out: u8[>..]&) { write_stdout(out); write_stdout("\n"); }
fn graph_write_fail(out: u8[>..]&, code: const u8[:], msg: const u8[:]) { out.append("{\"schema\":\"triweb.graph.v1\",\"ok\":false,\"error\":{\"code\":"); json_str(out, code); out.append(",\"message\":"); json_str(out, msg); out.append("},\"paths\":[]}"); graph_emit_ok(out); exit(2); }
fn graph_build_header(out: u8[>..]&, space: const u8[:]) { out.append("{\"schema\":\"triweb.graph.v1\",\"ok\":true,\"space\":"); json_str(out, space); }
fn graph_main(a: u8[:][>..]) { if a.len < 3 { graph_emit_usage("missing graph action; expected stats, entities, expand, path, explain, connect, contradictions, diff, forget, or export"); }
let action = a[2]; let valid = eq_lit(action, "stats") || eq_lit(action, "entities") || eq_lit(action, "expand") || eq_lit(action, "path") || eq_lit(action, "explain") || eq_lit(action, "connect") || eq_lit(action, "contradictions") || eq_lit(action, "diff") || eq_lit(action, "forget") || eq_lit(action, "export");
if !valid { graph_emit_usage("unknown graph action; expected stats, entities, expand, path, explain, connect, contradictions, diff, forget, or export"); }
let t0 = clock_ns(); var ctx = Work { .. }; ctx.t0 = t0; ctx.graph_cmd = true; ctx.graph_space.append("default"); var ev: u8[>..] = [];
if env("TRIWEB_GRAPH_SPACE", ev) && ev.len > 0 { if graph_space_valid(ev) { set_str(ctx.graph_space, ev); } else { graph_emit_usage("TRIWEB_GRAPH_SPACE expects 1..32 chars from letters, digits, dot, underscore or hyphen"); } }
ev.clear(); if env("TRIWEB_TLS_PROFILE", ev) && ev.len > 0 { if tls_profile_valid(ev) { set_str(ctx.tls_profile, ev); } }
ev.clear(); if env("TRIWEB_CAPTCHA", ev) && ev.len > 0 { let em = captcha_mode_from_str(ev); if em >= 0 { ctx.captcha_mode = em; } }
ev.clear(); if env("TRIWEB_CAPTCHA_TIMEOUT", ev) && ev.len > 0 { let tn, tok = parse_int(ev); if tok && tn >= 100 && tn <= 60000 { ctx.captcha_timeout = tn; } }
ev.clear(); if env("TRIWEB_GRAPH_NEGATIVE_TTL", ev) && ev.len > 0 { let tn, tok = parse_int(ev); if tok && tn >= 60 && tn <= 2592000 { ctx.graph_negative_ttl = tn; } }
var pos1: u8[>..] = []; var pos2: u8[>..] = []; var posn: i64 = 0; var i: i64 = 3; var endopts = false;
while i < a.len { let arg = a[i]; if !endopts && eq_lit(arg, "--") { endopts = true; i++; continue; }
if !endopts && arg.len > 1 && arg[0] == '-' { if eq_lit(arg, "--graph-space") || eq_lit(arg, "--space") { i++; if i >= a.len { graph_emit_usage("--graph-space requires a value"); } if !graph_space_valid(a[i]) { graph_emit_usage("--graph-space expects 1..32 chars from letters, digits, dot, underscore or hyphen"); } set_str(ctx.graph_space, a[i]); }
else if eq_lit(arg, "--cache-dir") { i++; if i >= a.len || a[i].len == 0 { graph_emit_usage("--cache-dir requires a non-empty path"); } set_str(ctx.cache_dir, a[i]); }
else if eq_lit(arg, "--evidence") { ctx.graph_evidence = true; }
else if eq_lit(arg, "--depth") { i++; if i >= a.len { graph_emit_usage("--depth requires 1..3"); } let n, ok = parse_int(a[i]); if !ok || n < 1 || n > 3 { graph_emit_usage("--depth expects an integer from 1 to 3"); } ctx.graph_depth = n; }
else if eq_lit(arg, "--max-hops") { i++; if i >= a.len { graph_emit_usage("--max-hops requires 1..5"); } let n, ok = parse_int(a[i]); if !ok || n < 1 || n > 5 { graph_emit_usage("--max-hops expects an integer from 1 to 5"); } ctx.graph_max_hops = n; }
else if eq_lit(arg, "--relations") { i++; if i >= a.len { graph_emit_usage("--relations requires a comma list"); } set_str(ctx.graph_relations, a[i]); }
else if eq_lit(arg, "--since") { i++; if i >= a.len { graph_emit_usage("--since requires an epoch or YYYY-MM-DD"); } let sv = graph_parse_since(a[i]); if sv < 0 { graph_emit_usage("--since expects epoch seconds or YYYY-MM-DD"); } ctx.graph_since = sv; }
else if eq_lit(arg, "--limit") { i++; if i >= a.len { graph_emit_usage("--limit requires 1..200"); } let n, ok = parse_int(a[i]); if !ok || n < 1 || n > 200 { graph_emit_usage("--limit expects an integer from 1 to 200"); } ctx.graph_limit = n; }
else if eq_lit(arg, "--format") { i++; if i >= a.len { graph_emit_usage("--format requires json, jsonl, or mermaid"); } if !eq_lit(a[i], "json") && !eq_lit(a[i], "jsonl") && !eq_lit(a[i], "mermaid") { graph_emit_usage("--format expects json, jsonl, or mermaid"); } set_str(ctx.graph_export, a[i]); }
else if eq_lit(arg, "--budget-ms") || eq_lit(arg, "--max-time") { i++; if i >= a.len { graph_emit_usage("--budget-ms requires 100..5000"); } let n, ok = parse_int(a[i]); if !ok || n < 100 || n > 5000 { graph_emit_usage("--budget-ms expects 100..5000 milliseconds"); } ctx.max_ms = n; }
else if eq_lit(arg, "--backends") { i++; if i >= a.len || a[i].len == 0 { graph_emit_usage("--backends requires a value"); } set_str(ctx.backend_sel, a[i]); }
else if eq_lit(arg, "--searxng-url") { i++; if i >= a.len || a[i].len == 0 { graph_emit_usage("--searxng-url requires a value"); } set_str(ctx.searx_url, a[i]); }
else if eq_lit(arg, "--retries") { i++; if i >= a.len { graph_emit_usage("--retries requires 0..3"); } let n, ok = parse_int(a[i]); if !ok || n < 0 || n > 3 { graph_emit_usage("--retries expects 0..3"); } ctx.retries = n; }
else if eq_lit(arg, "--extract") { i++; if i >= a.len { graph_emit_usage("--extract requires 0..25"); } let n, ok = parse_int(a[i]); if !ok || n < 0 || n > 25 { graph_emit_usage("--extract expects 0..25"); } ctx.extract_n = n; }
else if eq_lit(arg, "--no-cache") { ctx.cache_ttl = 0; }
else if eq_lit(arg, "--tls-profile") { i++; if i >= a.len || !tls_profile_valid(a[i]) { graph_emit_usage("--tls-profile expects auto, off, chrome, safari, firefox, or a target"); } set_str(ctx.tls_profile, a[i]); }
else if eq_lit(arg, "--captcha") { i++; if i >= a.len { graph_emit_usage("--captcha requires off, auto, or http"); } let cm = captcha_mode_from_str(a[i]); if cm < 0 { graph_emit_usage("--captcha expects off, auto, or http"); } ctx.captcha_mode = cm; }
else if eq_lit(arg, "--captcha-timeout") { i++; if i >= a.len { graph_emit_usage("--captcha-timeout requires milliseconds"); } let n, ok = parse_int(a[i]); if !ok || n < 100 || n > 60000 { graph_emit_usage("--captcha-timeout expects 100..60000"); } ctx.captcha_timeout = n; }
else { graph_emit_usage("unknown graph option; try 'triweb help'"); } } else { posn++; if posn == 1 { set_str(pos1, arg); } else if posn == 2 { set_str(pos2, arg); } else { graph_emit_usage("too many positional arguments for graph action"); } } i++; }
var need_pos: i64 = 0; if eq_lit(action, "expand") || eq_lit(action, "explain") { need_pos = 1; } else if eq_lit(action, "path") || eq_lit(action, "connect") { need_pos = 2; }
if posn != need_pos { var msg: u8[>..] = []; msg.append("graph "); msg.append(action); if need_pos == 0 { msg.append(" takes no positional arguments"); } else if need_pos == 1 { msg.append(" requires one entity/edge argument"); } else { msg.append(" requires FROM and TO arguments"); } graph_emit_usage(msg); }
if eq_lit(action, "connect") && ctx.backend_sel.len > 0 { if !parse_backends(ctx) { graph_emit_usage("--backends expects auto, all, or a comma list of searxng,ddg_html,ddg_lite,youtube,mwmbl,wikipedia"); } }
let now = time() as i64; graph_ensure_dirs(ctx, ctx.graph_space); var g: Graph = Graph { .. }; graph_load(g, ctx, ctx.graph_space);
if eq_lit(action, "forget") { var removed: i64 = g.events.len; if g.path.len > 0 && file_exists(g.path) { delete_file(g.path); } var out: u8[>..] = []; graph_build_header(out, ctx.graph_space); out.append(",\"action\":\"forget\",\"removed_events\":"); format_int(out, removed); out.append(",\"graph_path\":"); json_str(out, g.path); out.push('}'); graph_emit_ok(out); return; }
if eq_lit(action, "export") { var fmt = ctx.graph_export; if fmt.len == 0 { fmt.append("jsonl"); } var out: u8[>..] = []; if eq_lit(fmt, "mermaid") { graph_export_mermaid(g, out); } else if eq_lit(fmt, "jsonl") { graph_export_jsonl(g, now, out); } else {
var hdr: u8[>..] = []; graph_build_header(hdr, ctx.graph_space); hdr.append(",\"action\":\"export\",\"format\":\"json\",\"events\":"); var arr: u8[>..] = []; graph_export_jsonl(g, now, arr); hdr.append("["); var first = true; var st: i64 = 0; while st < arr.len { var en = st; while en < arr.len && arr[en] != '\n' { en++; } if en > st { if !first { hdr.push(','); } for k in st..en { hdr.push(arr[k]); } first = false; } st = en + 1; }
hdr.append("]}"); graph_emit_ok(hdr); return; } graph_emit_ok(out); return; }
if eq_lit(action, "stats") { var out: u8[>..] = []; graph_build_header(out, ctx.graph_space); out.append(",\"action\":\"stats\",\"stats\":"); let st = graph_stats_json(g, now); out.append(st); out.push('}'); graph_emit_ok(out); return; }
if eq_lit(action, "entities") { var out: u8[>..] = []; graph_build_header(out, ctx.graph_space); out.append(",\"action\":\"entities\",\"result\":"); let ej = graph_entities_json(g, ctx.graph_limit); for b in ej { out.push(b); } out.push('}'); graph_emit_ok(out); return; }
if eq_lit(action, "expand") { var out: u8[>..] = []; graph_build_header(out, ctx.graph_space); out.append(",\"action\":\"expand\",\"depth\":"); format_int(out, ctx.graph_depth); out.append(",\"result\":"); let ej = graph_expand_json(g, pos1, ctx.graph_depth, ctx.graph_relations, ctx.graph_evidence, ctx.graph_limit); for b in ej { out.push(b); } out.push('}'); graph_emit_ok(out); return; }
if eq_lit(action, "path") { var out: u8[>..] = []; graph_build_header(out, ctx.graph_space); out.append(",\"action\":\"path\",\"from\":"); json_str(out, pos1); out.append(",\"to\":"); json_str(out, pos2); out.append(",\"max_hops\":"); format_int(out, ctx.graph_max_hops); out.append(",\"paths\":"); let pj = graph_path_json(g, pos1, pos2, ctx.graph_max_hops, ctx.graph_relations, ctx.graph_evidence); for b in pj { out.push(b); } out.append(",\"found\":"); out.append(if pj.len > 2 { "true" } else { "false" }); out.push('}'); graph_emit_ok(out); return; }
if eq_lit(action, "explain") { var out: u8[>..] = []; graph_build_header(out, ctx.graph_space); out.append(",\"action\":\"explain\",\"edge_id\":"); json_str(out, pos1); var found = false;
for idx in 0..g.events.len { let e = g.events[idx]; if e.kind != 0 || !graph_first_edge(g, idx) { continue; } if blobs_eq(g, gblob_get(g, e.id_o, e.id_l), pos1) { out.append(",\"found\":true,\"edge\":"); graph_write_edge_json(g, out, idx, true, -1); found = true; break; } }
if !found { var bad: u8[>..] = []; graph_write_fail(bad, "NOT_FOUND", "no graph edge with that id in this space"); } else { out.push('}'); graph_emit_ok(out); } return; }
if eq_lit(action, "contradictions") { var out: u8[>..] = []; graph_build_header(out, ctx.graph_space); out.append(",\"action\":\"contradictions\",\"result\":"); let cj = graph_contradictions_json(g, ctx.graph_evidence); for b in cj { out.push(b); } out.push('}'); graph_emit_ok(out); return; }
if eq_lit(action, "diff") { let since = if ctx.graph_since >= 0 { ctx.graph_since } else { now - 86400 }; var out: u8[>..] = []; graph_build_header(out, ctx.graph_space); out.append(",\"action\":\"diff\",\"result\":"); let dj = graph_diff_json(g, since, ctx.graph_evidence, ctx.graph_limit); for b in dj { out.push(b); } out.push('}'); graph_emit_ok(out); return; }
if eq_lit(action, "connect") { var pj = graph_path_json(g, pos1, pos2, ctx.graph_max_hops, ctx.graph_relations, ctx.graph_evidence); var out: u8[>..] = []; graph_build_header(out, ctx.graph_space); out.append(",\"action\":\"connect\",\"from\":"); json_str(out, pos1); out.append(",\"to\":"); json_str(out, pos2); out.append(",\"max_hops\":"); format_int(out, ctx.graph_max_hops);
if pj.len > 2 { out.append(",\"connected\":true,\"source\":\"graph\",\"web_requests\":0,\"negative_evidence\":false,\"paths\":"); for b in pj { out.push(b); } out.push('}'); graph_emit_ok(out); return; }
let neg_exp = graph_have_negative(g, pos1, pos2, now); if neg_exp > 0 { out.append(",\"connected\":false,\"source\":\"negative_cache\",\"web_requests\":0,\"negative_evidence\":true,\"negative_expires_at\":"); format_int(out, neg_exp); out.append(",\"paths\":[]}"); graph_emit_ok(out); return; }
let before_search = g.events.len; let sr = graph_run_connect_search(g, ctx, pos1, pos2); var web_hops: i64 = 0; for hi in 0..ctx.hops.len { if ctx.hops[hi].outcome != 2 { web_hops++; } }
if sr < 0 { out.append(",\"connected\":false,\"source\":\"web\",\"web_requests\":"); format_int(out, web_hops); out.append(",\"negative_evidence\":false,\"error\":{\"code\":\"USAGE\",\"message\":\"invalid --backends value\"},\"paths\":[]}"); out.push('}'); graph_emit_ok(out); return; }
var pj2 = graph_path_json(g, pos1, pos2, ctx.graph_max_hops, ctx.graph_relations, ctx.graph_evidence);
if pj2.len > 2 { out.append(",\"connected\":true,\"source\":\"web\",\"web_requests\":"); format_int(out, web_hops); out.append(",\"search\":{\"ok\":true,\"results\":"); format_int(out, ctx.selected.len); out.append(",\"events_added\":"); format_int(out, g.events.len - before_search); out.append("},\"negative_evidence\":false,\"paths\":"); for b in pj2 { out.push(b); } out.push('}'); graph_emit_ok(out); return; }
out.append(",\"connected\":false,\"source\":\"web\",\"web_requests\":"); format_int(out, web_hops); out.append(",\"search\":{\"ok\":"); out.append(if sr == 0 { "true" } else { "false" }); out.append(",\"error\":"); if sr == 0 { out.append("null"); } else { json_str(out, err_name(sr)); } out.append(",\"results\":"); format_int(out, ctx.selected.len); out.append("}");
if sr == 0 { var qbuf: u8[>..] = []; for b in ctx.qtext { qbuf.push(b); } let added = graph_add_event(g, 1, pos1, "no_evidence", pos2, "", "", "", "", "", qbuf, "negative", 0, now, now + ctx.graph_negative_ttl); let _unused = added; out.append(",\"negative_evidence\":true,\"negative_expires_at\":"); format_int(out, now + ctx.graph_negative_ttl); }
else { out.append(",\"negative_evidence\":false"); }
out.append(",\"paths\":[]}"); graph_emit_ok(out); return; }
graph_emit_usage("unsupported graph action"); }
fn main() { let a = args(); if a.len < 2 { emit_usage("missing command; try 'triweb help'"); } let cmd = a[1]; if eq_lit(cmd, "version") || eq_lit(cmd, "--version") { print(VERSION); return; }
if eq_lit(cmd, "help") || eq_lit(cmd, "--help") || eq_lit(cmd, "-h") { write_help(); return; } if eq_lit(cmd, "graph") { graph_main(copy(a)); return; } if !eq_lit(cmd, "query") && !eq_lit(cmd, "search") { emit_usage("unknown command; expected query, graph, help, or version"); } let t0 = clock_ns();
var ctx = Work { .. }; ctx.t0 = t0; ctx.graph_space.append("default"); var ev: u8[>..] = []; if env("TRIWEB_GRAPH", ev) && ev.len > 0 { if eq_lit(ev, "on") || eq_lit(ev, "true") || eq_lit(ev, "1") { ctx.graph_on = true; } else if eq_lit(ev, "off") || eq_lit(ev, "false") || eq_lit(ev, "0") { ctx.graph_on = false; } else { emit_usage("TRIWEB_GRAPH expects on or off"); } } ev.clear(); if env("TRIWEB_GRAPH_SPACE", ev) && ev.len > 0 { if !graph_space_valid(ev) { emit_usage("TRIWEB_GRAPH_SPACE expects 1..32 chars from letters, digits, dot, underscore or hyphen"); } set_str(ctx.graph_space, ev); } ev.clear(); if env("TRIWEB_TLS_PROFILE", ev) && ev.len > 0 { if !tls_profile_valid(ev) { emit_usage("TRIWEB_TLS_PROFILE expects auto, off, chrome, safari, firefox, or an impersonate target"); } set_str(ctx.tls_profile, ev); } ev.clear(); if env("TRIWEB_CAPTCHA", ev) && ev.len > 0 { let em = captcha_mode_from_str(ev); if em < 0 { emit_usage("TRIWEB_CAPTCHA expects off, auto, or http"); } ctx.captcha_mode = em; } ev.clear(); if env("TRIWEB_CAPTCHA_TIMEOUT", ev) && ev.len > 0 { let tn, tok = parse_int(ev); if !tok || tn < 100 || tn > 60000 { emit_usage("TRIWEB_CAPTCHA_TIMEOUT expects 100..60000 milliseconds"); } ctx.captcha_timeout = tn; } var ce: u8[>..] = []; if env("TRIWEB_CACHE_TTL", ce) && ce.len > 0 { let cn, cok = parse_int(ce); if cok && cn >= 0 && cn <= 86400 { ctx.cache_ttl = cn; } } ce.clear(); if env("TRIWEB_EXTRACT", ce) && ce.len > 0 { let en, eok = parse_int(ce); if eok && en >= 0 && en <= 25 { ctx.extract_n = en; } } var i = 2; var endopts = false; while i < a.len { let arg = a[i]; if !endopts && eq_lit(arg, "--") { endopts = true; i++; continue; } if !endopts && arg.len > 1 && arg[0] == '-' {
if eq_lit(arg, "--top") || eq_lit(arg, "-n") { i++; if i >= a.len { emit_usage("--top requires a value"); } let n, ok = parse_int(a[i]); if !ok || n < 1 || n > 25 { emit_usage("--top expects an integer from 1 to 25"); } ctx.top = n;
} else if eq_lit(arg, "--domain") { i++; if i >= a.len { emit_usage("--domain requires a value"); } let d = normalize_domain(a[i]); if d.len == 0 { emit_usage("--domain expects a hostname such as example.com"); } set_str(ctx.domain, d);
} else if eq_lit(arg, "--freshness") { i++; if i >= a.len { emit_usage("--freshness requires a value"); } let v = a[i]; if eq_lit(v, "any") { ctx.freshness = 0; } else if eq_lit(v, "day") { ctx.freshness = 1; }
else if eq_lit(v, "week") { ctx.freshness = 2; } else if eq_lit(v, "month") { ctx.freshness = 3; } else if eq_lit(v, "year") { ctx.freshness = 4; } else { emit_usage("--freshness expects any, day, week, month, or year"); }
} else if eq_lit(arg, "--mode") { i++; if i >= a.len { emit_usage("--mode requires a value"); } let v = a[i]; if eq_lit(v, "balanced") { ctx.mode = 0; } else if eq_lit(v, "primary") { ctx.mode = 1; }
else if eq_lit(v, "recent") { ctx.mode = 2; } else { emit_usage("--mode expects balanced, primary, or recent"); } } else if eq_lit(arg, "--backends") { i++; if i >= a.len { emit_usage("--backends requires a value"); }
if a[i].len == 0 { emit_usage("--backends requires auto, all, or a comma list"); } set_str(ctx.backend_sel, a[i]); } else if eq_lit(arg, "--searxng-url") { i++; if i >= a.len { emit_usage("--searxng-url requires a value"); }
if a[i].len == 0 { emit_usage("--searxng-url requires a non-empty URL"); } set_str(ctx.searx_url, a[i]); } else if eq_lit(arg, "--retries") { i++; if i >= a.len { emit_usage("--retries requires a value"); } let n, ok = parse_int(a[i]);
if !ok || n < 0 || n > 3 { emit_usage("--retries expects an integer from 0 to 3"); } ctx.retries = n; } else if eq_lit(arg, "--max-time") { i++; if i >= a.len { emit_usage("--max-time requires a value in milliseconds"); }
let n, ok = parse_int(a[i]); if !ok || n < 100 || n > 5000 { emit_usage("--max-time expects 100..5000 milliseconds"); } ctx.max_ms = n; } else if eq_lit(arg, "--extract") { i++; if i >= a.len { emit_usage("--extract requires a value"); } let n, ok = parse_int(a[i]); if !ok || n < 0 || n > 25 { emit_usage("--extract expects an integer from 0 to 25"); } ctx.extract_n = n; } else if eq_lit(arg, "--cache-ttl") { i++; if i >= a.len { emit_usage("--cache-ttl requires seconds"); } let n, ok = parse_int(a[i]); if !ok || n < 0 || n > 86400 { emit_usage("--cache-ttl expects an integer from 0 to 86400"); } ctx.cache_ttl = n; } else if eq_lit(arg, "--no-cache") { ctx.cache_ttl = 0; } else if eq_lit(arg, "--refresh-cache") { ctx.cache_refresh = true; } else if eq_lit(arg, "--cache-dir") { i++; if i >= a.len { emit_usage("--cache-dir requires a value"); } if a[i].len == 0 { emit_usage("--cache-dir requires a non-empty path"); } set_str(ctx.cache_dir, a[i]); } else if eq_lit(arg, "--jsonl") { ctx.jsonl = true; } else if eq_lit(arg, "--format") { i++;
if i >= a.len { emit_usage("--format requires json or jsonl"); } if eq_lit(a[i], "json") { ctx.jsonl = false; } else if eq_lit(a[i], "jsonl") { ctx.jsonl = true; } else { emit_usage("--format expects json or jsonl"); }
} else if eq_lit(arg, "--tls-profile") { i++; if i >= a.len { emit_usage("--tls-profile requires a value"); } if !tls_profile_valid(a[i]) { emit_usage("--tls-profile expects auto, off, chrome, safari, firefox, or a target such as chrome116/safari15_5/ff117"); } set_str(ctx.tls_profile, a[i]);
} else if eq_lit(arg, "--captcha") { i++; if i >= a.len { emit_usage("--captcha requires a value"); } let cm = captcha_mode_from_str(a[i]); if cm < 0 { emit_usage("--captcha expects off, auto, or http"); } ctx.captcha_mode = cm;
} else if eq_lit(arg, "--captcha-timeout") { i++; if i >= a.len { emit_usage("--captcha-timeout requires milliseconds"); } let n, ok = parse_int(a[i]); if !ok || n < 100 || n > 60000 { emit_usage("--captcha-timeout expects 100..60000 milliseconds"); } ctx.captcha_timeout = n;
} else if eq_lit(arg, "--query") || eq_lit(arg, "-q") { i++; if i >= a.len { emit_usage("--query requires a value"); } if ctx.qtext.len > 0 { ctx.qtext.push(' '); } for b in a[i] { ctx.qtext.push(b); } } else if eq_lit(arg, "--graph") { i++; if i >= a.len { emit_usage("--graph requires on or off"); } if eq_lit(a[i], "on") || eq_lit(a[i], "true") || eq_lit(a[i], "1") { ctx.graph_on = true; } else if eq_lit(a[i], "off") || eq_lit(a[i], "false") || eq_lit(a[i], "0") { ctx.graph_on = false; } else { emit_usage("--graph expects on or off"); }
} else if eq_lit(arg, "--graph-space") { i++; if i >= a.len { emit_usage("--graph-space requires a value"); } if !graph_space_valid(a[i]) { emit_usage("--graph-space expects 1..32 chars from letters, digits, dot, underscore or hyphen"); } set_str(ctx.graph_space, a[i]); } else {
emit_usage("unknown option; try 'triweb help'"); } } else { append_query_arg(ctx, arg); } i++; } if ctx.qtext.len == 0 { emit_usage("missing query; provide words after 'query' or use --query"); }
if ctx.qtext.len > 512 { emit_usage("query is longer than 512 bytes"); } if !parse_backends(ctx) { emit_usage("--backends expects auto, all, or comma-separated searxng, ddg_html, ddg_lite, youtube, mwmbl, wikipedia"); } load_searxng_url(ctx);
let safety = min(80, ctx.max_ms / 10); ctx.deadline = t0 + (ctx.max_ms - safety) * 1000000; var qcopy: u8[>..] = []; for b in ctx.qtext { qcopy.push(b); } analyze_query(ctx, qcopy); if cache_try_load(ctx) { return; }
for bi in 0..ctx.backends.len { let b = ctx.backends[bi]; if ctx.cascade { let cs = health_active_secs(ctx, b); if cs > 0 { var hm: u8[>..] = []; hm.append("recent failures; backend cooling down for "); format_int(hm, cs); hm.append(" seconds");
log_hop(ctx, b, 1, S_HEALTH, "", 0, 0, E_RATE, 0, hm, 0.0, 2); continue; } } let code = run_with_retries(ctx, b); if ctx.cascade && code == E_OK { break; } } if ctx.raw.len == 0 { let ec = aggregate_error(ctx); write_output(ctx, false, ec); exit(2); }
build_clusters(ctx); score_clusters(ctx); select_results(ctx); if ctx.extract_n > 0 { extract_pages(ctx); } if ctx.graph_on { graph_ensure_dirs(ctx, ctx.graph_space); var g: Graph = Graph { .. }; graph_load(g, ctx, ctx.graph_space); graph_ingest_work(g, ctx); } write_output(ctx, true, E_OK); }
