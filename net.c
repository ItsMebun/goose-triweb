/* SPDX-License-Identifier: MIT -- net.c -- transport-only C shim for triweb (Goose triangulated websearch).
 *
 * Responsibilities are deliberately small:
 *   - load libcurl at run time with dlopen/dlsym (no curl headers or
 *     link-time libcurl development package needed);
 *   - when available, load libcurl-impersonate (Chrome/Safari/Edge and
 *     Firefox builds) and call curl_easy_impersonate() so the TLS ClientHello
 *     and HTTP/2 settings match a real browser instead of stock libcurl;
 *   - perform one HTTP(S) GET or POST with a hard timeout and byte cap;
 *   - copy raw response body, response headers and the HTTP status back to
 *     Goose through the `triweb_net_http` extern fn;
 *   - run an optional local CAPTCHA companion process with stdin/stdout and
 *     a hard timeout (`triweb_proc_run`).
 *
 * It contains no HTML/JSON parsing, URL canonicalisation, ranking, fusion,
 * caching, CAPTCHA decoding or retry policy.  Those live in triweb.goose.
 *
 * Build: sidecar of triweb.goose (see triweb.build); links only libc + libdl
 * (dlopen is in glibc on modern glibc; libdl is kept for older systems).
 */
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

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
#define CURLOPT_CAINFO           10065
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
/* libcurl-impersonate extension: CURLcode curl_easy_impersonate(CURL*, const char*, int) */
typedef CURLcode (*fn_easy_impersonate)(CURL *, const char *, int);

typedef struct {
    void *lib;
    fn_easy_init easy_init;
    fn_easy_setopt easy_setopt;
    fn_easy_perform easy_perform;
    fn_easy_getinfo easy_getinfo;
    fn_easy_cleanup easy_cleanup;
    fn_easy_strerror easy_strerror;
    fn_slist_append slist_append;
    fn_slist_free_all slist_free_all;
    fn_easy_impersonate easy_impersonate;
    char name[256];
    int is_impersonate;
} gtri_curl_api;

static gtri_curl_api g_system = {0};
static gtri_curl_api g_chrome = {0};
static gtri_curl_api g_ff = {0};
static char g_transport_info[320] = "";

static int load_curl_api(gtri_curl_api *api, const char *path, int require_impersonate,
                         char *why, size_t whycap) {
    if (api->lib) return 1;
    void *lib = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!lib) {
        const char *e = dlerror();
        if (why && whycap) snprintf(why, whycap, "%s: %s", path, e ? e : "dlopen failed");
        return 0;
    }
    api->lib = lib;
    snprintf(api->name, sizeof api->name, "%s", path);
#define LOAD(field, sym) do { \
        *(void **)(&api->field) = dlsym(lib, sym); \
        if (!api->field) { \
            if (why && whycap) snprintf(why, whycap, "%s missing symbol %s", path, sym); \
            dlclose(lib); api->lib = NULL; api->name[0] = 0; return 0; \
        } \
    } while (0)
    LOAD(easy_init, "curl_easy_init");
    LOAD(easy_setopt, "curl_easy_setopt");
    LOAD(easy_perform, "curl_easy_perform");
    LOAD(easy_getinfo, "curl_easy_getinfo");
    LOAD(easy_cleanup, "curl_easy_cleanup");
    LOAD(easy_strerror, "curl_easy_strerror");
    LOAD(slist_append, "curl_slist_append");
    LOAD(slist_free_all, "curl_slist_free_all");
    *(void **)(&api->easy_impersonate) = dlsym(lib, "curl_easy_impersonate");
#undef LOAD
    if (require_impersonate && !api->easy_impersonate) {
        if (why && whycap) snprintf(why, whycap, "%s has no curl_easy_impersonate", path);
        dlclose(lib); api->lib = NULL; api->name[0] = 0; return 0;
    }
    api->is_impersonate = api->easy_impersonate != NULL;
    return 1;
}

