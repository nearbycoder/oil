// One du invocation at a time. Pass GNU long names without "--", an empty
// value for flags (including bare --time), and block-size=1K or 1M for -k/-m.
// Inputs and options may be interleaved. Borrowed slices are copied as needed.
// Always call finish, including after a rejected option or input. It reports
// status 0 or 1, frees all state and prepares the engine for another invocation.
#ifndef OIL_ODU_USAGE_H
#define OIL_ODU_USAGE_H
#include <ctype.h>
#include <fnmatch.h>
#include <limits.h>
#include <time.h>

typedef struct {
    char **items;
    size_t len, cap;
} od_strings;

typedef struct {
    dev_t dev;
    ino_t ino;
    o_bool used;
} od_id;

typedef enum { OD_PHYSICAL, OD_ARGUMENTS, OD_LOGICAL } od_follow;
typedef enum { OD_NO_TIME, OD_MODIFIED, OD_ACCESSED, OD_CHANGED } od_clock;

typedef struct {
    o_num amount;
    struct timespec latest;
} od_tally;

typedef struct {
    o_num unit;
    unsigned human_base;
    char suffix[4];
} od_format;

static struct {
    od_strings paths, literals, globs;
    char *files0, *time_style;
    const char *time_format;
    od_clock clock;
    o_bool failed, all, apparent, inodes, total, separate, nul, summarize, depth_set;
    o_bool count_links, one_fs, upper_limit, recorded;
    od_follow follow;
    od_format format;
    od_id *seen;
    size_t used, capacity;
    o_num max_depth, threshold;
    od_tally grand;
} od;

static o_num od_error(const char *message) {
    fprintf(stderr, "odu: %s\n", message);
    od.failed = 1;
    return 1;
}

static void od_path_error(const char *what, const char *path) {
    fprintf(stderr, "odu: %s '%s': %s\n", what, path, strerror(errno));
    od.failed = 1;
}

static char *od_copy(o_bytes view) {
    if (view.n >= PTRDIFF_MAX || (view.n && memchr(view.p, 0, view.n))) {
        od_error("invalid string argument");
        return NULL;
    }
    char *s = malloc(view.n + 1);
    if (!s) {
        od_error("allocation failed");
        return NULL;
    }
    if (view.n)
        memcpy(s, view.p, view.n);
    s[view.n] = 0;
    return s;
}

static o_num od_append(od_strings *list, o_bytes view) {
    if (list->len == list->cap) {
        if (list->cap > PTRDIFF_MAX / sizeof(char *) / 2)
            return od_error("too many arguments");
        size_t cap = list->cap ? list->cap * 2 : 16;
        char **items = realloc(list->items, cap * sizeof(*items));
        if (!items)
            return od_error("allocation failed");
        list->items = items;
        list->cap = cap;
    }
    char *copy = od_copy(view);
    if (!copy)
        return 1;
    list->items[list->len++] = copy;
    return 0;
}

static void od_free_strings(od_strings *list) {
    for (size_t i = 0; i < list->len; ++i)
        free(list->items[i]);
    free(list->items);
}

static o_num o_du_input(o_bytes path) { return od.failed || od_append(&od.paths, path); }

static o_bool o_du_posix(void) { return getenv("POSIXLY_CORRECT") != NULL; }

static o_num od_replace(char **dest, o_bytes value) {
    free(*dest);
    *dest = od_copy(value);
    return !*dest;
}

static FILE *od_open_list(const char *path) {
    if (!strcmp(path, "-"))
        return stdin;
    FILE *file = fopen(path, "rb");
    if (!file)
        od_path_error("cannot open", path);
    return file;
}

static void od_close_list(FILE *file, const char *path) {
    if (ferror(file))
        od_path_error("reading", path);
    if (file != stdin && fclose(file))
        od_path_error("closing", path);
}

// GNU treats patterns without an unescaped wildcard as literal suffixes.
// Unescape these once, retaining a trailing backslash as a literal byte.
static o_num od_exclude(o_bytes pattern) {
    if (pattern.n >= PTRDIFF_MAX)
        return od_error("invalid string argument");
    for (size_t i = 0; i < pattern.n; ++i) {
        unsigned char c = pattern.p[i];
        if (c == '\\')
            ++i;
        else if (c == '*' || c == '?' || c == '[')
            return od_append(&od.globs, pattern);
    }
    if (od_append(&od.literals, pattern))
        return 1;
    char *p = od.literals.items[od.literals.len - 1], *out = p;
    while (*p) {
        if (*p == '\\' && p[1])
            ++p;
        *out++ = *p++;
    }
    *out = 0;
    return 0;
}

