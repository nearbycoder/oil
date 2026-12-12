// Oil supplies long option names without "--", empty values for switches,
// at most one positional pattern, and zero or more directory roots. All
// slices are consumed or copied immediately. Call finish even after an
// error: it returns the first failure and resets the single active search.
#define PCRE2_CODE_UNIT_WIDTH 8
#include <pcre2.h>
#include <grp.h>
#include <pthread.h>
#include <pwd.h>
#include <stdatomic.h>
#include <strings.h>
#include <time.h>

enum { OFD_MAX_WORKERS = 8 };
typedef struct ofd_pool ofd_pool;

typedef struct {
    char **items;
    size_t n, cap;
} ofd_strings;

typedef struct {
    size_t offset;
    o_bool directory;
} ofd_result;

typedef struct {
    char *data;
    size_t cap;
} ofd_buffer;

// Both buffers may move during descent. Keep offsets on the stack, and
// replace the absolute root with the requested spelling only for output.
typedef struct {
    ofd_buffer path, names;
    size_t *entries;
    size_t count, capacity;
    const char *display;
    size_t prefix, relative;
    ofd_pool *pool;
    unsigned readers;
} ofd_scan;

typedef enum { OFD_AUTO, OFD_ALWAYS, OFD_NEVER } ofd_when;

typedef struct {
    unsigned id;
    o_bool enabled, negate;
} ofd_identity;

enum {
    OFD_FILE = 1, OFD_DIR = 2, OFD_LINK = 4, OFD_SOCK = 8, OFD_PIPE = 16,
    OFD_BLOCK = 32, OFD_CHAR = 64, OFD_EXEC = 128, OFD_EMPTY = 256
};

// Higher-priority sources win even over a more local rule of a lower rank.
typedef enum {
    OFD_GLOBAL, OFD_CUSTOM, OFD_GIT_GLOBAL, OFD_GIT_EXCLUDE, OFD_GIT_IGNORE,
    OFD_IGNORE, OFD_FD_IGNORE, OFD_EXCLUDE
} ofd_source;

typedef struct ofd_rule {
    pcre2_code *glob;
    ofd_source source;
    size_t prefix;
    o_bool directory, include;
    struct ofd_rule *previous;
    atomic_uint refs;
} ofd_rule;

typedef struct {
    pcre2_code *regex;
    size_t length;
    o_bool ascii;
} ofd_extension;

typedef struct {
    o_bool git;
    ofd_rule *start, *rules;
} ofd_repo;

typedef struct ofd_detail ofd_detail;
typedef struct ofd_palette ofd_palette;
typedef struct ofd_command ofd_command;
static o_num ofd_command_word(o_bytes value, o_bool first, o_bool batch);

static struct {
    ofd_strings roots, patterns, extensions;
    char *format, *separator;
    ofd_when strip, hyperlink, color;
    ofd_palette *palette;
    o_bool nul, strip_set, hyperlink_set;
    ofd_strings excludes, custom, markers;
    unsigned workers;
    o_bool unrestricted, no_ignore, no_vcs, no_parent, no_require_git;
    char *base;
    o_bool glob, follow, same_fs, sized, stat_filter;
    ofd_identity user, group;
    struct timespec after, before;
    o_bool has_after, has_before;
    unsigned types;
    o_num min_size, max_size;
    o_bool positional, search_path, implicit, pattern, absolute, full_path, hidden, prune;
    o_bool fixed, exact, quiet, errors, min_set, max_set, exact_set, limit_set;
    int casing; // 0 smart, 1 sensitive, -1 insensitive
    o_num min_depth, max_depth, limit, found;
    _Atomic o_num status;
    atomic_bool stopped;
    pcre2_code **regex;
    ofd_extension *extension_filters;
    ofd_result *results;
    ofd_buffer output;
    size_t count, used;
    o_bool streaming;
    o_bool details, batch_set, detail_failed;
    o_num batch_size;
    ofd_detail *rows;
    size_t row_cap;
    ofd_command *commands, *last_command;
    o_bool exec_batch, exec_failed;
    size_t queued_bytes, batch_budget;
} ofd;

// Compiled patterns are shared. Captures, including the span used for
// --exact, belong to the thread making the match.
static _Thread_local pcre2_match_data *ofd_match;

static void ofd_init_match(void) {
    ofd_match = pcre2_match_data_create(1, NULL);
    if (!ofd_match)
        o_fail("could not allocate match data");
}

static o_num ofd_error(o_num status, const char *message) {
    o_num expected = 0;
    if (atomic_compare_exchange_strong(&ofd.status, &expected, status))
        fprintf(stderr, "ofd: %s\n", message);
    return ofd.status;
}

static void ofd_io_error(const char *path) {
    if (ofd.errors)
        fprintf(stderr, "ofd: %s: %s\n", path, strerror(errno));
}

static char *ofd_copy(o_bytes b) {
    if (b.n >= PTRDIFF_MAX || (b.n && memchr(b.p, 0, b.n))) {
        ofd_error(2, "invalid argument");
        return NULL;
    }
    char *s = o_resize(NULL, b.n + 1);
    if (b.n)
        memcpy(s, b.p, b.n);
    s[b.n] = 0;
    return s;
}

static void ofd_push(ofd_strings *list, char *s) {
    if (!s)
        return;
    if (list->n == list->cap) {
        if (list->cap >= PTRDIFF_MAX / sizeof(char *) / 2)
            o_fail("too many entries");
        list->cap = list->cap ? 2 * list->cap : 8;
        list->items = o_resize(list->items, list->cap * sizeof(char *));
    }
    list->items[list->n++] = s;
}

static void ofd_clear(ofd_strings *list) {
    for (size_t i = 0; i < list->n; i++)
        free(list->items[i]);
    free(list->items);
}

static char *ofd_join(const char *parent, const char *name) {
    size_t n = strlen(parent), m = strlen(name);
    if (n > PTRDIFF_MAX - m - 2)
        o_fail("path too long");
    char *s = o_resize(NULL, n + m + 2);
    memcpy(s, parent, n);
    if (n && parent[n - 1] != '/')
        s[n++] = '/';
    memcpy(s + n, name, m + 1);
    return s;
}

static void ofd_reserve(ofd_buffer *buf, size_t offset, size_t n) {
    if (n > PTRDIFF_MAX || offset > PTRDIFF_MAX - n)
        o_fail("path too long");
    size_t need = offset + n;
    if (need > buf->cap) {
        buf->cap = need > PTRDIFF_MAX / 2 ? need : need * 2;
        buf->data = o_resize(buf->data, buf->cap);
    }
}

static void ofd_store(ofd_buffer *buf, size_t offset, const char *s, size_t n) {
    ofd_reserve(buf, offset, n + 1);
    memcpy(buf->data + offset, s, n + 1);
}

static o_num o_fd_pattern(o_bytes pattern) {
    if (ofd.pattern)
        return ofd_error(2, "expected at most one positional pattern");
    ofd.pattern = 1;
    ofd_push(&ofd.patterns, ofd_copy(pattern));
    return ofd.status;
}

static o_num o_fd_input(o_bytes root) {
    if (!root.n || ofd.search_path)
        return ofd_error(2, "invalid or conflicting search path");
    ofd.positional = 1;
    ofd_push(&ofd.roots, ofd_copy(root));
    return ofd.status;
}

static o_num ofd_type(o_bytes value) {
    static const struct {
        const char *name;
        char letter;
        unsigned flag;
    } kinds[] = {
        {"file", 'f', OFD_FILE}, {"dir", 'd', OFD_DIR}, {"directory", 'd', OFD_DIR},
        {"symlink", 'l', OFD_LINK}, {"socket", 's', OFD_SOCK}, {"pipe", 'p', OFD_PIPE},
        {"block-device", 'b', OFD_BLOCK}, {"char-device", 'c', OFD_CHAR},
        {"executable", 'x', OFD_EXEC | OFD_FILE}, {"empty", 'e', OFD_EMPTY},
    };
    for (size_t i = 0; i < sizeof kinds / sizeof *kinds; i++) {
        if ((value.n == 1 && value.p[0] == kinds[i].letter) ||
            (value.n == strlen(kinds[i].name) && !memcmp(value.p, kinds[i].name, value.n))) {
            ofd.types |= kinds[i].flag;
            return 0;
        }
    }
    return ofd_error(2, "invalid file type");
}

