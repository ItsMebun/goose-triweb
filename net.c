/* SPDX-License-Identifier: MIT -- net.c -- transport-only C shim for triweb (Goose triangulated websearch).
 *
 * Responsibilities are deliberately tiny:
 *   - load libcurl.so.4 at run time with dlopen/dlsym (no curl headers or
 *     link-time libcurl development package needed);
 *   - perform one HTTP(S) GET or POST with a hard timeout and byte cap;
 *   - copy raw response body, response headers and the HTTP status back to
 *     Goose through the `triweb_net_http` extern fn.
 *
 * It contains no HTML/JSON parsing, URL canonicalisation, ranking, fusion,
 * caching or retry policy.  Those live in triweb.goose.  No request body,
 * header or response byte is interpreted here beyond splitting the header
 * block sent by Goose into lines for curl_slist.
 *
 * Build: sidecar of triweb.goose (see triweb.build); links only libc + libdl
 * (dlopen is in glibc on modern glibc; libdl is kept for older systems).
 */
#include <dlfcn.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "goose.h"

/* Goose passes const u8[:] as {data,len}.  Same layout as generated sl_u8. */
typedef struct { const uint8_t *data; int64_t len; } gtri_sl;

/* Minimal curl ABI declarations.  Values are stable public libcurl ABI
 * constants from curl/curl.h (CURLOPTTYPE_*).  We declare them locally so
 * no libcurl development headers are required. */
typedef void CURL;
typedef struct curl_slist CURLSlist;
typedef int32_t CURLcode;

#define CURLOPT_WRITEDATA        10001
#define CURLOPT_URL              10002
#define CURLOPT_PROXY            10004
#define CURLOPT_POSTFIELDS       10015
#define CURLOPT_HTTPHEADER       10023
#define CURLOPT_HEADERDATA       10029
#define CURLOPT_ACCEPT_ENCODING  10102
#define CURLOPT_POST             47
#define CURLOPT_FOLLOWLOCATION   52
#define CURLOPT_POSTFIELDSIZE    60
#define CURLOPT_SSL_VERIFYPEER   64
#define CURLOPT_MAXREDIRS        68
#define CURLOPT_HTTPGET          80
#define CURLOPT_SSL_VERIFYHOST   81
#define CURLOPT_NOSIGNAL         99
#define CURLOPT_TIMEOUT_MS       155
#define CURLOPT_CONNECTTIMEOUT_MS 156
#define CURLOPT_WRITEFUNCTION    20011
#define CURLOPT_HEADERFUNCTION   20079
#define CURLINFO_RESPONSE_CODE   0x200000 + 2

typedef void *(*fn_easy_init)(void);
typedef CURLcode (*fn_easy_setopt)(CURL *, int, ...);
typedef CURLcode (*fn_easy_perform)(CURL *);
typedef CURLcode (*fn_easy_getinfo)(CURL *, int, ...);
typedef void (*fn_easy_cleanup)(CURL *);
typedef const char *(*fn_easy_strerror)(CURLcode);
typedef CURLSlist *(*fn_slist_append)(CURLSlist *, const char *);
typedef void (*fn_slist_free_all)(CURLSlist *);

static void *curl_lib;
static fn_easy_init p_easy_init;
static fn_easy_setopt p_easy_setopt;
static fn_easy_perform p_easy_perform;
static fn_easy_getinfo p_easy_getinfo;
static fn_easy_cleanup p_easy_cleanup;
static fn_easy_strerror p_easy_strerror;
static fn_slist_append p_slist_append;
static fn_slist_free_all p_slist_free_all;