static o_num od_exclude_from(o_bytes value) {
    char *path = od_copy(value);
    if (!path)
        return 1;
    FILE *file = od_open_list(path);
    if (file) {
        char *line = NULL;
        size_t cap = 0;
        ssize_t n;
        while ((n = getline(&line, &cap, file)) >= 0) {
            while (n && isspace((unsigned char)line[n - 1]))
                --n;
            if (n && od_exclude((o_bytes){(unsigned char *)line, strnlen(line, n)}))
                break;
        }
        od_close_list(file, path);
        free(line);
    }
    free(path);
    return od.failed;
}

// Exclusion patterns are unanchored at path component boundaries. Wildcards
// can span slashes, and matching a directory prunes the entire subtree.
static o_bool od_excluded(const char *path) {
    if (od.literals.len) {
        size_t length = strlen(path);
        for (size_t i = 0; i < od.literals.len; ++i) {
            const char *suffix = od.literals.items[i];
            size_t n = strlen(suffix);
            if (n <= length && (n == length || path[length - n - 1] == '/') &&
                !memcmp(path + length - n, suffix, n))
                return 1;
        }
    }
    for (size_t i = 0; i < od.globs.len; ++i) {
        const char *part = path;
        for (;;) {
            if (!fnmatch(od.globs.items[i], part, 0))
                return 1;
            part = strchr(part, '/');
            if (!part)
                break;
            // Skip repeated separators when advancing a glob's start.
            // For "a//b", "/b" is a literal suffix but "/b*" isn't a glob match.
            do {
                ++part;
            } while (*part == '/');
        }
    }
    return 0;
}

static o_num od_depth(o_bytes value) {
    char *s = od_copy(value);
    if (!s)
        return 1;
    char *end;
    errno = 0;
    long long n = strtoll(s, &end, 0);
    o_bool valid = end != s && !*end && !errno && n >= 0;
    free(s);
    if (!valid)
        return od_error("invalid maximum depth");
    od.depth_set = 1;
    od.max_depth = n;
    return 0;
}

static const char od_prefixes[] = " KMGTPEZYRQ";

// A bare unit such as MiB labels the output. A numeric multiplier, even 1,
// requests just the rounded count. Thresholds accept signed magnitudes.
// A failed block-size parse still leaves the scaled numeric prefix in unit
// for environment defaults. Explicit options require a complete parse.
static o_bool od_size(const char *s, od_format *out, o_bool *upper_limit) {
    *out = (od_format){0};
    if (!upper_limit && *s == '\'')
        ++s; // Grouping has no effect in the C locale.
    if (!*s)
        return 0;
    if (!upper_limit) {
        size_t len = strlen(s);
        if (!strncmp("human-readable", s, len) || !strncmp("si", s, len)) {
            out->unit = 1;
            out->human_base = *s == 's' ? 1000 : 1024;
            return 1;
        }
    }
    char *end;
    errno = 0;
    if (upper_limit) {
        long long n = strtoll(s, &end, 0);
        if (errno || (!n && *s == '-'))
            return 0;
        *upper_limit = n < 0;
        out->unit = n < 0 ? -(o_num)n : (o_num)n;
    } else {
        const char *p = s;
        while (isspace((unsigned char)*p))
            ++p;
        if (*p == '-')
            return 0;
        out->unit = strtoull(s, &end, 0);
        if (errno)
            return 0;
    }
    if (*end) {
        if (!strchr(upper_limit ? "kKmMGTPEZYRQ" : "kKmMgGtTpPeEzZyY", *end))
            return 0;
        if (end == s)
            out->unit = 1;
        // GNU recognizes these as bare units but rejects their lowercase
        // scale, leaving the implicit multiplier for environment defaults.
        if (strchr("pezy", *end))
            return 0;
        char prefix = toupper((unsigned char)*end);
        size_t power = strchr(od_prefixes, prefix) - od_prefixes;
        const char *suffix = end + 1;
        o_bool decimal = *suffix == 'B' || *suffix == 'D';
        for (size_t i = 0; i < power; ++i) {
            o_result n = o_checked_mul(out->unit, decimal ? 1000 : 1024);
            if (!n.ok) {
                out->unit = ~0ULL;
                return 0;
            }
            out->unit = n.value;
        }
        if (decimal ? suffix[1] != 0 : *suffix && strcmp(suffix, "iB"))
            return 0;
        if (end == s) {
            out->suffix[0] = prefix == 'K' && *suffix == 'B' ? 'k' : prefix;
            if (*suffix != 'D')
                strcpy(out->suffix + 1, suffix);
        }
    }
    return upper_limit ? out->unit <= (o_num)LLONG_MAX + *upper_limit : out->unit != 0;
}