static o_num ofd_size(o_bytes value) {
    int sign = o_byte_or(value, 0, 0);
    if (sign == '+' || sign == '-')
        value = o_skip(value, 1);
    size_t n = 0;
    while (n < value.n && value.p[n] >= '0' && value.p[n] <= '9')
        ++n;
    o_result num = o_parse_u64(o_take(value, n));
    o_bytes suffix = o_skip(value, n);
    if (!num.ok || !suffix.n || suffix.n > 3)
        return ofd_error(2, "invalid size");
    char unit[4] = {0};
    for (size_t i = 0; i < suffix.n; i++)
        unit[i] = suffix.p[i] | 32;
    if (strcmp(unit, "b")) {
        const char *units = "kmgt";
        const char *p = strchr(units, unit[0]);
        if (!p || (unit[1] && strcmp(unit + 1, "b") && strcmp(unit + 1, "i") &&
                   strcmp(unit + 1, "ib")))
            return ofd_error(2, "invalid size unit");
        for (const char *q = units; q <= p; q++) {
            num = o_checked_mul(num.value, unit[1] == 'i' ? 1024 : 1000);
            if (!num.ok)
                return ofd_error(2, "size overflow");
        }
    }
    if (!ofd.sized)
        ofd.max_size = ~0ULL;
    ofd.sized = 1;
    if (sign != '-' && num.value > ofd.min_size)
        ofd.min_size = num.value;
    if (sign != '+' && num.value < ofd.max_size)
        ofd.max_size = num.value;
    return 0;
}

static o_num ofd_owner(o_bytes value) {
    char *text = ofd_copy(value);
    if (!text)
        return ofd.status;
    char *fields[2] = {text, strchr(text, ':')};
    if (fields[1])
        *fields[1]++ = 0;
    for (int i = 0; i < 2; i++) {
        ofd_identity *filter = i ? &ofd.group : &ofd.user;
        char *s = fields[i];
        filter->enabled = s && *s;
        if (!filter->enabled)
            continue;
        filter->negate = *s == '!';
        s += filter->negate;
        const char *digits = s + (*s == '+');
        o_result id = o_parse_u64((o_bytes){(const unsigned char *)digits, strlen(digits)});
        if (id.ok && id.value <= UINT32_MAX)
            filter->id = id.value;
        else if (i) {
            struct group *gr = getgrnam(s);
            if (!gr)
                ofd_error(2, "invalid owner group");
            else
                filter->id = gr->gr_gid;
        } else {
            struct passwd *pw = getpwnam(s);
            if (!pw)
                ofd_error(2, "invalid owner user");
            else
                filter->id = pw->pw_uid;
        }
    }
    free(text);
    return ofd.status;
}

#include "dates.h"

static o_bool ofd_parse_time(const char *s, struct timespec *cutoff) {
    if (*s == '@') {
        s++;
        if (*s == '+')
            s++;
        o_result epoch = o_parse_u64((o_bytes){(const unsigned char *)s, strlen(s)});
        if (!epoch.ok || epoch.value > INT64_MAX)
            return 0;
        *cutoff = (struct timespec){epoch.value, 0};
        return 1;
    }
    return ofd_calendar(s, cutoff) || ofd_duration(s, cutoff);
}

static o_num o_fd_option(o_bytes name, o_bytes value) {
#define OFD_OPT(s) o_equal(name, O_BYTES(s))
    if (ofd.status)
        return ofd.status;
    if (!value.n && (OFD_OPT("base-directory") || OFD_OPT("ignore-file")))
        return ofd_error(2, "expected a nonempty path");
    if (OFD_OPT("exec") || OFD_OPT("exec-batch") || OFD_OPT("exec-arg"))
        return ofd_command_word(value, !OFD_OPT("exec-arg"), OFD_OPT("exec-batch"));
    if (OFD_OPT("type"))
        return ofd_type(value);
    if (OFD_OPT("size"))
        return ofd_size(value);
    if (OFD_OPT("owner"))
        return ofd_owner(value);
    o_bool before = OFD_OPT("changed-before") || OFD_OPT("change-older-than") || OFD_OPT("older");
    if (before || OFD_OPT("changed-within") || OFD_OPT("change-newer-than") ||
        OFD_OPT("newer") || OFD_OPT("changed-after")) {
        char *date = ofd_copy(value);
        if (!date)
            return ofd.status;
        o_bool ok = ofd_parse_time(date, before ? &ofd.before : &ofd.after);
        free(date);
        if (!ok)
            return ofd_error(1, "invalid date or duration");
        if (before)
            ofd.has_before = 1;
        else
            ofd.has_after = 1;
        return 0;
    }
    if (OFD_OPT("format") || OFD_OPT("path-separator")) {
        char **dest = OFD_OPT("format") ? &ofd.format : &ofd.separator;
        free(*dest);
        *dest = ofd_copy(value);
    } else if (OFD_OPT("strip-cwd-prefix") || OFD_OPT("hyperlink") || OFD_OPT("color")) {
        o_bool strip = OFD_OPT("strip-cwd-prefix");
        ofd_when when;
        if (o_equal(value, O_BYTES("always")) || (!value.n && strip))
            when = OFD_ALWAYS;
        else if (o_equal(value, O_BYTES("never")))
            when = OFD_NEVER;
        else if (o_equal(value, O_BYTES("auto")) || (!value.n && OFD_OPT("hyperlink")))
            when = OFD_AUTO;
        else
            return ofd_error(2, "expected auto, always or never");
        if (strip) {
            ofd.strip_set = 1;
            ofd.strip = when;
        } else if (OFD_OPT("hyperlink")) {
            ofd.hyperlink_set = 1;
            ofd.hyperlink = when;
        } else
            ofd.color = when;
    } else if (OFD_OPT("threads")) {
        o_num n = o_decimal_or(value, 0);
        if (!n)
            return ofd_error(2, "expected a positive worker count");
        ofd.workers = n < OFD_MAX_WORKERS ? (unsigned)n : OFD_MAX_WORKERS;
    } else if (OFD_OPT("exclude"))
        ofd_push(&ofd.excludes, ofd_copy(value));
    else if (OFD_OPT("ignore-file"))
        ofd_push(&ofd.custom, ofd_copy(value));
    else if (OFD_OPT("ignore-contain"))
        ofd_push(&ofd.markers, ofd_copy(value));
    else if (OFD_OPT("extension")) {
        while (value.n && value.p[0] == '.')
            value = o_skip(value, 1);
        ofd_push(&ofd.extensions, ofd_copy(value));
    } else if (OFD_OPT("and")) {
        ofd_push(&ofd.patterns, ofd_copy(value));
    } else if (OFD_OPT("search-path")) {
        if (!value.n || ofd.positional)
            return ofd_error(2, "invalid or conflicting search path");
        ofd.search_path = 1;
        ofd_push(&ofd.roots, ofd_copy(value));
    } else if (OFD_OPT("base-directory")) {
        free(ofd.base);
        ofd.base = ofd_copy(value);
    } else if (OFD_OPT("max-depth") || OFD_OPT("min-depth") || OFD_OPT("exact-depth") ||
               OFD_OPT("batch-size") ||
               OFD_OPT("max-results")) {
        if (value.n && value.p[0] == '+')
            value = o_skip(value, 1);
        o_result number = o_parse_u64(value);
        if (!number.ok)
            return ofd_error(2, "expected a nonnegative integer");
        if (OFD_OPT("batch-size")) {
            ofd.batch_set = 1;
            ofd.batch_size = number.value;
        } else if (OFD_OPT("max-results")) {
            ofd.limit_set = 1;
            ofd.limit = number.value;
        } else if (OFD_OPT("min-depth")) {
            ofd.min_set = 1;
            ofd.min_depth = number.value;
        } else {
            if (OFD_OPT("exact-depth")) {
                ofd.exact_set = 1;
                ofd.min_depth = number.value;
            } else
                ofd.max_set = 1;
            ofd.max_depth = number.value;
        }
    } else if (value.n)
        return ofd_error(2, "unsupported option or unexpected value");
    else if (OFD_OPT("case-sensitive"))
        ofd.casing = 1;
    else if (OFD_OPT("ignore-case"))
        ofd.casing = -1;
    else if (OFD_OPT("print0"))
        ofd.nul = 1;
    else if (OFD_OPT("list-details"))
        ofd.details = 1;
    else if (OFD_OPT("fixed-strings"))
        ofd.fixed = 1;
    else if (OFD_OPT("exact"))
        ofd.exact = 1;
    else if (OFD_OPT("glob") || OFD_OPT("regex"))
        ofd.glob = OFD_OPT("glob");
    else if (OFD_OPT("follow") || OFD_OPT("no-follow"))
        ofd.follow = OFD_OPT("follow");
    else if (OFD_OPT("one-file-system"))
        ofd.same_fs = 1;
    else if (OFD_OPT("full-path"))
        ofd.full_path = 1;
    else if (OFD_OPT("absolute-path") || OFD_OPT("relative-path"))
        ofd.absolute = OFD_OPT("absolute-path");
    else if (OFD_OPT("hidden") || OFD_OPT("no-hidden")) {
        ofd.hidden = OFD_OPT("hidden");
        if (!ofd.hidden)
            ofd.unrestricted = 0;
    } else if (OFD_OPT("unrestricted"))
        ofd.unrestricted = 1;
    else if (OFD_OPT("ignore") || OFD_OPT("no-ignore")) {
        ofd.no_ignore = OFD_OPT("no-ignore");
        if (!ofd.no_ignore)
            ofd.unrestricted = 0;
    } else if (OFD_OPT("ignore-vcs") || OFD_OPT("no-ignore-vcs"))
        ofd.no_vcs = OFD_OPT("no-ignore-vcs");
    else if (OFD_OPT("ignore-parent") || OFD_OPT("no-ignore-parent"))
        ofd.no_parent = OFD_OPT("no-ignore-parent");
    else if (OFD_OPT("require-git") || OFD_OPT("no-require-git"))
        ofd.no_require_git = OFD_OPT("no-require-git");
    else if (OFD_OPT("prune"))
        ofd.prune = 1;
    else if (OFD_OPT("show-errors"))
        ofd.errors = 1;
    else if (OFD_OPT("quiet") || OFD_OPT("has-results"))
        ofd.quiet = 1;
    else
        return ofd_error(2, "unsupported option");
#undef OFD_OPT
    return ofd.status;
}