static int load_system_api(char *why, size_t whycap) {
    if (g_system.lib) return 1;
    const char *names[] = { "libcurl.so.4", "libcurl-gnutls.so.4", "libcurl.so", NULL };
    for (int i = 0; names[i]; i++) {
        if (load_curl_api(&g_system, names[i], 0, why, whycap)) return 1;
    }
    return 0;
}

static const char *env_nonempty(const char *name) {
    const char *v = getenv(name);
    return (v && v[0]) ? v : NULL;
}

static int is_ff_libname(const char *path) {
    return path && strstr(path, "-ff.so") != NULL;
}

static int is_chrome_libname(const char *path) {
    return path && strstr(path, "-chrome.so") != NULL;
}

static int try_lib_path(gtri_curl_api *api, const char *path, char *why, size_t whycap) {
    if (!path || !path[0]) return 0;
    if (access(path, R_OK) != 0) return 0;
    return load_curl_api(api, path, 1, why, whycap);
}

static int load_impersonate_api(int ff, char *why, size_t whycap) {
    gtri_curl_api *api = ff ? &g_ff : &g_chrome;
    if (api->lib) return 1;

    const char *explicit_lib = env_nonempty("TRIWEB_IMPERSONATE_LIB");
    if (explicit_lib) {
        if (ff) {
            if (!is_chrome_libname(explicit_lib) && try_lib_path(api, explicit_lib, why, whycap)) return 1;
        } else {
            if (!is_ff_libname(explicit_lib) && try_lib_path(api, explicit_lib, why, whycap)) return 1;
        }
    }

    const char *names_chrome[] = {
        "libcurl-impersonate-chrome.so.4.8.0",
        "libcurl-impersonate-chrome.so.4",
        "libcurl-impersonate-chrome.so",
        "libcurl-impersonate.so.4",
        "libcurl-impersonate.so",
        NULL
    };
    const char *names_ff[] = {
        "libcurl-impersonate-ff.so.4.8.0",
        "libcurl-impersonate-ff.so.4",
        "libcurl-impersonate-ff.so",
        "libcurl-impersonate.so.4",
        "libcurl-impersonate.so",
        NULL
    };
    const char **names = ff ? names_ff : names_chrome;

    char dirs[12][512];
    int nd = 0;
    const char *e;
    if ((e = env_nonempty("TRIWEB_IMPERSONATE_DIR"))) snprintf(dirs[nd++], sizeof dirs[0], "%s", e);
    if ((e = env_nonempty("TRIWEB_DATA_DIR"))) snprintf(dirs[nd++], sizeof dirs[0], "%s/tls", e);
    if ((e = env_nonempty("HOME"))) snprintf(dirs[nd++], sizeof dirs[0], "%s/.local/share/triweb/tls", e);
    char exe[512];
    ssize_t exelen = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (exelen > 0) {
        exe[exelen] = 0;
        char *slash = strrchr(exe, '/');
        if (slash) {
            *slash = 0;
            snprintf(dirs[nd++], sizeof dirs[0], "%s/../share/triweb/tls", exe);
            snprintf(dirs[nd++], sizeof dirs[0], "%s/../lib/triweb/tls", exe);
        }
    }
    snprintf(dirs[nd++], sizeof dirs[0], "/usr/local/lib");
    snprintf(dirs[nd++], sizeof dirs[0], "/usr/lib");
    snprintf(dirs[nd++], sizeof dirs[0], "/usr/lib64");
    snprintf(dirs[nd++], sizeof dirs[0], "/usr/lib/aarch64-linux-gnu");
    snprintf(dirs[nd++], sizeof dirs[0], "/usr/lib/x86_64-linux-gnu");

    for (int d = 0; d < nd; d++) {
        for (int i = 0; names[i]; i++) {
            char path[768];
            snprintf(path, sizeof path, "%s/%s", dirs[d], names[i]);
            if (try_lib_path(api, path, why, whycap)) return 1;
        }
    }
    /* Last resort: let the dynamic loader search its standard paths. */
    for (int i = 0; names[i]; i++) {
        if (load_curl_api(api, names[i], 1, why, whycap)) return 1;
    }
    return 0;
}