static o_num od_size_option(o_bytes value, o_bool threshold) {
    char *s = od_copy(value);
    if (!s)
        return 1;
    od_format format;
    o_bool valid = od_size(s, &format, threshold ? &od.upper_limit : NULL);
    free(s);
    if (!valid)
        return od_error(threshold ? "invalid --threshold argument"
                                  : "invalid --block-size argument");
    if (threshold)
        od.threshold = format.unit;
    else
        od.format = format;
    return 0;
}

static void od_units(void) {
    if (!od.format.unit) {
        const char *value = getenv("DU_BLOCK_SIZE");
        if (!value)
            value = getenv("BLOCK_SIZE");
        if (!value)
            value = getenv("BLOCKSIZE");
        if (value)
            od_size(value, &od.format, NULL);
        if (!od.format.unit)
            od.format.unit = o_du_posix() ? 512 : 1024;
    }
    if (od.inodes) {
        od.format.unit = 1;
        strcpy(od.format.suffix, strchr(od.format.suffix, 'B') ? "B" : "");
    }
}

static o_num od_time_option(o_bytes value) {
    if (!value.n)
        od.clock = OD_MODIFIED;
    else if (o_starts_with(O_BYTES("atime"), value) || o_starts_with(O_BYTES("access"), value) ||
             o_starts_with(O_BYTES("use"), value))
        od.clock = OD_ACCESSED;
    else if (o_starts_with(O_BYTES("ctime"), value) || o_starts_with(O_BYTES("status"), value))
        od.clock = OD_CHANGED;
    else
        return od_error("invalid --time argument");
    return 0;
}

static void od_prepare_time(void) {
    const char *style = od.time_style;
    if (!style) {
        style = getenv("TIME_STYLE");
        // GNU du handles ls's "locale" and two-line +FORMAT defaults
        // before stripping posix- prefixes. Explicit styles are literal.
        if (!style || !strcmp(style, "locale"))
            style = "long-iso";
        else if (*style == '+') {
            size_t n = strcspn(style, "\n");
            od.time_style = od_copy((o_bytes){(const unsigned char *)style, n});
            if (!od.time_style)
                return;
            style = od.time_style;
        } else {
            while (!strncmp(style, "posix-", 6))
                style += 6;
        }
    }
    size_t n = strlen(style);
    if (*style == '+')
        od.time_format = style + 1;
    else if (n && !strncmp("full-iso", style, n))
        od.time_format = "%Y-%m-%d %H:%M:%S.%N %z";
    else if (n && !strncmp("long-iso", style, n))
        od.time_format = "%Y-%m-%d %H:%M";
    else if (n && !strncmp("iso", style, n))
        od.time_format = "%Y-%m-%d";
    else {
        od_error("invalid time style");
        return;
    }
    tzset();
}

static o_num o_du_option(o_bytes name, o_bytes value) {
    if (od.failed)
        return 1;
#define OD_OPT(s) o_equal(name, O_BYTES(s))
    if (OD_OPT("max-depth"))
        return od_depth(value);
    if (OD_OPT("block-size") || OD_OPT("threshold"))
        return od_size_option(value, OD_OPT("threshold"));
    if (OD_OPT("exclude"))
        return od_exclude(value);
    if (OD_OPT("exclude-from"))
        return od_exclude_from(value);
    if (OD_OPT("files0-from"))
        return od_replace(&od.files0, value);
    if (OD_OPT("time"))
        return od_time_option(value);
    if (OD_OPT("time-style"))
        return od_replace(&od.time_style, value);
    if (value.n)
        return od_error("option does not take a value");
    if (OD_OPT("all"))
        od.all = 1;
    else if (OD_OPT("apparent-size"))
        od.apparent = 1;
    else if (OD_OPT("bytes")) {
        od.apparent = 1;
        od.format = (od_format){.unit = 1};
    } else if (OD_OPT("human-readable") || OD_OPT("si"))
        od.format = (od_format){.unit = 1, .human_base = OD_OPT("si") ? 1000 : 1024};
    else if (OD_OPT("inodes"))
        od.inodes = 1;
    else if (OD_OPT("total"))
        od.total = 1;
    else if (OD_OPT("separate-dirs"))
        od.separate = 1;
    else if (OD_OPT("null"))
        od.nul = 1;
    else if (OD_OPT("summarize"))
        od.summarize = 1;
    else if (OD_OPT("count-links"))
        od.count_links = 1;
    else if (OD_OPT("one-file-system"))
        od.one_fs = 1;
    else if (OD_OPT("dereference"))
        od.follow = OD_LOGICAL;
    else if (OD_OPT("dereference-args"))
        od.follow = OD_ARGUMENTS;
    else if (OD_OPT("no-dereference"))
        od.follow = OD_PHYSICAL;
    else
        return od_error("unknown option");
#undef OD_OPT
    return 0;
}