static pcre2_code *ofd_compile(const char *expr, uint32_t flags, o_bool required) {
    int error;
    PCRE2_SIZE offset;
    pcre2_code *code = pcre2_compile((PCRE2_SPTR)expr, PCRE2_ZERO_TERMINATED, flags, &error,
                                    &offset, NULL);
    if (!code && required) {
        PCRE2_UCHAR message[256];
        pcre2_get_error_message(error, message, sizeof message);
        ofd_error(1, (char *)message);
    }
    return code;
}

// Globs are byte-oriented and anchored. A complete ** component can cross
// separators, including matching zero directories before the next component.
static pcre2_code *ofd_glob(const char *s, uint32_t flags, o_bool required) {
    size_t length = strlen(s);
    if (length > (PTRDIFF_MAX - 8) / 10)
        o_fail("glob too long");
    char *expr = o_resize(NULL, 10 * length + 8);
    char *out = stpcpy(expr, "\\A");
    size_t groups = 0;
    for (const char *p = s; *p; p++) {
        if (*p == '*') {
            if ((p == s || p[-1] == '/') && p[1] == '*' && (!p[2] || p[2] == '/')) {
                if (p[2]) {
                    out = stpcpy(out, "(?:.*/)?");
                    p += 2;
                } else {
                    out = stpcpy(out, ".*");
                    p++;
                }
            } else {
                out = stpcpy(out, "[^/]*");
                while (p[1] == '*')
                    ++p;
            }
        } else if (*p == '?')
            out = stpcpy(out, "[^/]");
        else if (*p == '[') {
            *out++ = '[';
            if (p[1] == '!' || p[1] == '^') {
                *out++ = '^';
                ++p;
            }
            if (p[1] == ']')
                *out++ = *++p;
            while (p[1] && p[1] != ']') {
                if (p[1] == '\\' || p[1] == '[')
                    *out++ = '\\';
                *out++ = *++p;
            }
            if (!p[1])
                goto malformed;
            *out++ = *++p;
        } else if (*p == '{') {
            groups++;
            out = stpcpy(out, "(?:");
        } else if (*p == '}') {
            if (!groups)
                goto malformed;
            groups--;
            *out++ = ')';
        } else if (*p == ',' && groups)
            *out++ = '|';
        else {
            if (*p == '\\' && !*++p)
                goto malformed;
            if (strchr("\\.^$|()[]{}*?+", *p))
                *out++ = '\\';
            *out++ = *p;
        }
    }
    if (groups)
        goto malformed;
    strcpy(out, "\\z");
    pcre2_code *code = ofd_compile(expr, flags | PCRE2_DOTALL, required);
    free(expr);
    return code;
malformed:
    free(expr);
    if (required)
        ofd_error(1, "invalid glob");
    return NULL;
}

static o_bool ofd_matches(pcre2_code *code, const char *s) {
    int rc = pcre2_match(code, (PCRE2_SPTR)s, strlen(s), 0, 0, ofd_match, NULL);
    if (rc < 0 && rc != PCRE2_ERROR_NOMATCH)
        ofd_error(1, "pattern matching failed");
    return rc >= 0;
}

#include "pattern.h"

static o_bool ofd_ascii(const char *s) {
    for (; *s; s++)
        if ((unsigned char)*s >= 128)
            return 0;
    return 1;
}

static void ofd_prepare_extensions(uint32_t utf) {
    ofd.extension_filters = calloc(ofd.extensions.n, sizeof(*ofd.extension_filters));
    if (!ofd.extension_filters)
        o_fail("could not allocate extension filters");
    for (size_t i = 0; !ofd.status && i < ofd.extensions.n; i++) {
        const char *ext = ofd.extensions.items[i];
        size_t n = strlen(ext);
        ofd_extension *filter = &ofd.extension_filters[i];
        filter->length = n;
        filter->ascii = ofd_ascii(ext);
        if (n > (PTRDIFF_MAX - 6) / 2)
            o_fail("extension too long");
        // One character must precede the dot. Keep extensions literal and
        // Unicode case-insensitive, independently of the pattern's casing.
        char *expr = o_resize(NULL, n * 2 + 6), *out = stpcpy(expr, ".\\.");
        for (; *ext; ++ext) {
            if (strchr("\\.^$|()[]{}*?+", *ext))
                *out++ = '\\';
            *out++ = *ext;
        }
        strcpy(out, "\\z");
        filter->regex = ofd_compile(expr, utf | PCRE2_CASELESS, 1);
        free(expr);
    }
}

static o_bool ofd_extension_matches(const char *name, size_t n) {
    for (size_t i = 0; i < ofd.extensions.n; i++) {
        const ofd_extension *filter = &ofd.extension_filters[i];
        size_t m = filter->length;
        if (filter->ascii) {
            // Unicode case folding may expand an ASCII suffix in bytes
            // (long s, Kelvin sign), but cannot make it shorter. Only
            // inspect the suffix and the character before its literal dot.
            if (n < m + 2)
                continue;
            const char *suffix = name + n - m;
            if (suffix[-1] == '.' && !strcasecmp(suffix, ofd.extensions.items[i])) {
                if ((unsigned char)suffix[-2] < 128) {
                    if (suffix[-2] != '\n')
                        return 1;
                    continue;
                }
            } else if (ofd_ascii(suffix))
                continue;
        }
        // Leave Unicode and malformed sequences around the dot to PCRE2.
        if (ofd_matches(filter->regex, name))
            return 1;
    }
    return 0;
}