static int load_curl(char *why, size_t whycap) {
    if (curl_lib) return 1;
    const char *names[] = { "libcurl.so.4", "libcurl-gnutls.so.4", NULL };
    for (int i = 0; names[i]; i++) {
        curl_lib = dlopen(names[i], RTLD_NOW | RTLD_LOCAL);
        if (curl_lib) break;
    }
    if (!curl_lib) {
        const char *e = dlerror();
        snprintf(why, whycap, "cannot load libcurl.so.4: %s", e ? e : "unknown error");
        return 0;
    }
#define LOAD(field, name) do { \
        *(void **)(&field) = dlsym(curl_lib, name); \
        if (!field) { snprintf(why, whycap, "libcurl missing symbol %s", name); return 0; } \
    } while (0)
    LOAD(p_easy_init, "curl_easy_init");
    LOAD(p_easy_setopt, "curl_easy_setopt");
    LOAD(p_easy_perform, "curl_easy_perform");
    LOAD(p_easy_getinfo, "curl_easy_getinfo");
    LOAD(p_easy_cleanup, "curl_easy_cleanup");
    LOAD(p_easy_strerror, "curl_easy_strerror");
    LOAD(p_slist_append, "curl_slist_append");
    LOAD(p_slist_free_all, "curl_slist_free_all");
#undef LOAD
    return 1;
}

typedef struct {
    char *data;
    size_t len;
    size_t cap;
    size_t limit;
    int overflow;
} gtri_buf;

static size_t write_cb(char *ptr, size_t size, size_t nmemb, void *ud) {
    gtri_buf *b = (gtri_buf *)ud;
    size_t n = size * nmemb;
    if (n == 0) return 0;
    if (b->len + n > b->limit) {
        b->overflow = 1;
        return 0; /* stop transfer at cap; caller keeps the capped prefix */
    }
    if (b->len + n > b->cap) {
        size_t cap = b->cap ? b->cap * 2 : 8192;
        while (cap < b->len + n) cap *= 2;
        char *p = (char *)realloc(b->data, cap);
        if (!p) return 0;
        b->data = p;
        b->cap = cap;
    }
    memcpy(b->data + b->len, ptr, n);
    b->len += n;
    return n;
}

static size_t header_cb(char *ptr, size_t size, size_t nmemb, void *ud) {
    return write_cb(ptr, size, nmemb, ud);
}

static int32_t classify(CURLcode rc, int overflow) {
    if (rc == 0) return 0;
    if (rc == 28) return 1;                     /* CURLE_OPERATION_TIMEDOUT */
    if (rc == 6 || rc == 7) return 2;           /* resolve / connect */
    if (rc == 35 || rc == 51 || rc == 58 || rc == 60 || rc == 77) return 3; /* TLS */
    if (rc == 23 && overflow) return 4;         /* body > max_bytes */
    return 6;                                   /* other transport error */
}

static void append_err(gs_rref err, const char *s) {
    if (s && s[0]) gs_bld_append(err, s, (int64_t)strlen(s));
}

/* Returns 0 when an HTTP response was obtained (status_out holds the code,
 * including 202/403/429/5xx).  Nonzero means transport failed:
 *   1 timeout, 2 dns/connect, 3 tls, 4 response too large,
 *   5 libcurl unavailable, 6 other.
 * Body byte caps truncate: a capped body still returns 0 with status and the
 * prefix; a header-cap overflow returns 4.  `headers` is newline-separated
 * "Name: value" lines from Goose. */