static o_num od_usage(const struct stat *st) {
    if (od.inodes)
        return 1;
    if (od.apparent) {
        // GNU du counts only regular file data and link text in apparent mode.
        return (S_ISREG(st->st_mode) || S_ISLNK(st->st_mode)) && st->st_size > 0
                   ? (o_num)st->st_size
                   : 0;
    }
    if (st->st_blocks <= 0)
        return 0;
    o_result n = o_checked_mul(st->st_blocks, 512);
    return n.ok ? n.value : ~0ULL;
}

static od_tally od_measure(const struct stat *st) {
    od_tally value = {.amount = od_usage(st)};
    if (od.clock == OD_MODIFIED)
        value.latest = st->st_mtim;
    else if (od.clock == OD_ACCESSED)
        value.latest = st->st_atim;
    else if (od.clock == OD_CHANGED)
        value.latest = st->st_ctim;
    return value;
}

static void od_add(od_tally *sum, od_tally child) {
    sum->amount = o_sat_add(sum->amount, child.amount);
    if (child.latest.tv_sec > sum->latest.tv_sec ||
        (child.latest.tv_sec == sum->latest.tv_sec && child.latest.tv_nsec > sum->latest.tv_nsec))
        sum->latest = child.latest;
}

static o_num od_ceil(o_num n, o_num unit) { return n / unit + (n % unit != 0); }

static void od_human(o_num amount, unsigned base) {
    if (amount < base) {
        printf("%llu", amount);
        return;
    }
    unsigned power = 1;
    o_num unit = base;
    while (amount / unit >= base) {
        unit *= base;
        ++power;
    }
    o_num rounded = od_ceil(amount, unit);
    if (rounded == base) {
        ++power;
        printf("1.0");
    } else if (rounded <= 10) {
        // Only scale the remainder. Even the largest applicable unit (2^60)
        // leaves room for the factor of ten without floating point rounding.
        o_num tenths = amount / unit * 10 + od_ceil(amount % unit * 10, unit);
        if (tenths == 100)
            printf("10");
        else
            printf("%llu.%llu", tenths / 10, tenths % 10);
    } else {
        printf("%llu", rounded);
    }
    putchar(power == 1 && base == 1000 ? 'k' : od_prefixes[power]);
}

typedef struct {
    int width;
    char pad, modifier;
    o_bool upper, swap;
} od_time_spec;

// GNU date widths replace the default width, even for %1d. Pad
// outside strftime so the sign precedes zeros but follows spaces.
static void od_time_text(const char *s, size_t n, int width, char pad) {
    if (pad != '-' && n < (size_t)width) {
        int extra = width - (int)n;
        if (pad == '0' || pad == '+') {
            if (n && (*s == '-' || *s == '+')) {
                putchar(*s++);
                --n;
            }
            printf("%0*d", extra, 0);
        } else
            printf("%*s", extra, "");
    }
    fwrite(s, 1, n, stdout);
}

// Keep an unknown directive literal, including any flags that were parsed.
static void od_time_literal(const char *start, const char *end, od_time_spec spec) {
    od_time_text(start, end - start - 1, spec.width ? spec.width - 1 : 0, spec.pad);
    unsigned char last = end[-1];
    putchar(spec.upper ? toupper(last) : last);
}

static void od_calendar_field(const struct tm *local, od_time_spec spec, const char *start,
                              const char *end) {
    char code = end[-1];
    // Era years are locale strings, so keep their internal padding intact.
    o_bool era = spec.modifier == 'E' && strchr("CyY", code);
    // The sentinel separates an empty result (e.g. %Z) from a short buffer.
    char fmt[9] = "!%";
    size_t i = 2;
    if (!era && (spec.width || spec.pad))
        fmt[i++] = spec.width ? '-' : (spec.pad == '+' ? '0' : spec.pad);
    if (spec.upper)
        fmt[i++] = '^';
    if (spec.swap)
        fmt[i++] = '#';
    if (spec.modifier && !(spec.modifier == 'O' && code == 'Y'))
        fmt[i++] = spec.modifier;
    fmt[i++] = code;
    fmt[i] = 0;

    char small[128], *buf = small;
    size_t cap = sizeof small, len;
    while (!(len = strftime(buf, cap, fmt, local))) {
        if (buf != small)
            free(buf);
        if (cap > PTRDIFF_MAX / 2 || !(buf = malloc(cap *= 2))) {
            od_error("time format too long");
            return;
        }
    }
    if (buf[1] == '%') {
        if (spec.swap && (code == 'b' || code == 'h'))
            spec.upper = 1;
        od_time_literal(start, end, spec);
    } else {
        if (!era && !spec.pad && strchr("CdFgGHIjmMSuUVwWyY", code))
            spec.pad = '0';
        // '+' adds a sign only when the requested year has extra digits.
        int digits = code == 'F' ? 10 : (code == 'Y' || code == 'G') ? 4 : 2;
        if (!era && spec.pad == '+' && strchr("CFgGyY", code) && spec.width > digits) {
            buf[0] = '+';
            od_time_text(buf, len, spec.width, spec.pad);
        } else
            od_time_text(buf + 1, len - 1, spec.width, spec.pad);
    }
    if (buf != small)
        free(buf);
}