static void ofd_prepare(void) {
    if (ofd.fixed + ofd.exact + ofd.glob > 1 || (ofd.limit_set && ofd.quiet) ||
        (ofd.details && (ofd.format || ofd.nul || ofd.absolute || ofd.limit_set || ofd.quiet)) ||
        (ofd.prune && (ofd.exact_set || ofd.sized)) ||
        (ofd.commands && (ofd.quiet || ofd.limit_set || ofd.details)) ||
        (ofd.batch_set && !ofd.commands && !ofd.details && !ofd.quiet && !ofd.limit_set) ||
        (ofd.roots.n && ofd.strip_set) ||
        (ofd.exact_set && (ofd.min_set || ofd.max_set))) {
        ofd_error(2, "conflicting options");
        return;
    }
    if (!ofd.max_set && !ofd.exact_set)
        ofd.max_depth = ~0ULL;
    if (ofd.unrestricted)
        ofd.hidden = ofd.no_ignore = 1;
    if ((ofd.types & OFD_EMPTY) && !(ofd.types & (OFD_FILE | OFD_DIR)))
        ofd.types |= OFD_FILE | OFD_DIR;
    ofd.stat_filter = ofd.user.enabled || ofd.group.enabled || ofd.has_before || ofd.has_after ||
                      ofd.sized || (ofd.types & OFD_EMPTY);
    if (ofd.exact && !ofd.pattern)
        ofd_push(&ofd.patterns, ofd_join("", ""));
    if (!ofd.exact) {
        // A positional empty pattern permits explicit roots. Drop match-all
        // clauses once instead of walking them for each directory entry.
        size_t kept = 0;
        for (size_t i = 0; i < ofd.patterns.n; i++) {
            char *s = ofd.patterns.items[i];
            if (*s)
                ofd.patterns.items[kept++] = s;
            else
                free(s);
        }
        ofd.patterns.n = kept;
    }
    ofd_init_match();
    uint32_t utf = PCRE2_UTF | PCRE2_MATCH_INVALID_UTF;
    if (ofd.extensions.n)
        ofd_prepare_extensions(utf);
    if (!ofd.patterns.n || ofd.status)
        return;
    // One smart-case decision applies to the entire conjunction.
    int casing = ofd.casing;
    pcre2_code *upper = ofd_compile("\\p{Lu}", utf, 1);
    if (!upper)
        return;
    for (size_t i = 0; i < ofd.patterns.n; i++) {
        const char *s = ofd.patterns.items[i];
        if (!ofd.full_path && strchr(s, '/'))
            ofd_error(1, "use --full-path to match paths containing '/'");
        if (!casing && ofd_smart_case(upper, s))
            casing = 1;
    }
    pcre2_code_free(upper);
    uint32_t flags = casing == 1 ? 0 : PCRE2_CASELESS;
    ofd.regex = calloc(ofd.patterns.n, sizeof(*ofd.regex));
    if (!ofd.regex)
        o_fail("could not allocate patterns");
    for (size_t i = 0; !ofd.status && i < ofd.patterns.n; i++) {
        const char *s = ofd.patterns.items[i];
        if (ofd.glob)
            ofd.regex[i] = ofd_glob(s, flags, 1);
        else if (ofd.fixed || ofd.exact)
            ofd.regex[i] = ofd_compile(s, flags | utf | PCRE2_LITERAL, 1);
        else
            ofd.regex[i] = ofd_compile_regex(s, flags);
    }
}

static o_bool ofd_empty_dir(const char *path) {
    DIR *dir = opendir(path);
    if (!dir) {
        ofd_io_error(path);
        return 0;
    }
    struct dirent *entry;
    errno = 0;
    while ((entry = readdir(dir)))
        if (strcmp(entry->d_name, ".") && strcmp(entry->d_name, ".."))
            break;
    o_bool empty = !entry && !errno;
    closedir(dir);
    return empty;
}

static unsigned ofd_kind(unsigned char kind) {
    switch (kind) {
    case DT_REG: return OFD_FILE;
    case DT_DIR: return OFD_DIR;
    case DT_LNK: return OFD_LINK;
    case DT_FIFO: return OFD_PIPE;
    case DT_SOCK: return OFD_SOCK;
    case DT_BLK: return OFD_BLOCK;
    case DT_CHR: return OFD_CHAR;
    default: return 0;
    }
}

static o_bool ofd_metadata(const char *path, unsigned type, const struct stat *st) {
    if ((ofd.sized && type != OFD_FILE && type != OFD_LINK) ||
        ((ofd.types & OFD_EMPTY) && type != OFD_FILE && type != OFD_DIR))
        return 0;
    // Reuse any earlier traversal lookup, including a followed link's target.
    struct stat file;
    if (!st) {
        if (ofd.follow ? stat(path, &file) : lstat(path, &file)) {
            ofd_io_error(path);
            return 0;
        }
        st = &file;
    }
    if ((ofd.user.enabled && (st->st_uid == ofd.user.id) == ofd.user.negate) ||
        (ofd.group.enabled && (st->st_gid == ofd.group.id) == ofd.group.negate))
        return 0;
    if ((ofd.has_before && ofd_time_compare(st->st_mtim, ofd.before) >= 0) ||
        (ofd.has_after && ofd_time_compare(st->st_mtim, ofd.after) <= 0))
        return 0;
    if ((ofd.types & OFD_EMPTY) && !(type == OFD_FILE ? st->st_size == 0 : ofd_empty_dir(path)))
        return 0;
    if (ofd.sized) {
        struct stat target;
        if (type == OFD_LINK && (stat(path, &target) || !S_ISREG(target.st_mode)))
            return 0;
        if ((o_num)st->st_size < ofd.min_size || (o_num)st->st_size > ofd.max_size)
            return 0;
    }
    return 1;
}

static o_bool ofd_matches_patterns(const char *s) {
    for (size_t i = 0; i < ofd.patterns.n; i++) {
        if (!ofd_matches(ofd.regex[i], s))
            return 0;
        if (ofd.exact) {
            PCRE2_SIZE *span = pcre2_get_ovector_pointer(ofd_match);
            if (span[0] || s[span[1]])
                return 0;
        }
    }
    return 1;
}

static o_bool ofd_selected(const char *name, const char *path, unsigned type,
                          const struct stat *st) {
    if (ofd.types && !(type & ofd.types))
        return 0;
    if (ofd.patterns.n && !ofd_matches_patterns(ofd.full_path ? path : name))
        return 0;
    if ((ofd.types & OFD_EXEC) && access(path, X_OK))
        return 0;
    return !ofd.stat_filter || ofd_metadata(path, type, st);
}

// Compare path components so a subtree stays next to its parent.
static int ofd_compare(const void *left, const void *right) {
    const unsigned char *base = (const unsigned char *)ofd.output.data;
    const unsigned char *a = base + ((const ofd_result *)left)->offset;
    const unsigned char *b = base + ((const ofd_result *)right)->offset;
    while (*a && *a == *b) {
        ++a;
        ++b;
    }
    if (!*a || !*b)
        return *a - *b;
    return *a == '/' ? -1 : *b == '/' ? 1 : *a - *b;
}

// Consume a UTF-8 sequence or the maximal valid prefix of a malformed
// sequence. Never skip the following valid character on a decoding error.
static o_bool ofd_multibyte(unsigned char c, const char *s, size_t n, size_t *i) {
    if (c < 0xc2 || c > 0xf4)
        return 0;
    unsigned extra = c < 0xe0 ? 1 : c < 0xf0 ? 2 : 3;
    // Exclude overlong sequences, surrogates and values above U+10FFFF.
    unsigned lo = c == 0xe0 ? 0xa0 : c == 0xf0 ? 0x90 : 0x80;
    unsigned hi = c == 0xed ? 0x9f : c == 0xf4 ? 0x8f : 0xbf;
    if (*i >= n || (unsigned char)s[*i] < lo || (unsigned char)s[*i] > hi)
        return 0;
    ++*i;
    while (--extra && *i < n && (s[*i] & 0xc0) == 0x80)
        ++*i;
    return !extra;
}

// A template renders either to stdout or into a single bounded argv
// element. No expansion is ever reparsed as template syntax or options.
typedef struct {
    ofd_buffer bytes;
    size_t length, limit;
} ofd_argument;

static void ofd_write(ofd_argument *arg, const char *s, size_t n) {
    if (!arg) {
        fwrite(s, 1, n, stdout);
        return;
    }
    if (ofd.status)
        return;
    if (n > arg->limit - arg->length) {
        ofd_error(1, "expanded argument exceeds the command size limit");
        return;
    }
    ofd_reserve(&arg->bytes, arg->length, n + 1);
    memcpy(arg->bytes.data + arg->length, s, n);
    arg->length += n;
}