int32_t triweb_net_http(const gtri_sl method, const gtri_sl url,
                      const gtri_sl headers, const gtri_sl body,
                      int64_t timeout_ms, int64_t max_bytes, int32_t follow,
                      gs_rref resp, gs_rref resp_headers,
                      int32_t *status_out, int32_t *transport_out,
                      gs_rref err) {
    if (status_out) *status_out = 0;
    if (transport_out) *transport_out = 0;
    char why[256];
    why[0] = 0;
    if (!load_curl(why, sizeof why)) {
        append_err(err, why);
        if (transport_out) *transport_out = 5;
        return 5;
    }
    if (!url.data || url.len <= 0 || url.len > 8192) {
        append_err(err, "invalid url");
        if (transport_out) *transport_out = 6;
        return 6;
    }
    char *c_url = (char *)malloc((size_t)url.len + 1);
    if (!c_url) {
        append_err(err, "out of memory");
        if (transport_out) *transport_out = 6;
        return 6;
    }
    memcpy(c_url, url.data, (size_t)url.len);
    c_url[url.len] = 0;

    CURL *curl = p_easy_init();
    if (!curl) {
        free(c_url);
        append_err(err, "curl_easy_init failed");
        if (transport_out) *transport_out = 6;
        return 6;
    }

    CURLSlist *slist = NULL;
    /* Split \n-separated header lines; trim trailing \r. */
    if (headers.data && headers.len > 0) {
        int64_t start = 0;
        for (int64_t i = 0; i <= headers.len; i++) {
            if (i == headers.len || headers.data[i] == '\n') {
                int64_t end = i;
                if (end > start && headers.data[end - 1] == '\r') end--;
                if (end > start) {
                    size_t n = (size_t)(end - start);
                    char *line = (char *)malloc(n + 1);
                    if (line) {
                        memcpy(line, headers.data + start, n);
                        line[n] = 0;
                        slist = p_slist_append(slist, line);
                        free(line);
                    }
                }
                start = i + 1;
            }
        }
    }

    int is_post = (method.len >= 4 && method.data[0] == 'P');
    if (timeout_ms <= 0) timeout_ms = 1000;
    if (max_bytes <= 0) max_bytes = 2 * 1024 * 1024;
    if (max_bytes > 16 * 1024 * 1024) max_bytes = 16 * 1024 * 1024;

    gtri_buf rb = { 0 }, hb = { 0 };
    rb.limit = (size_t)max_bytes;
    hb.limit = 65536;

#define SO(opt, val) p_easy_setopt(curl, (opt), (val))
    SO(CURLOPT_URL, c_url);
    SO(CURLOPT_NOSIGNAL, 1L);
    SO(CURLOPT_TIMEOUT_MS, (long)timeout_ms);
    SO(CURLOPT_CONNECTTIMEOUT_MS, (long)(timeout_ms < 2500 ? timeout_ms : 2500));
    SO(CURLOPT_FOLLOWLOCATION, (long)(follow ? 1 : 0));
    SO(CURLOPT_MAXREDIRS, 5L);
    SO(CURLOPT_ACCEPT_ENCODING, "");
    SO(CURLOPT_SSL_VERIFYPEER, 1L);
    SO(CURLOPT_SSL_VERIFYHOST, 2L);
    SO(CURLOPT_WRITEFUNCTION, write_cb);
    SO(CURLOPT_WRITEDATA, &rb);
    SO(CURLOPT_HEADERFUNCTION, header_cb);
    SO(CURLOPT_HEADERDATA, &hb);
    const char *proxy = getenv("TRIWEB_PROXY");
    if (proxy && proxy[0]) SO(CURLOPT_PROXY, proxy);
    if (slist) SO(CURLOPT_HTTPHEADER, slist);
    if (is_post) {
        SO(CURLOPT_POST, 1L);
        SO(CURLOPT_POSTFIELDS, body.data ? (const void *)body.data : "");
        SO(CURLOPT_POSTFIELDSIZE, (long)body.len);
    } else {
        SO(CURLOPT_HTTPGET, 1L);
    }
#undef SO

    CURLcode rc = p_easy_perform(curl);
    long status = 0;
    p_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &status);
    /* A byte cap is a truncation limit, not a failure: when the body write
     * callback aborts after filling the cap, keep the partial body/headers
     * and status so callers can parse or extract from the capped prefix. */
    int capped = (rc == 23 && rb.overflow && rb.len > 0);
    if (capped) rc = 0;
    if (rc == 0) {
        if (rb.len > 0) gs_bld_append(resp, rb.data, (int64_t)rb.len);
        if (hb.len > 0) gs_bld_append(resp_headers, hb.data, (int64_t)hb.len);
        if (status_out) *status_out = (int32_t)status;
    } else {
        const char *es = p_easy_strerror(rc);
        char msg[320];
        snprintf(msg, sizeof msg, "curl error %d: %s", (int)rc, es ? es : "unknown");
        append_err(err, msg);
    }
    int32_t tr = classify(rc, rb.overflow || hb.overflow);
    if (transport_out) *transport_out = tr;

    if (slist) p_slist_free_all(slist);
    p_easy_cleanup(curl);
    free(rb.data);
    free(hb.data);
    free(c_url);
    return tr;
}