static void od_nanoseconds(long ns, int width, char pad) {
    char digits[10];
    snprintf(digits, sizeof digits, "%09ld", ns);
    if (!width)
        width = 9;
    int n = width < 9 ? width : 9;
    if (pad == '-' || pad == '_')
        while (n > 1 && digits[n - 1] == '0')
            --n;
    fwrite(digits, 1, n, stdout);
    if (pad == '_')
        printf("%*s", width - n, "");
    else if (pad != '-' && width > n)
        printf("%0*d", width - n, 0);
}

static void od_offset(const struct tm *local, int colons, od_time_spec spec) {
    long offset = local->tm_gmtoff;
    long seconds = labs(offset), hours = seconds / 3600, minutes = seconds / 60 % 60;
    // A zone named -00 denotes an unknown local offset, distinct from UTC.
    char sign = offset < 0 || (!offset && local->tm_zone && *local->tm_zone == '-') ? '-' : '+';
    char text[48];
    int width;
    if (!colons) {
        snprintf(text, sizeof text, "%c%ld", sign, hours * 100 + minutes);
        width = 5;
    } else if (colons == 3 && !(seconds % 3600)) {
        snprintf(text, sizeof text, "%c%ld", sign, hours);
        width = 3;
    } else if (colons == 1 || (colons == 3 && !(seconds % 60))) {
        snprintf(text, sizeof text, "%c%ld:%02ld", sign, hours, minutes);
        width = 6;
    } else {
        snprintf(text, sizeof text, "%c%ld:%02ld:%02ld", sign, hours, minutes, seconds % 60);
        width = 9;
    }
    od_time_text(text, strlen(text), spec.width ? spec.width : width, spec.pad ? spec.pad : '0');
}

static void od_print_time(struct timespec stamp) {
    struct tm local;
    if (!localtime_r(&stamp.tv_sec, &local)) {
        od_error("invalid timestamp");
        return;
    }
    const char *p = od.time_format;
    while (*p) {
        size_t n = strcspn(p, "%");
        fwrite(p, 1, n, stdout);
        p += n;
        if (!*p)
            break;
        const char *start = p++;
        if (*p == '%') {
            putchar(*p++);
            continue;
        }
        od_time_spec spec = {0};
        while (*p && strchr("-_0+^#", *p)) {
            if (*p == '^')
                spec.upper = 1;
            else if (*p == '#')
                spec.swap = 1;
            else
                spec.pad = *p;
            ++p;
        }
        while (isdigit((unsigned char)*p)) {
            int digit = *p++ - '0';
            if (spec.width > (INT_MAX - digit) / 10) {
                od_error("time field width too large");
                return;
            }
            spec.width = spec.width * 10 + digit;
        }
        if (*p == 'E' || *p == 'O')
            spec.modifier = *p++;
        const char *zone = p;
        while (*p == ':')
            ++p;
        if (*p == 'z') {
            if (p - zone <= 3)
                od_offset(&local, p - zone, spec);
            else
                od_time_literal(start, p + 1, spec);
            ++p;
        } else if (p != zone || !*p || *p == '%') {
            if (p != zone)
                p = zone + 1;
            od_time_literal(start, p, spec);
        } else if (*p == 'N' && spec.modifier != 'E') {
            od_nanoseconds(stamp.tv_nsec, spec.width, spec.pad);
            ++p;
        } else if (*p == 's' || *p == 'q') {
            // Use the original epoch seconds, avoiding a local-time round trip.
            long long value = *p == 's' ? stamp.tv_sec : local.tm_mon / 3 + 1;
            char text[32];
            snprintf(text, sizeof text, "%lld", value);
            od_time_text(text, strlen(text), spec.width, spec.pad ? spec.pad : '0');
            ++p;
        } else
            od_calendar_field(&local, spec, start, ++p);
    }
}

static void od_print(od_tally value, const char *path) {
    if (value.amount == ~0ULL)
        fputs("Infinity", stdout);
    else if (od.format.human_base)
        od_human(value.amount, od.format.human_base);
    else
        printf("%llu%s", od_ceil(value.amount, od.format.unit), od.format.suffix);
    if (od.clock) {
        putchar('\t');
        od_print_time(value.latest);
    }
    printf("\t%s%c", path, od.nul ? 0 : '\n');
}

static o_bool od_same(od_id a, od_id b) { return a.ino == b.ino && a.dev == b.dev; }