static void ofd_substitute(ofd_argument *arg, const char *s, size_t n) {
    if (!ofd.separator && (arg || (!ofd.format && !ofd.palette))) {
        ofd_write(arg, s, n);
        return;
    }
    // fd renders formatted paths as text, replacing each ill-formed UTF-8
    // sequence once. Preserve original bytes in command arguments and URLs.
    size_t start = 0;
    for (size_t i = 0; i < n;) {
        size_t at = i;
        unsigned char c = s[i++];
        if (c < 0x80) {
            if (c != '/' || !ofd.separator)
                continue;
            // Formatted substitutions with a custom separator iterate
            // path components. Plain output replaces each literal slash.
            if (arg || ofd.format) {
                while (i < n) {
                    if (s[i] == '/')
                        ++i;
                    else if (s[i] == '.' && i + 1 < n && s[i + 1] == '/')
                        i += 2;
                    else
                        break;
                }
            }
        } else if (arg || ofd_multibyte(c, s, n, &i))
            continue;
        ofd_write(arg, s + start, at - start);
        if (c == '/')
            ofd_write(arg, ofd.separator, strlen(ofd.separator));
        else
            ofd_write(arg, "\xef\xbf\xbd", 3);
        start = i;
    }
    ofd_write(arg, s + start, n - start);
}

static void ofd_write_path(const char *s, size_t n) {
    ofd_substitute(NULL, s, n);
}

// Paths supplied by the caller keep their spelling in {}. The parent and
// stem placeholders discard trailing separators and dot components, while
// preserving internal spellings such as "dir//nested" and "..".
static const char *ofd_parent_end(const char *path, const char *slash) {
    if (!slash)
        return path;
    const char *end = slash;
    while (end > path) {
        if (end[-1] == '/')
            end--;
        else if (end[-1] == '.' && end - path > 1 && end[-2] == '/')
            end -= 2;
        else
            break;
    }
    return end == path && *path == '/' ? path + 1 : end;
}

static const char *ofd_skip_dots(const char *path) {
    while (path[0] == '.' && path[1] == '/') {
        path += 2;
        while (*path == '/')
            path++;
    }
    return path;
}

// Return one literal byte or one placeholder, consuming doubled braces
// before considering substitutions. This also identifies dynamic argv slots.
enum { OFD_PATH = 256, OFD_NAME, OFD_PARENT, OFD_STEM, OFD_NAME_STEM };

static unsigned ofd_token(const char **position) {
    const char *p = *position;
    unsigned char c = *p;
    if ((c == '{' || c == '}') && p[1] == c) {
        *position = p + 2;
        return c;
    }
    if (c == '{') {
        static const char *const tokens[] = {"{}", "{/}", "{//}", "{.}", "{/.}"};
        for (size_t i = 0; i < sizeof tokens / sizeof *tokens; i++) {
            size_t n = strlen(tokens[i]);
            if (!strncmp(p, tokens[i], n) && p[n] != '}') {
                *position = p + n;
                return OFD_PATH + i;
            }
        }
    }
    *position = p + 1;
    return c;
}

static void ofd_expand(const char *format, const char *path, ofd_argument *arg) {
    const char *slash = strrchr(path, '/');
    const char *name = slash ? slash + 1 : path;
    const char *dot = strrchr(name, '.');
    const char *end = name + strlen(name);
    const char *stem_end = dot && dot != name ? dot : end;
    o_bool dot_stem = stem_end == name + 1 && *name == '.';
    const char *parent = ofd_parent_end(path, slash);
    const char *stem = ofd_skip_dots(path);
    o_bool omit_dot = dot_stem && (ofd.separator || path != stem || parent <= stem);
    for (const char *p = format; *p && !ofd.status;) {
        unsigned token = ofd_token(&p);
        switch (token) {
        case OFD_PATH:
            ofd_substitute(arg, path, end - path);
            break;
        case OFD_NAME:
            ofd_substitute(arg, name, end - name);
            break;
        case OFD_PARENT:
            if (!slash)
                ofd_write(arg, ".", 1);
            else
                ofd_substitute(arg, path, parent - path);
            break;
        case OFD_STEM:
            if (parent > stem) {
                ofd_substitute(arg, stem, parent - stem);
                if (parent[-1] != '/' && !omit_dot)
                    ofd_substitute(arg, "/", 1);
            }
            if (!omit_dot)
                ofd_substitute(arg, name, stem_end - name);
            break;
        case OFD_NAME_STEM:
            if (!dot_stem)
                ofd_substitute(arg, name, stem_end - name);
            break;
        default: {
            char c = token;
            if (arg)
                ofd_write(arg, &c, 1);
            else
                putchar(token);
        }
        }
    }
}

// The limit includes the trailing NUL, even for an empty argument.
static char *ofd_expand_arg(const char *format, const char *path, size_t limit) {
    if (!limit) {
        ofd_error(1, "no room for command argument");
        return NULL;
    }
    ofd_argument arg = {.limit = limit - 1};
    ofd_expand(format, path, &arg);
    if (ofd.status) {
        free(arg.bytes.data);
        return NULL;
    }
    ofd_reserve(&arg.bytes, arg.length, 1);
    arg.bytes.data[arg.length] = 0;
    return arg.bytes.data;
}