static void set_transport_info(const char *s) {
    if (!s) s = "";
    snprintf(g_transport_info, sizeof g_transport_info, "%s", s);
}

static int profile_disabled(const char *p) {
    return p && (strcmp(p, "off") == 0 || strcmp(p, "none") == 0 || strcmp(p, "system") == 0 ||
                 strcmp(p, "0") == 0 || strcmp(p, "false") == 0);
}

/* Resolve the requested transport profile into (use_impersonation, ff, target). */
static void resolve_profile(const char *profile, int *enabled, int *ff, char *target, size_t tcap) {
    *enabled = 1;
    *ff = 0;
    target[0] = 0;

    const char *env = env_nonempty("TRIWEB_IMPERSONATE");
    if (env && profile_disabled(env)) *enabled = 0;
    if (env && strcmp(env, "auto") != 0 && strcmp(env, "on") != 0 && strcmp(env, "1") != 0 &&
        !profile_disabled(env)) {
        profile = env;
    }
    const char *envp = env_nonempty("TRIWEB_IMPERSONATE_PROFILE");
    if (envp && strcmp(envp, "auto") != 0 &&
        (!profile || !profile[0] || strcmp(profile, "auto") == 0 ||
         strcmp(profile, "chrome") == 0 || strcmp(profile, "safari") == 0 ||
         strcmp(profile, "firefox") == 0 || strcmp(profile, "ff") == 0)) {
        profile = envp;
    }
    if (!profile || !profile[0] || strcmp(profile, "auto") == 0) profile = "chrome";
    if (profile_disabled(profile)) { *enabled = 0; return; }

    if (strcmp(profile, "chrome") == 0) {
        snprintf(target, tcap, "chrome116");
    } else if (strcmp(profile, "safari") == 0) {
        snprintf(target, tcap, "safari15_5");
    } else if (strcmp(profile, "firefox") == 0 || strcmp(profile, "ff") == 0) {
        snprintf(target, tcap, "ff117");
    } else {
        snprintf(target, tcap, "%s", profile);
    }
    if (strncmp(target, "firefox", 7) == 0) {
        char tmp[80];
        snprintf(tmp, sizeof tmp, "ff%s", target + 7);
        snprintf(target, tcap, "%s", tmp);
    }
    if (strncmp(target, "ff", 2) == 0) {
        *ff = 1;
    } else if (strncmp(target, "chrome", 6) == 0 || strncmp(target, "edge", 4) == 0 ||
               strncmp(target, "safari", 6) == 0) {
        *ff = 0;
    } else {
        *ff = 0;
    }
}