// Open addressing, with one set shared by all command-line operands.
static od_id *od_slot(od_id *table, size_t cap, od_id id) {
    uint64_t hash = id.ino ^ (id.dev * UINT64_C(0x9e3779b97f4a7c15));
    hash = (hash ^ (hash >> 32)) * UINT64_C(0xbf58476d1ce4e5b9);
    size_t i = (hash ^ (hash >> 32)) & (cap - 1);
    while (table[i].used && !od_same(table[i], id))
        i = (i + 1) & (cap - 1);
    return &table[i];
}

static o_bool od_duplicate(od_id id) {
    if (od.used >= od.capacity - od.capacity / 4) {
        if (od.capacity > PTRDIFF_MAX / sizeof(od_id) / 2)
            return od_error("too many files");
        size_t cap = od.capacity ? od.capacity * 2 : 64;
        od_id *table = calloc(cap, sizeof(*table));
        if (!table)
            return od_error("allocation failed");
        for (size_t i = 0; i < od.capacity; ++i)
            if (od.seen[i].used)
                *od_slot(table, cap, od.seen[i]) = od.seen[i];
        free(od.seen);
        od.seen = table;
        od.capacity = cap;
    }
    od_id *slot = od_slot(od.seen, od.capacity, id);
    if (slot->used)
        return 1;
    *slot = id;
    od.used++;
    return 0;
}

// Consume a batch of directory records without a libc call and stream
// lock per name. Other platforms keep their native readdir interface.
#if defined(__linux__) && defined(__GLIBC__) && (__GLIBC__ * 100 + __GLIBC_MINOR__ >= 230) && \
    !defined(OD_PORTABLE_DIRENT)
#define OD_DIRENT_BATCH 1
typedef struct {
    size_t offset, end;
    _Alignas(struct dirent64) unsigned char data[16384];
} od_stream;

static od_stream *od_open_stream(int fd) {
    (void)fd;
    od_stream *s = malloc(sizeof(*s));
    if (s)
        s->offset = s->end = 0;
    return s;
}

static const char *od_read_name(od_stream *s, int fd) {
    if (s->offset == s->end) {
        ssize_t count;
        do {
            count = getdents64(fd, s->data, sizeof s->data);
        } while (count < 0 && errno == EINTR);
        if (count <= 0) {
            // readdir also treats a removed directory as end of input.
            if (!count || errno == ENOENT)
                errno = 0;
            return NULL;
        }
        s->offset = 0;
        s->end = (size_t)count;
    }
    struct dirent64 *entry = (void *)(s->data + s->offset);
    s->offset += entry->d_reclen;
    return entry->d_name;
}
#else
typedef DIR od_stream;
static od_stream *od_open_stream(int fd) { return fdopendir(fd); }
static const char *od_read_name(od_stream *s, int fd) {
    (void)fd;
    errno = 0;
    struct dirent *entry = readdir(s);
    return entry ? entry->d_name : NULL;
}
#endif

// Keep a single growable display path. Directory-relative lookups allow the
// names produced while descending a tree to exceed PATH_MAX.
typedef struct od_dir {
    struct od_dir *parent;
    int fd;
    od_stream *stream;
    size_t length;
    od_tally value;
    od_id id;
    od_strings pending;
    size_t next;
} od_dir;

typedef struct {
    od_dir *top;
    char *path;
    size_t cap, depth;
} od_walk;

static void od_close_dir(od_dir *dir, const char *path) {
    if (dir->fd < 0)
        return;
#ifdef OD_DIRENT_BATCH
    free(dir->stream);
    int failed = close(dir->fd);
#else
    int failed = dir->stream ? closedir(dir->stream) : close(dir->fd);
#endif
    if (failed)
        od_path_error("closing directory", path);
    dir->stream = NULL;
    dir->fd = -1;
}

static const char *od_next(od_dir *dir, char *path) {
    if (!dir->stream)
        return dir->next < dir->pending.len ? dir->pending.items[dir->next++] : NULL;
    for (;;) {
        const char *name = od_read_name(dir->stream, dir->fd);
        if (!name) {
            if (errno) {
                path[dir->length] = 0;
                od_path_error("reading directory", path);
            }
            return NULL;
        }
        if (strcmp(name, ".") && strcmp(name, ".."))
            return name;
    }
}

// Keep two directory anchors and at most two transient descriptors, even
// for paths longer than PATH_MAX. Save unread siblings in directory order
// rather than relying on a directory cookie surviving close and reopen.
static void od_suspend(od_dir *dir, char *path) {
    char saved = path[dir->length];
    path[dir->length] = 0;
    if (dir->stream) {
        const char *name;
        while ((name = od_next(dir, path))) {
            if (od_append(&dir->pending, (o_bytes){(const unsigned char *)name, strlen(name)}))
                break;
        }
    }
    od_close_dir(dir, path);
    path[dir->length] = saved;
}