static void ofd_link(const char *path) {
    char host[256] = {0};
    if (gethostname(host, sizeof host - 1))
        host[0] = 0;
    printf("\033]8;;file://%s", host);
    for (const unsigned char *p = (const unsigned char *)path; *p; p++) {
        if ((*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') ||
            (*p >= '0' && *p <= '9') || strchr("/:-._~", *p))
            putchar(*p);
        else
            printf("%%%02X", (unsigned)*p);
    }
    fputs("\033\\", stdout);
}

#include "colors.h"

static void ofd_print(const char *path, const char *physical, o_bool directory) {
    // Preserve the protective ./ on option-like names, even when stripping
    // it elsewhere. Prefix after sorting so it cannot change path order.
    char *safe = ofd.implicit && path[0] == '-' ? ofd_join(".", path) : NULL;
    const char *display = safe ? safe : path;
    if (ofd.hyperlink == OFD_ALWAYS)
        ofd_link(physical);
    if (ofd.format)
        ofd_expand(ofd.format, display, NULL);
    else if (ofd.palette)
        ofd_color_path(display, physical, directory);
    else {
        ofd_write_path(display, strlen(display));
        if (directory)
            ofd_write_path("/", 1);
    }
    if (ofd.hyperlink == OFD_ALWAYS)
        fputs("\033]8;;\033\\", stdout);
    putchar(ofd.nul ? 0 : '\n');
    free(safe);
    if (ferror(stdout))
        ofd_error(1, "stdout write failed");
}

// Keep the first thousand names until we know whether to sort them. On
// result 1001 fd switches permanently to discovery order, including these.
static void ofd_flush_results(void) {
    if (!ofd.streaming && ofd.count > 1)
        qsort(ofd.results, ofd.count, sizeof(*ofd.results), ofd_compare);
    for (size_t i = 0; i < ofd.count && !ofd.status; i++) {
        ofd_result r = ofd.results[i];
        const char *path = ofd.output.data + r.offset;
        const char *physical = ofd.hyperlink == OFD_ALWAYS || ofd.palette
                             ? path + strlen(path) + 1 : NULL;
        ofd_print(path, physical, r.directory);
    }
    ofd.count = ofd.used = 0;
}

static void ofd_flush_bytes(void) {
    if (ofd.used && (fwrite(ofd.output.data, 1, ofd.used, stdout) != ofd.used || ferror(stdout)))
        ofd_error(1, "stdout write failed");
    ofd.used = 0;
}

#include "details.h"
#include "commands.h"

static void ofd_record_one(const ofd_scan *scan, size_t start_name, const char *name, size_t bytes,
                           o_bool directory) {
    ofd.found++;
    if (ofd.quiet || ofd.found == ofd.limit)
        ofd.stopped = 1;
    if (ofd.quiet)
        return;
    if (ofd.commands) {
        ofd_execute(scan);
        return;
    }
    if (ofd.details) {
        ofd_add_detail(scan);
        return;
    }
    enum { limit = 1000 };
    if (!ofd.results)
        ofd.results = o_resize(NULL, limit * sizeof(*ofd.results));
    if (ofd.count == limit) {
        ofd.streaming = 1;
        ofd_flush_results();
        if (ofd.status)
            return;
    }
    // Store display names consecutively. After the switch the same storage
    // holds complete plain records for bulk writes, or one formatted path.
    const char *suffix = scan->path.data + scan->relative;
    size_t length = start_name + bytes;
    size_t n = length - scan->relative;
    size_t parent = start_name - scan->relative;
    o_bool physical = ofd.hyperlink == OFD_ALWAYS || ofd.palette;
    o_bool plain = ofd.streaming && !ofd.format && !ofd.separator && !physical;
    size_t start = ofd.used;
    // Reserve space for an optional "./", a directory slash and a delimiter.
    if (n > PTRDIFF_MAX - 4 || scan->prefix > PTRDIFF_MAX - n - 4)
        o_fail("path too long");
    ofd_reserve(&ofd.output, start, scan->prefix + n + 4);
    char *path = ofd.output.data + start;
    char *p = path;
    if (plain && ofd.implicit && !scan->prefix && (parent ? suffix[0] : name[0]) == '-') {
        *p++ = '.';
        *p++ = '/';
    }
    memcpy(p, scan->display, scan->prefix);
    p += scan->prefix;
    if (parent)
        memcpy(p, suffix, parent);
    memcpy(p + parent, name, bytes);
    p += n;
    if (plain) {
        if (directory)
            *p++ = '/';
        *p++ = ofd.nul ? 0 : '\n';
        ofd.used = p - ofd.output.data;
        if (ofd.used >= BUFSIZ)
            ofd_flush_bytes();
    } else {
        *p = 0;
        if (ofd.streaming) {
            ofd_print(path, scan->path.data, directory);
            return;
        }
        ofd.results[ofd.count++] = (ofd_result){start, directory};
        ofd.used = p + 1 - ofd.output.data;
        if (physical) {
            ofd_store(&ofd.output, ofd.used, scan->path.data, length);
            ofd.used += length + 1;
        }
    }
}

static o_bool ofd_done(void) {
    return ofd.status || ofd.stopped;
}

// Reserve the result and write it under the same lock. A worker that
// matched just as another reached the limit must not emit an extra row.
static void ofd_record(const ofd_scan *scan, size_t start_name, const char *name, size_t bytes,
                       o_bool directory) {
    static pthread_mutex_t output = PTHREAD_MUTEX_INITIALIZER;
    if (!scan->pool) {
        ofd_record_one(scan, start_name, name, bytes, directory);
        return;
    }
    pthread_mutex_lock(&output);
    if (!ofd_done())
        ofd_record_one(scan, start_name, name, bytes, directory);
    pthread_mutex_unlock(&output);
}

// A branch owns one reference to the newest rule. Adding a rule moves
// that reference into its previous link. A queued branch can therefore
// outlive the directory that read its ignores without copying any regex.
static void ofd_retain_rules(ofd_repo repo) {
    if (repo.rules)
        atomic_fetch_add_explicit(&repo.rules->refs, 1, memory_order_relaxed);
}

static void ofd_release_rules(ofd_repo repo) {
    ofd_rule *r = repo.rules;
    while (r && atomic_fetch_sub(&r->refs, 1) == 1) {
        ofd_rule *previous = r->previous;
        pcre2_code_free(r->glob);
        free(r);
        r = previous;
    }
}

// A rule with no slash matches a basename at any level. Otherwise prefix
// indexes the path just after the directory that supplied the rule.
static void ofd_add_rule(ofd_repo *repo, char *line, ofd_source source, const char *base) {
    o_bool exclude = source == OFD_EXCLUDE;
    if (!exclude && *line == '#')
        return;
    o_bool include = !exclude && *line == '!';
    line += include;
    size_t n = strlen(line);
    while (n && line[n - 1] == ' ' && (n == 1 || line[n - 2] != '\\'))
        line[--n] = 0;
    o_bool directory = n && line[n - 1] == '/';
    if (directory)
        line[--n] = 0;
    if (include && !directory && !n)
        line = "*";  // A bare negation whitelists all names at this level and below.
    else if (!n)
        return;
    size_t prefix = 0;
    if (strchr(line, '/')) {
        prefix = strlen(base);
        if (base[prefix - 1] != '/')
            ++prefix;
        if (*line == '/')
            ++line;
    }
    pcre2_code *glob = ofd_glob(line, 0, exclude);
    if (!glob) {
        if (!exclude && (ofd.errors || source == OFD_CUSTOM))
            fprintf(stderr, "ofd: invalid ignore pattern: %s\n", line);
        return;
    }
    ofd_rule *rule = o_resize(NULL, sizeof(*rule));
    *rule = (ofd_rule){glob, source, prefix, directory, include, repo->rules, 1};
    repo->rules = rule;
}

static void ofd_read_rules(ofd_repo *repo, const char *directory, const char *name,
                           ofd_source source, const char *base) {
    char *path = ofd_join(*name == '/' ? "" : directory, name);
    // An ignore file can itself be a FIFO. Never wait for a writer.
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    struct stat st;
    FILE *in = NULL;
    if (fd >= 0 && !fstat(fd, &st) && S_ISREG(st.st_mode))
        in = fdopen(fd, "r");
    if (!in) {
        if (source == OFD_CUSTOM || (ofd.errors && fd < 0 && errno != ENOENT))
            fprintf(stderr, "ofd: cannot read ignore file: %s\n", path);
        if (fd >= 0)
            close(fd);
    } else {
        char *line = NULL;
        size_t size = 0;
        ssize_t n;
        o_bool first = 1;
        while ((n = getline(&line, &size, in)) >= 0) {
            if (n && line[n - 1] == '\n')
                line[--n] = 0;
            if (n && line[n - 1] == '\r')
                line[--n] = 0;
            size_t skip = first && n >= 3 && !memcmp(line, "\xef\xbb\xbf", 3) ? 3 : 0;
            first = 0;
            if (!memchr(line, 0, n))
                ofd_add_rule(repo, line + skip, source, base);
        }
        if (ferror(in))
            ofd_io_error(path);
        free(line);
        fclose(in);
    }
    free(path);
}

static o_bool ofd_exists(const char *dir, const char *name) {
    char *path = ofd_join(*name == '/' ? "" : dir, name);
    o_bool exists = !access(path, F_OK);
    free(path);
    return exists;
}

static o_bool ofd_marked(const char *dir) {
    for (size_t i = 0; i < ofd.markers.n; i++)
        if (ofd_exists(dir, ofd.markers.items[i]))
            return 1;
    return 0;
}

// A linked checkout can point at a shared info/exclude through two small
// metadata files. Never block on a FIFO or accept a truncated pathname.
static char *ofd_git_path(const char *dir, const char *marker, const char *prefix) {
    char *path = ofd_join(dir, marker);
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW);
    free(path);
    if (fd < 0)
        return NULL;
    struct stat st;
    char buf[4096];
    ssize_t n = 0;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_size > 0 &&
        (size_t)st.st_size < sizeof buf)
        n = read(fd, buf, sizeof buf);
    close(fd);
    size_t start = strlen(prefix);
    if (n <= 0 || n != st.st_size || (size_t)n >= sizeof buf || (size_t)n <= start ||
        memcmp(buf, prefix, start) || memchr(buf, 0, n))
        return NULL;
    buf[n] = 0;
    buf[strcspn(buf, "\r\n")] = 0;
    if (!buf[start])
        return NULL;
    const char *base = ofd.base ? ofd.base : ".";
    if (!start && buf[0] == '.')
        base = dir;
    return ofd_join(buf[start] == '/' ? "" : base, buf + start);
}

static void ofd_git_excludes(ofd_repo *repo, const char *dir) {
    // fd resolves a relative gitdir against its working directory. The
    // dot-relative commondir entries are relative to the metadata directory.
    char *meta = ofd.no_require_git ? NULL : ofd_git_path(dir, ".git", "gitdir: ");
    if (!meta) {
        ofd_read_rules(repo, dir, ".git/info/exclude", OFD_GIT_EXCLUDE, dir);
        return;
    }
    char *common = ofd_git_path(meta, "commondir", "");
    if (common) {
        ofd_read_rules(repo, common, "info/exclude", OFD_GIT_EXCLUDE, dir);
        free(common);
    }
    free(meta);
}