static gtri_curl_api *pick_api(const gtri_sl profile, char *why, size_t whycap) {
    char prof[96];
    int n = (int)(profile.len > 0 ? profile.len : 0);
    if (n > (int)sizeof prof - 1) n = (int)sizeof prof - 1;
    if (n > 0 && profile.data) memcpy(prof, profile.data, (size_t)n);
    prof[n] = 0;

    int enabled = 1, ff = 0;
    char target[96];
    resolve_profile(prof, &enabled, &ff, target, sizeof target);
    if (!enabled) {
        if (!load_system_api(why, whycap)) return NULL;
        char info[320];
        snprintf(info, sizeof info, "system %s", g_system.name);
        set_transport_info(info);
        return &g_system;
    }

    char imp_why[200];
    imp_why[0] = 0;
    if (load_impersonate_api(ff, imp_why, sizeof imp_why)) {
        gtri_curl_api *api = ff ? &g_ff : &g_chrome;
        char info[320];
        snprintf(info, sizeof info, "libcurl-impersonate %s (%s)", api->name, target);
        set_transport_info(info);
        return api;
    }

    /* Impersonation library is optional: fall back to the system libcurl and
     * record why so `triweb stats`/JSON output remains transparent. */
    if (!load_system_api(why, whycap)) return NULL;
    char info[320];
    snprintf(info, sizeof info, "system %s (impersonation unavailable: %s)", g_system.name,
             imp_why[0] ? imp_why : "library not found");
    set_transport_info(info);
    return &g_system;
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

/* Append the currently selected transport description (impersonated library
 * and target, or the system libcurl fallback reason) to `out`. */
int32_t triweb_net_info(gs_rref out) {
    const char *s = g_transport_info[0] ? g_transport_info : "transport not initialised";
    gs_bld_append(out, s, (int64_t)strlen(s));
    return 0;
}

/* Returns 0 when an HTTP response was obtained (status_out holds the code,
 * including 202/403/429/5xx).  Nonzero means transport failed:
 *   1 timeout, 2 dns/connect, 3 tls, 4 response too large,
 *   5 libcurl unavailable, 6 other.
 * Body byte caps truncate: a capped body still returns 0 with status and the
 * prefix; a header-cap overflow returns 4.  `headers` is newline-separated
 * "Name: value" lines from Goose.  `profile` is "chrome"/"safari"/"firefox"
 * (auto-rotating browser profiles) or an explicit libcurl-impersonate target
 * such as "chrome116", "safari15_5", "ff117", or "off" for stock libcurl. */
int32_t triweb_net_http(const gtri_sl method, const gtri_sl url,
                      const gtri_sl headers, const gtri_sl body,
                      const gtri_sl profile,
                      int64_t timeout_ms, int64_t max_bytes, int32_t follow,
                      gs_rref resp, gs_rref resp_headers,
                      int32_t *status_out, int32_t *transport_out,
                      gs_rref err) {
    if (status_out) *status_out = 0;
    if (transport_out) *transport_out = 0;
    char why[320];
    why[0] = 0;
    gtri_curl_api *api = pick_api(profile, why, sizeof why);
    if (!api) {
        append_err(err, why[0] ? why : "cannot load libcurl");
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

    CURL *curl = api->easy_init();
    if (!curl) {
        free(c_url);
        append_err(err, "curl_easy_init failed");
        if (transport_out) *transport_out = 6;
        return 6;
    }

    if (api->easy_impersonate) {
        char prof[96];
        int n = (int)(profile.len > 0 ? profile.len : 0);
        if (n > (int)sizeof prof - 1) n = (int)sizeof prof - 1;
        if (n > 0 && profile.data) memcpy(prof, profile.data, (size_t)n);
        prof[n] = 0;
        int enabled = 1, ff = 0;
        char target[96];
        resolve_profile(prof, &enabled, &ff, target, sizeof target);
        CURLcode irc = api->easy_impersonate(curl, target, 0);
        if (irc != 0) {
            /* Explicit target may be newer than the installed library. */
            const char *fallback = ff ? "ff117" : "chrome116";
            if (!ff && strncmp(target, "safari", 6) == 0) fallback = "safari15_3";
            irc = api->easy_impersonate(curl, fallback, 0);
            char info[320];
            if (irc == 0) {
                snprintf(info, sizeof info, "libcurl-impersonate %s (%s; %s unsupported)",
                         api->name, fallback, target);
            } else {
                snprintf(info, sizeof info, "libcurl-impersonate %s (impersonate failed: %d)",
                         api->name, (int)irc);
            }
            set_transport_info(info);
        }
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
                        slist = api->slist_append(slist, line);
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

#define SO(opt, val) api->easy_setopt(curl, (opt), (val))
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
    const char *cainfo = env_nonempty("TRIWEB_CAINFO");
    if (!cainfo) cainfo = env_nonempty("CURL_CA_BUNDLE");
    if (!cainfo) cainfo = env_nonempty("SSL_CERT_FILE");
    if (cainfo) SO(CURLOPT_CAINFO, cainfo);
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

    CURLcode rc = api->easy_perform(curl);
    long status = 0;
    api->easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &status);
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
        const char *es = api->easy_strerror(rc);
        char msg[320];
        snprintf(msg, sizeof msg, "curl error %d: %s", (int)rc, es ? es : "unknown");
        append_err(err, msg);
    }
    int32_t tr = classify(rc, rb.overflow || hb.overflow);
    if (transport_out) *transport_out = tr;

    if (slist) api->slist_free_all(slist);
    api->easy_cleanup(curl);
    free(rb.data);
    free(hb.data);
    free(c_url);
    return tr;
}

/* ------------------------------------------------------------------------- */
/* Locked append for the local headless evidence graph (JSONL event log).    */
/*                                                                           */
/* Returns 0 when all bytes were appended, 1 when appending would exceed      */
/* max_bytes (caller may compact and retry), and 2 on an I/O error.  The      */
/* lock is advisory flock(LOCK_EX), so concurrent triweb processes never      */
/* interleave JSON lines.  This is storage only: graph semantics, extraction */
/* and pruning live in triweb.goose.                                         */
/* ------------------------------------------------------------------------- */

int32_t triweb_graph_append(const gtri_sl path, const gtri_sl line, int64_t max_bytes) {
    if (!path.data || path.len <= 0 || path.len > 4095) return 2;
    if (!line.data || line.len <= 0 || line.len > 1024 * 1024) return 2;
    if (max_bytes <= 0) max_bytes = 524288;
    char *c_path = (char *)malloc((size_t)path.len + 1);
    if (!c_path) return 2;
    memcpy(c_path, path.data, (size_t)path.len);
    c_path[path.len] = 0;
    int fd = open(c_path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
    free(c_path);
    if (fd < 0) return 2;
    if (flock(fd, LOCK_EX) != 0) { close(fd); return 2; }
    struct stat st;
    if (fstat(fd, &st) != 0) { flock(fd, LOCK_UN); close(fd); return 2; }
    if ((int64_t)st.st_size + line.len > max_bytes) {
        flock(fd, LOCK_UN);
        close(fd);
        return 1;
    }
    size_t off = 0;
    const char *p = (const char *)line.data;
    size_t left = (size_t)line.len;
    int rc = 0;
    while (left > 0) {
        ssize_t w = write(fd, p + off, left);
        if (w > 0) { off += (size_t)w; left -= (size_t)w; continue; }
        if (w < 0 && errno == EINTR) continue;
        rc = 2;
        break;
    }
    flock(fd, LOCK_UN);
    close(fd);
    return rc;
}

/* ------------------------------------------------------------------------- */
/* Bounded local process runner for the optional CAPTCHA companion.          */
/* ------------------------------------------------------------------------- */

typedef struct {
    char *data;
    size_t len;
    size_t cap;
    size_t limit;
} gtri_pbuf;

static void pbuf_append(gtri_pbuf *b, const char *p, size_t n) {
    if (b->len >= b->limit) return;
    if (n > b->limit - b->len) n = b->limit - b->len;
    if (b->len + n > b->cap) {
        size_t cap = b->cap ? b->cap * 2 : 4096;
        while (cap < b->len + n) cap *= 2;
        char *np = (char *)realloc(b->data, cap);
        if (!np) return;
        b->data = np;
        b->cap = cap;
    }
    memcpy(b->data + b->len, p, n);
    b->len += n;
}

static int64_t mono_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static void set_nonblock(int fd) {
    int fl = fcntl(fd, F_GETFL, 0);
    if (fl >= 0) fcntl(fd, F_SETFL, fl | O_NONBLOCK);
}

/* Run `command` through /bin/sh -c, feed `input` on stdin, collect stdout and
 * stderr up to fixed caps, and enforce `timeout_ms` (killing the process group
 * on expiry).  Returns 0 if the process ran to completion (exit_out holds its
 * status), 1 on timeout, 2 on spawn/resource failure. */
int32_t triweb_proc_run(const gtri_sl command, const gtri_sl input, int64_t timeout_ms,
                        gs_rref out, gs_rref err, int32_t *exit_out, int32_t *timed_out_out) {
    if (exit_out) *exit_out = -1;
    if (timed_out_out) *timed_out_out = 0;
    if (!command.data || command.len <= 0) {
        append_err(err, "empty helper command");
        return 2;
    }
    char *cmd = (char *)malloc((size_t)command.len + 1);
    if (!cmd) { append_err(err, "out of memory"); return 2; }
    memcpy(cmd, command.data, (size_t)command.len);
    cmd[command.len] = 0;

    int in_pipe[2], out_pipe[2], err_pipe[2];
    if (pipe(in_pipe) != 0) { append_err(err, "pipe failed"); free(cmd); return 2; }
    if (pipe(out_pipe) != 0) { close(in_pipe[0]); close(in_pipe[1]); append_err(err, "pipe failed"); free(cmd); return 2; }
    if (pipe(err_pipe) != 0) {
        close(in_pipe[0]); close(in_pipe[1]); close(out_pipe[0]); close(out_pipe[1]);
        append_err(err, "pipe failed"); free(cmd); return 2;
    }

    pid_t pid = fork();
    if (pid < 0) {
        close(in_pipe[0]); close(in_pipe[1]); close(out_pipe[0]); close(out_pipe[1]);
        close(err_pipe[0]); close(err_pipe[1]);
        append_err(err, "fork failed"); free(cmd); return 2;
    }
    if (pid == 0) {
        setpgid(0, 0);
        dup2(in_pipe[0], STDIN_FILENO);
        dup2(out_pipe[1], STDOUT_FILENO);
        dup2(err_pipe[1], STDERR_FILENO);
        close(in_pipe[0]); close(in_pipe[1]);
        close(out_pipe[0]); close(out_pipe[1]);
        close(err_pipe[0]); close(err_pipe[1]);
        execl("/bin/sh", "sh", "-c", cmd, (char *)NULL);
        _exit(127);
    }

    free(cmd);
    close(in_pipe[0]);
    close(out_pipe[1]);
    close(err_pipe[1]);
    set_nonblock(in_pipe[1]);
    set_nonblock(out_pipe[0]);
    set_nonblock(err_pipe[0]);

    if (timeout_ms <= 0) timeout_ms = 1000;
    int64_t deadline = mono_ms() + timeout_ms;
    gtri_pbuf ob = { 0 }, eb = { 0 };
    ob.limit = 262144;
    eb.limit = 8192;
    size_t in_off = 0;
    const char *in_data = input.data ? (const char *)input.data : "";
    size_t in_len = input.data && input.len > 0 ? (size_t)input.len : 0;
    int stdin_open = 1, out_open = 1, err_open = 1, child_done = 0;
    int timed_out = 0;
    int status = 0;

    if (in_len == 0) { close(in_pipe[1]); stdin_open = 0; }

    while (!(child_done && !stdin_open && !out_open && !err_open)) {
        if (!child_done) {
            pid_t wr = waitpid(pid, &status, WNOHANG);
            if (wr == pid) child_done = 1;
            else if (wr < 0 && errno != EINTR) { child_done = 1; status = 0; }
        }
        if (child_done && !stdin_open && !out_open && !err_open) break;
        int64_t left = deadline - mono_ms();
        if (left <= 0) { timed_out = 1; break; }
        struct pollfd fds[3];
        int nf = 0;
        int idx_in = -1, idx_out = -1, idx_err = -1;
        if (stdin_open) {
            fds[nf].fd = in_pipe[1]; fds[nf].events = POLLOUT; fds[nf].revents = 0;
            idx_in = nf++;
        }
        if (out_open) {
            fds[nf].fd = out_pipe[0]; fds[nf].events = POLLIN; fds[nf].revents = 0;
            idx_out = nf++;
        }
        if (err_open) {
            fds[nf].fd = err_pipe[0]; fds[nf].events = POLLIN; fds[nf].revents = 0;
            idx_err = nf++;
        }
        int wait_ms = (int)(left > 50 ? 50 : left);
        int pr = poll(fds, (nfds_t)nf, wait_ms);
        if (pr < 0) {
            if (errno == EINTR) continue;
            break;
        }
        if (idx_in >= 0 && (fds[idx_in].revents & (POLLOUT | POLLERR | POLLHUP))) {
            if (fds[idx_in].revents & POLLOUT) {
                ssize_t w = write(in_pipe[1], in_data + in_off, in_len - in_off);
                if (w > 0) in_off += (size_t)w;
                else if (w < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) {
                    close(in_pipe[1]); stdin_open = 0;
                }
                if (stdin_open && in_off >= in_len) { close(in_pipe[1]); stdin_open = 0; }
            } else {
                close(in_pipe[1]); stdin_open = 0;
            }
        }
        if (idx_out >= 0 && (fds[idx_out].revents & (POLLIN | POLLHUP | POLLERR))) {
            char tmp[4096];
            for (;;) {
                ssize_t r = read(out_pipe[0], tmp, sizeof tmp);
                if (r > 0) { pbuf_append(&ob, tmp, (size_t)r); continue; }
                if (r == 0) { close(out_pipe[0]); out_open = 0; }
                else if (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) { close(out_pipe[0]); out_open = 0; }
                break;
            }
        }
        if (idx_err >= 0 && (fds[idx_err].revents & (POLLIN | POLLHUP | POLLERR))) {
            char tmp[2048];
            for (;;) {
                ssize_t r = read(err_pipe[0], tmp, sizeof tmp);
                if (r > 0) { pbuf_append(&eb, tmp, (size_t)r); continue; }
                if (r == 0) { close(err_pipe[0]); err_open = 0; }
                else if (errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) { close(err_pipe[0]); err_open = 0; }
                break;
            }
        }
    }

    if (stdin_open) close(in_pipe[1]);
    if (out_open) close(out_pipe[0]);
    if (err_open) close(err_pipe[0]);

    if (timed_out) {
        kill(-pid, SIGKILL);
        kill(pid, SIGKILL);
        while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
    } else if (!child_done) {
        /* Pipes closed; wait briefly for the child, then kill on deadline. */
        for (;;) {
            pid_t wr = waitpid(pid, &status, WNOHANG);
            if (wr == pid) break;
            if (wr < 0 && errno != EINTR) break;
            if (mono_ms() >= deadline) {
                timed_out = 1;
                kill(-pid, SIGKILL);
                kill(pid, SIGKILL);
                while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
                break;
            }
            struct timespec sl = { 0, 10 * 1000 * 1000 };
            nanosleep(&sl, NULL);
        }
    }

    if (ob.len > 0) gs_bld_append(out, ob.data, (int64_t)ob.len);
    if (eb.len > 0) gs_bld_append(err, eb.data, (int64_t)eb.len);
    if (timed_out) {
        if (timed_out_out) *timed_out_out = 1;
        append_err(err, "captcha helper timed out");
        free(ob.data); free(eb.data);
        return 1;
    }
    if (exit_out) {
        if (WIFEXITED(status)) *exit_out = WEXITSTATUS(status);
        else if (WIFSIGNALED(status)) *exit_out = 128 + WTERMSIG(status);
        else *exit_out = -1;
    }
    free(ob.data); free(eb.data);
    return 0;
}