static int od_checked_dir(int fd, od_id expected) {
    if (fd < 0)
        return -1;
    struct stat st;
    if (fstat(fd, &st) == 0) {
        if (expected.dev == st.st_dev && expected.ino == st.st_ino)
            return fd;
        errno = ESTALE;
    }
    int error = errno;
    close(fd);
    errno = error;
    return -1;
}

// Replay the logical path from an open ancestor, one component at a time,
// and verify the destination before using any of its pending names.
static int od_resume(od_dir *dir, char *path) {
    int flags = O_RDONLY | O_DIRECTORY | O_CLOEXEC;
    od_dir *anchor = dir->parent;
    while (anchor->fd < 0)
        anchor = anchor->parent;
    if (od.follow != OD_LOGICAL)
        flags |= O_NOFOLLOW;
    int fd = anchor->fd;
    char *part = path + anchor->length + 1;
    for (;;) {
        char *slash = strchr(part, '/');
        if (slash)
            *slash = 0;
        int next = openat(fd, part, flags);
        int error = errno;
        if (slash)
            *slash = '/';
        if (fd != anchor->fd)
            close(fd);
        if (next < 0) {
            errno = error;
            return -1;
        }
        if (!slash)
            return od_checked_dir(next, dir->id);
        part = slash + 1;
        fd = next;
    }
}

static void od_record(od_walk *w, od_tally value, o_bool directory) {
    if (!od.recorded) {
        // GNU's initial stack of subtotals, like its grand total, starts at
        // the epoch. A directory visited later can retain a pre-1970 date.
        od.recorded = 1;
        for (od_dir *dir = w->top; dir; dir = dir->parent)
            if (dir->value.latest.tv_sec < 0)
                dir->value.latest = (struct timespec){0};
    }
    o_bool show = od.upper_limit ? value.amount <= od.threshold : value.amount >= od.threshold;
    if (show && (!w->depth || directory || od.all) && w->depth <= od.max_depth)
        od_print(value, w->path);
    if (w->top && !(directory && od.separate))
        od_add(&w->top->value, value);
}

static void od_visit(od_walk *w, int parent, const char *name, size_t length) {
    if (od_excluded(w->path))
        return;
    o_bool follow = od.follow == OD_LOGICAL || (!w->depth && od.follow == OD_ARGUMENTS);
    struct stat st;
    if (fstatat(parent, name, &st, follow ? 0 : AT_SYMLINK_NOFOLLOW)) {
        od_path_error("cannot access", w->path);
        return;
    }
    od_id id = {st.st_dev, st.st_ino, 1};
    if (od.one_fs && w->top && w->top->id.dev != id.dev)
        return;
    // A single physical traversal only needs to remember multiply-linked
    // files. Overlapping operands and -L can revisit even single-link files.
    o_bool remember =
        !od.count_links && (od.paths.len > 1 || od.files0 || od.follow == OD_LOGICAL ||
                            (!S_ISDIR(st.st_mode) && st.st_nlink > 1));
    if (remember) {
        if (od_duplicate(id))
            return;
    } else if (S_ISDIR(st.st_mode)) {
        // Even with -l, don't descend into a currently active ancestor.
        for (od_dir *dir = w->top; dir; dir = dir->parent)
            if (od_same(dir->id, id))
                return;
    }
    // Once link and device checks have passed, a leaf without an output
    // row or timestamp contributes only its raw amount. Root files must
    // still be reported, even without --all.
    if (!od.clock && (!od.all || w->depth > od.max_depth) && w->top && !S_ISDIR(st.st_mode)) {
        o_num amount = od_usage(&st);
        w->top->value.amount = o_sat_add(w->top->value.amount, amount);
        if (od.total)
            od.grand.amount = o_sat_add(od.grand.amount, amount);
        return;
    }
    od_tally value = od_measure(&st);
    if (od.total)
        od_add(&od.grand, value);
    if (!S_ISDIR(st.st_mode)) {
        od_record(w, value, 0);
        return;
    }
    int flags = O_RDONLY | O_DIRECTORY | O_CLOEXEC;
    int fd = openat(parent, name, follow ? flags : flags | O_NOFOLLOW);
    od_stream *stream = fd < 0 ? NULL : od_open_stream(fd);
    if (!stream) {
        od_path_error("cannot read directory", w->path);
        if (fd >= 0)
            close(fd);
        od_record(w, value, 1);
        return;
    }
    od_dir *dir = malloc(sizeof(*dir));
    if (!dir) {
        od_close_dir(&(od_dir){.fd = fd, .stream = stream}, w->path);
        od_error("allocation failed");
        return;
    }
    if (w->depth >= 3)
        od_suspend(w->top, w->path);
    *dir = (od_dir){.parent = w->top, .fd = fd, .stream = stream, .length = length,
                    .value = value, .id = id};
    w->top = dir;
    w->depth++;
}