static void ofd_local_rules(const char *dir, ofd_repo *repo, o_bool parent) {
    if (ofd.no_ignore)
        return;
    o_bool load = !parent || !ofd.no_parent;
    if (!ofd.no_vcs) {
        if (ofd_exists(dir, ".git")) {
            repo->git = 1;
            repo->start = ofd.no_require_git ? NULL : repo->rules;
            if (load)
                ofd_git_excludes(repo, dir);
        }
        if (load && (repo->git || ofd.no_require_git))
            ofd_read_rules(repo, dir, ".gitignore", OFD_GIT_IGNORE, dir);
    }
    if (load) {
        ofd_read_rules(repo, dir, ".ignore", OFD_IGNORE, dir);
        ofd_read_rules(repo, dir, ".fdignore", OFD_FD_IGNORE, dir);
    }
}

static o_bool ofd_under(const char *path, const char *base) {
    size_t n = strlen(base);
    return !strncmp(path, base, n) && (base[n - 1] == '/' || !path[n] || path[n] == '/');
}

static ofd_repo ofd_root_rules(const char *base, const char *root, const char *first) {
    ofd_repo repo = {0};
    if (!ofd.no_ignore) {
        const char *xdg = getenv("XDG_CONFIG_HOME"), *home = getenv("HOME");
        if ((xdg && *xdg) || (home && *home)) {
            char *config = xdg && *xdg ? ofd_join("", xdg) : ofd_join(home, ".config");
            ofd_read_rules(&repo, config, "fd/ignore", OFD_GLOBAL, root);
            if (!ofd.no_vcs)
                ofd_read_rules(&repo, config, "git/ignore", OFD_GIT_GLOBAL, root);
            free(config);
        }
        // Load ancestors from the filesystem root downward. Detect Git even
        // with --no-ignore-parent so the search root's own rules still apply.
        char *dir = ofd_join("", root);
        for (char *p = dir + 1; *p; p++) {
            if (p == dir + 1 || p[-1] == '/') {
                char saved = *p;
                *p = 0;
                ofd_local_rules(dir, &repo, 1);
                *p = saved;
            }
        }
        free(dir);
    }
    const char *cwd = ofd_under(root, base) ? base : "/";
    for (size_t i = 0; i < ofd.custom.n; i++)
        ofd_read_rules(&repo, base, ofd.custom.items[i], OFD_CUSTOM, cwd);
    // fd anchors command-line overrides to the first search directory.
    const char *anchor = ofd_under(root, first) ? first : cwd;
    for (size_t i = 0; i < ofd.excludes.n; i++) {
        const char *s = ofd.excludes.items[i];
        char *pattern = ofd_join("", *s ? s : "*");
        ofd_add_rule(&repo, pattern, OFD_EXCLUDE, anchor);
        free(pattern);
    }
    return repo;
}

static o_bool ofd_ignored(const char *name, const char *path, o_bool directory, ofd_repo repo) {
    const ofd_rule *winner = NULL;
    o_bool outside = 0;
    for (const ofd_rule *r = repo.rules; r; r = r->previous) {
        if (r == repo.start)
            outside = 1;
        if ((r->directory && !directory) || (winner && winner->source >= r->source))
            continue;
        if (r->source == OFD_GIT_GLOBAL && !repo.git && !ofd.no_require_git)
            continue;
        if ((r->source == OFD_GIT_IGNORE || r->source == OFD_GIT_EXCLUDE) && outside)
            continue;
        if (ofd_matches(r->glob, r->prefix ? path + r->prefix : name)) {
            winner = r;
            if (r->source == OFD_EXCLUDE)
                break;
        }
    }
    if (winner)
        return !winner->include;
    return !ofd.hidden && name[0] == '.';
}

typedef struct ofd_dir {
    const struct ofd_dir *parent;
    dev_t device;
    ino_t inode;
} ofd_dir;

// Check only the current ancestry. A second alias of a directory is a valid
// search result and has its own path for filtering and reporting.
static o_bool ofd_stat(const char *path, const ofd_dir *parent, struct stat *st) {
    if (!ofd.follow)
        return !lstat(path, st);
    if (stat(path, st))
        return 0;
    if (S_ISDIR(st->st_mode))
        for (const ofd_dir *p = parent; p; p = p->parent)
            if (p->device == st->st_dev && p->inode == st->st_ino) {
                errno = ELOOP;
                return 0;
            }
    return 1;
}

static const char *ofd_child_path(ofd_scan *scan, size_t start, const char *name, size_t n) {
    ofd_store(&scan->path, start, name, n);
    scan->path.data[start - 1] = '/';
    return scan->path.data;
}

// With -L, fd reports dangling links as it reads the directory, before
// visiting the queued entries. Those errors have no traversal depth and
// never enter the walker's hidden/ignore checks.
static o_bool ofd_dangling(ofd_scan *scan, int fd, struct dirent64 *entry, size_t length) {
    const char *name = entry->d_name;
    struct stat st;
    if (!fstatat(fd, name, &st, 0)) {
        entry->d_type = IFTODT(st.st_mode);
        return 0;
    }
    if (errno != ENOENT || fstatat(fd, name, &st, AT_SYMLINK_NOFOLLOW) || !S_ISLNK(st.st_mode))
        return 0;
    size_t n = strlen(name);
    if (!ofd.min_set && !ofd.exact_set && (!ofd.extensions.n || ofd_extension_matches(name, n))) {
        size_t start = length + (scan->path.data[length - 1] != '/');
        const char *path = ofd_child_path(scan, start, name, n);
        if (ofd_selected(name, path, OFD_LINK, &st))
            ofd_record(scan, start, name, n, 0);
        scan->path.data[length] = 0;
    }
    return 1;
}

#include "jobs.h"

// Read directly into the pending stack. Record offsets survive growth, and
// descent can reuse all storage from the popped entry onward.
static o_bool ofd_read_directory(ofd_scan *scan, int fd, size_t offset, size_t length) {
    enum { chunk = 32768 };
    o_bool follow = ofd.follow;
    size_t begin = offset;
    while (!ofd_done()) {
        ofd_reserve(&scan->names, offset, chunk);
        ssize_t bytes = getdents64(fd, scan->names.data + offset, chunk);
        if (bytes <= 0) {
            if (bytes < 0 && errno == EINTR)
                continue;
            if (bytes < 0 && errno != ENOENT)
                ofd_io_error(scan->path.data);
            return 0;
        }
        size_t end = offset + bytes;
        while (offset < end) {
            size_t pos = offset;
            struct dirent64 *entry = (void *)(scan->names.data + pos);
            offset += entry->d_reclen;
            const char *s = entry->d_name;
            if (s[0] == '.' && (!s[1] || (s[1] == '.' && !s[2])))
                continue;
            if (follow && (entry->d_type == DT_LNK || entry->d_type == DT_UNKNOWN) &&
                ofd_dangling(scan, fd, entry, length)) {
                if (ofd_done())
                    return 0;
                continue;
            }
            if (scan->count == scan->capacity) {
                if (scan->capacity >= PTRDIFF_MAX / sizeof(size_t) / 2)
                    o_fail("too many entries");
                scan->capacity = scan->capacity ? scan->capacity * 2 : 64;
                scan->entries = o_resize(scan->entries, scan->capacity * sizeof(size_t));
            }
            scan->entries[scan->count++] = pos;
        }
        // Serial discovery needs reverse order over the entire directory.
        // Parallel workers can reuse a window of at most two chunks while
        // there is a spare descriptor for the suspended directory stream.
        if (offset - begin >= chunk && scan->pool && scan->readers < scan->pool->spare)
            return 1;
    }
    return 0;
}

static void ofd_visit_entries(ofd_scan *scan, size_t bottom, size_t start, o_num depth,
                              ofd_dir here, ofd_repo repo) {
    // A known leaf can be selected and printed by name alone in the
    // absence of path rules, metadata filters and decorated output.
    o_bool names_only = !ofd.commands && !repo.rules && !ofd.full_path && !ofd.stat_filter &&
                        !(ofd.types & OFD_EXEC) && !ofd.details && !ofd.palette &&
                        ofd.hyperlink != OFD_ALWAYS;
    unsigned accepted = depth + 1 < ofd.min_depth ? 0 : ofd.types ? ofd.types : ~0u;
    scan->path.data[start - 1] = '/';
    while (scan->count > bottom && !ofd_done()) {
        size_t pos = scan->entries[--scan->count];
        const struct dirent64 *entry = (const void *)(scan->names.data + pos);
        const char *name = entry->d_name;
        size_t n = strlen(name);
        unsigned type = ofd_kind(entry->d_type);
        o_bool inspect = !type || (type == OFD_DIR && (ofd.follow || ofd.same_fs)) ||
                         (type == OFD_LINK && ofd.follow) || ofd.errors;
        // Reject known leaves before assembling their paths. A directory
        // that fails the extension filter can still have matching children.
        o_bool ext = !ofd.extensions.n || ofd_extension_matches(name, n);
        if (!inspect && type != OFD_DIR) {
            if (!ext)
                continue;
            if (names_only) {
                if ((accepted & type) && (ofd.hidden || name[0] != '.') &&
                    (!ofd.patterns.n || ofd_matches_patterns(name)))
                    ofd_record(scan, start, name, n, 0);
                continue;
            }
        }
        const char *path = ofd_child_path(scan, start, name, n);
        struct stat st;
        const struct stat *metadata = NULL;
        // Keep directory identities for ancestry and mount checks. Resolve
        // unknown types and followed links before directory-only ignores.
        if (inspect) {
            if (!ofd_stat(path, &here, &st)) {
                ofd_io_error(path);
                continue;
            }
            type = ofd_kind(IFTODT(st.st_mode));
            metadata = &st;
        }
        o_bool child = type == OFD_DIR;
        if (ofd_ignored(name, path, child, repo) || (child && ofd_marked(path)))
            continue;
        o_bool match = ext && depth + 1 >= ofd.min_depth && ofd_selected(name, path, type, metadata);
        if (match)
            ofd_record(scan, start, name, n, child);
        if (child && depth + 1 < ofd.max_depth && !(ofd.prune && match) &&
            (!ofd.same_fs || metadata->st_dev == here.device) && !ofd_done()) {
            ofd_dir next = {.parent = &here};
            if (metadata) {
                next.device = metadata->st_dev;
                next.inode = metadata->st_ino;
            }
            if (!scan->pool || !ofd_offer(scan, start + n, depth + 1, next, repo))
                ofd_walk(scan, start + n, pos, depth + 1, next, repo);
        }
    }
    scan->count = bottom;
}

static void ofd_walk(ofd_scan *scan, size_t length, size_t offset, o_num depth,
                     ofd_dir here, ofd_repo repo) {
    if (depth >= ofd.max_depth)
        return;
    const char *directory = scan->path.data;
    int flags = O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NONBLOCK;
    // Explicit roots may be links. For children, guard against a known
    // directory being replaced by a symlink since enumeration.
    if (depth && !ofd.follow)
        flags |= O_NOFOLLOW;
    int fd = open(directory, flags);
    if (fd < 0) {
        ofd_io_error(directory);
        return;
    }
    size_t bottom = scan->count;
    size_t start = length + (directory[length - 1] != '/');
    ofd_retain_rules(repo);
    ofd_local_rules(directory, &repo, 0);
    for (;;) {
        o_bool more = ofd_read_directory(scan, fd, offset, length);
        if (more)
            scan->readers++;
        else
            close(fd);
        ofd_visit_entries(scan, bottom, start, depth, here, repo);
        if (!more)
            break;
        scan->readers--;
        scan->path.data[length] = 0;
    }
    ofd_release_rules(repo);
}

static void ofd_search(void) {
    char *base = realpath(ofd.base ? ofd.base : ".", NULL);
    struct stat st;
    if (!base || stat(base, &st) || !S_ISDIR(st.st_mode)) {
        ofd_error(1, "invalid base directory");
        free(base);
        return;
    }
    ofd.implicit = !ofd.roots.n;
    o_bool valid = 0;
    o_bool strip = ofd.implicit && (ofd.strip == OFD_ALWAYS ||
                                    (ofd.strip == OFD_AUTO && !ofd.nul && !ofd.details && !ofd.commands));
    char *first = NULL;
    ofd_scan scan = {0};
    ofd_pool pool = {.lock = PTHREAD_MUTEX_INITIALIZER, .changed = PTHREAD_COND_INITIALIZER};
    ofd_start_pool(&pool, &scan);
    if (ofd.implicit)
        ofd_push(&ofd.roots, ofd_join("", "."));
    for (size_t i = 0; i < ofd.roots.n && !ofd_done(); i++) {
        char *root = ofd.roots.items[i];
        const char *relative = ofd_skip_dots(root);
        if (!*relative || !strcmp(relative, ".")) {
            root = ".";
            relative = "";
        }
        char *path = *root == '/' ? ofd_join("", root) : ofd_join(base, relative);
        if (ofd.absolute) {
            char *resolved = realpath(path, NULL);
            free(path);
            path = resolved;
        }
        if (path && !stat(path, &st) && S_ISDIR(st.st_mode)) {
            valid = 1;
            if (!first)
                first = ofd_join("", path);
            ofd_repo repo = ofd_root_rules(base, path, first);
            if (!ofd.status && !ofd_marked(path)) {
                size_t length = strlen(path);
                ofd_store(&scan.path, 0, path, length);
                char *prefix = ofd_join(ofd.absolute || strip ? "" : root, "");
                scan.display = prefix;
                scan.prefix = strlen(prefix);
                scan.relative = ofd.absolute ? 0 : length + (path[length - 1] != '/');
                ofd_dir here = {.device = st.st_dev, .inode = st.st_ino};
                ofd_walk(&scan, length, 0, 0, here, repo);
                if (scan.pool)
                    ofd_run_jobs(&scan, 1);
                free(prefix);
            }
            ofd_release_rules(repo);
        } else
            fprintf(stderr, "ofd: %s: invalid search directory\n", root);
        free(path);
    }
    if (!valid)
        ofd_error(1, "no valid search directories");
    ofd_stop_pool(&pool);
    ofd_free_scan(&scan);
    free(first);
    free(base);
}

static o_num o_fd_finish(void) {
    if (!ofd.status)
        ofd_prepare();
    if (!ofd.status && ofd.commands)
        ofd_prepare_commands();
    if (!ofd.status) {
        if (!ofd.commands)
            ofd_color_setup();
        ofd_search();
    }
    if (ofd.commands) {
        if (ofd.exec_batch)
            ofd_flush_commands();
        ofd_free_commands();
    } else if (ofd.details)
        ofd_flush_details();
    else if (ofd.streaming)
        ofd_flush_bytes();
    else
        ofd_flush_results();
    if (ofd.found && !ofd.quiet && fflush(stdout))
        ofd_error(1, "stdout write failed");
    if (ofd.regex)
        for (size_t i = 0; i < ofd.patterns.n; i++)
            pcre2_code_free(ofd.regex[i]);
    if (ofd.extension_filters)
        for (size_t i = 0; i < ofd.extensions.n; i++)
            pcre2_code_free(ofd.extension_filters[i].regex);
    pcre2_match_data_free(ofd_match);
    ofd_match = NULL;
    ofd_color_free();
    free(ofd.regex);
    free(ofd.extension_filters);
    free(ofd.results);
    free(ofd.rows);
    free(ofd.output.data);
    free(ofd.format);
    free(ofd.separator);
    free(ofd.base);
    ofd_clear(&ofd.patterns);
    ofd_clear(&ofd.roots);
    ofd_clear(&ofd.extensions);
    ofd_clear(&ofd.excludes);
    ofd_clear(&ofd.custom);
    ofd_clear(&ofd.markers);
    o_num status = ofd.status ? ofd.status :
                   ofd.detail_failed || ofd.exec_failed || (ofd.quiet && !ofd.found);
    ofd = (typeof(ofd)){0};
    return status;
}