static void od_traverse(char *root) {
    if (!*root) {
        od_error("invalid zero-length file name");
        return;
    }
    size_t len = strlen(root);
    while (len > 2 && root[len - 1] == '/' && root[len - 2] == '/')
        root[--len] = 0;
    od_walk w = {.path = strdup(root), .cap = len + 1};
    if (!w.path) {
        od_error("allocation failed");
        return;
    }
    od_visit(&w, AT_FDCWD, root, len);
    while (w.top) {
        od_dir *dir = w.top;
        const char *name = od_next(dir, w.path);
        if (!name) {
            w.path[dir->length] = 0;
            od_dir *parent = dir->parent;
            o_bool resume = parent && parent->fd < 0 && parent->next < parent->pending.len;
            // A symlink may lead out of the tree. Only use ".." when
            // its identity matches the logical parent we left behind.
            if (resume && dir->fd >= 0) {
                int fd = openat(dir->fd, "..", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
                parent->fd = od_checked_dir(fd, parent->id);
            }
            od_close_dir(dir, w.path);
            if (resume && parent->fd < 0) {
                char saved = w.path[parent->length];
                w.path[parent->length] = 0;
                parent->fd = od_resume(parent, w.path);
                if (parent->fd < 0) {
                    od_path_error("cannot reopen directory", w.path);
                    parent->next = parent->pending.len;
                }
                w.path[parent->length] = saved;
            }
            w.top = dir->parent;
            w.depth--;
            od_record(&w, dir->value, 1);
            od_free_strings(&dir->pending);
            free(dir);
            continue;
        }
        size_t start = dir->length + (w.path[dir->length - 1] != '/');
        size_t n = strlen(name);
        if (start > PTRDIFF_MAX - n - 1) {
            od_error("path too long");
            continue;
        }
        len = start + n;
        if (len >= w.cap) {
            size_t cap = len > PTRDIFF_MAX / 2 ? len + 1 : len * 2;
            char *p = realloc(w.path, cap);
            if (!p) {
                od_error("allocation failed");
                continue;
            }
            w.path = p;
            w.cap = cap;
        }
        w.path[start - 1] = '/';
        memcpy(w.path + start, name, n + 1);
        od_visit(&w, dir->fd, name, len);
    }
    free(w.path);
}

// Stream the list instead of retaining an unbounded second operand queue.
static void od_read_paths(FILE *file) {
    size_t cap = 0, number = 0;
    char *path = NULL;
    while (getdelim(&path, &cap, 0, file) >= 0) {
        ++number;
        if (!*path) {
            fprintf(stderr, "odu: %s:%zu: invalid zero-length file name\n", od.files0, number);
            od.failed = 1;
        } else if (file == stdin && !strcmp(path, "-")) {
            od_error("file name '-' not allowed when reading names from standard input");
        } else {
            od_traverse(path);
        }
    }
    od_close_list(file, od.files0);
    free(path);
}

static o_num o_du_finish(void) {
    if (od.summarize && od.all)
        od_error("cannot both summarize and show all entries");
    if (od.summarize && od.depth_set && od.max_depth)
        od_error("summarizing conflicts with --max-depth");
    if (!od.depth_set && !od.summarize)
        od.max_depth = ~0ULL;
    if (od.files0 && od.paths.len)
        od_error("file operands cannot be combined with --files0-from");
    if (!od.files0 && !od.paths.len)
        o_du_input(O_BYTES("."));
    if (!od.failed && od.clock)
        od_prepare_time();
    FILE *file = !od.failed && od.files0 ? od_open_list(od.files0) : NULL;
    if (!od.failed) {
        if (od.summarize && od.depth_set)
            fprintf(stderr, "odu: warning: summarizing is the same as using --max-depth=0\n");
        if (od.inodes && od.apparent)
            fprintf(stderr,
                    "odu: warning: options --apparent-size and -b are ineffective with --inodes\n");
        od_units();
        if (file) {
            od_read_paths(file);
        } else {
            for (size_t i = 0; i < od.paths.len; ++i)
                od_traverse(od.paths.items[i]);
        }
        if (od.total)
            od_print(od.grand, "total");
        if (fflush(stdout) || ferror(stdout)) {
            od_error("write error");
            clearerr(stdout);
        }
    }
    o_num status = od.failed;
    od_free_strings(&od.paths);
    od_free_strings(&od.literals);
    od_free_strings(&od.globs);
    free(od.files0);
    free(od.time_style);
    free(od.seen);
    memset(&od, 0, sizeof od);
    return status;
}

#endif
