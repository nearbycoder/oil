// Single-invocation search engine. Oil parses argv. Copy all borrowed slices
// here so the caller can release them immediately, even before finish().
#pragma once
#define PCRE2_CODE_UNIT_WIDTH 8
#include <pcre2.h>

typedef struct {
    char **items;
    size_t n, cap;
} ofd_strings;

typedef struct {
    char *path;
    o_bool directory;
} ofd_result;

static struct {
    ofd_strings roots, patterns;
    char *base;
    o_bool positional, search_path, pattern, absolute, full_path, hidden, prune;
    o_bool fixed, exact, quiet, errors, min_set, max_set, exact_set, limit_set;
    int casing; // 0 smart, 1 sensitive, -1 insensitive
    o_num min_depth, max_depth, limit, found, status;
    pcre2_code **regex;
    pcre2_match_data *match;
    ofd_result *results;
    size_t count;
} ofd;

static o_num ofd_error(o_num status, const char *message) {
    if (!ofd.status) {
        fprintf(stderr, "ofd: %s\n", message);
        ofd.status = status;
    }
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

static o_num o_fd_option(o_bytes name, o_bytes value) {
#define OFD_OPT(s) o_equal(name, O_BYTES(s))
    if (ofd.status)
        return ofd.status;
    if (OFD_OPT("and")) {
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
               OFD_OPT("max-results")) {
        o_result number = o_parse_u64(value);
        if (!number.ok)
            return ofd_error(2, "expected a nonnegative integer");
        if (OFD_OPT("max-results")) {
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
    else if (OFD_OPT("fixed-strings"))
        ofd.fixed = 1;
    else if (OFD_OPT("exact"))
        ofd.exact = 1;
    else if (OFD_OPT("regex"))
        return 0; // default
    else if (OFD_OPT("full-path"))
        ofd.full_path = 1;
    else if (OFD_OPT("absolute-path") || OFD_OPT("relative-path"))
        ofd.absolute = OFD_OPT("absolute-path");
    else if (OFD_OPT("hidden") || OFD_OPT("no-hidden"))
        ofd.hidden = OFD_OPT("hidden");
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

static pcre2_code *ofd_compile(const char *expr, uint32_t flags) {
    int error;
    PCRE2_SIZE offset;
    pcre2_code *code = pcre2_compile((PCRE2_SPTR)expr, PCRE2_ZERO_TERMINATED,
                                     PCRE2_UTF | PCRE2_MATCH_INVALID_UTF | flags, &error,
                                     &offset, NULL);
    if (!code) {
        PCRE2_UCHAR message[256];
        pcre2_get_error_message(error, message, sizeof message);
        ofd_error(1, (char *)message);
    }
    return code;
}

static o_bool ofd_matches(pcre2_code *code, const char *s) {
    int rc = pcre2_match(code, (PCRE2_SPTR)s, strlen(s), 0, 0, ofd.match, NULL);
    if (rc < 0 && rc != PCRE2_ERROR_NOMATCH)
        ofd_error(1, "pattern matching failed");
    return rc >= 0;
}

static void ofd_prepare(void) {
    if ((ofd.fixed && ofd.exact) || (ofd.limit_set && ofd.quiet) ||
        (ofd.exact_set && (ofd.min_set || ofd.max_set))) {
        ofd_error(2, "conflicting options");
        return;
    }
    if (!ofd.max_set && !ofd.exact_set)
        ofd.max_depth = ~0ULL;
    if (!ofd.patterns.n)
        return;
    ofd.match = pcre2_match_data_create(1, NULL);
    if (!ofd.match)
        o_fail("could not allocate match data");
    // One smart-case decision applies to the entire conjunction.
    int casing = ofd.casing;
    pcre2_code *upper = ofd_compile("(?<!\\\\)\\p{Lu}", 0);
    if (!upper)
        return;
    for (size_t i = 0; i < ofd.patterns.n; i++) {
        const char *s = ofd.patterns.items[i];
        if (!ofd.full_path && strchr(s, '/'))
            ofd_error(1, "use --full-path to match paths containing '/'");
        if (!casing && ofd_matches(upper, s))
            casing = 1;
    }
    pcre2_code_free(upper);
    uint32_t flags = casing == 1 ? 0 : PCRE2_CASELESS;
    if (ofd.fixed || ofd.exact)
        flags |= PCRE2_LITERAL;
    else
        flags |= PCRE2_UCP | PCRE2_DOLLAR_ENDONLY;
    ofd.regex = calloc(ofd.patterns.n, sizeof(*ofd.regex));
    if (!ofd.regex)
        o_fail("could not allocate patterns");
    for (size_t i = 0; !ofd.status && i < ofd.patterns.n; i++)
        ofd.regex[i] = ofd_compile(ofd.patterns.items[i], flags);
}

static o_bool ofd_selected(const char *name, const char *path) {
    const char *s = ofd.full_path ? path : name;
    for (size_t i = 0; i < ofd.patterns.n; i++) {
        if (!ofd_matches(ofd.regex[i], s))
            return 0;
        if (ofd.exact) {
            PCRE2_SIZE *span = pcre2_get_ovector_pointer(ofd.match);
            if (span[0] || s[span[1]])
                return 0;
        }
    }
    return 1;
}

// Compare path components so a subtree stays next to its parent.
static int ofd_compare(const void *left, const void *right) {
    const unsigned char *a = (const unsigned char *)((const ofd_result *)left)->path;
    const unsigned char *b = (const unsigned char *)((const ofd_result *)right)->path;
    while (*a && *a == *b) {
        ++a;
        ++b;
    }
    if (!*a || !*b)
        return *a - *b;
    return *a == '/' ? -1 : *b == '/' ? 1 : *a - *b;
}

static void ofd_flush(void) {
    if (!ofd.count)
        return;
    qsort(ofd.results, ofd.count, sizeof(*ofd.results), ofd_compare);
    for (size_t i = 0; i < ofd.count; i++) {
        ofd_result r = ofd.results[i];
        if (!ofd.status && printf("%s%s%s\n", r.path[0] == '-' ? "./" : "", r.path,
                                  r.directory ? "/" : "") < 0)
            ofd_error(1, "stdout write failed");
        free(r.path);
    }
    ofd.count = 0;
}

static void ofd_record(const char *path, o_bool directory) {
    ofd.found++;
    if (ofd.quiet)
        return;
    // Sort short searches while bounding memory for large result sets.
    enum { batch = 1000 };
    if (!ofd.results)
        ofd.results = o_resize(NULL, batch * sizeof(*ofd.results));
    ofd.results[ofd.count++] = (ofd_result){ofd_join("", path), directory};
    if (ofd.count == batch)
        ofd_flush();
}

static o_bool ofd_done(void) {
    return ofd.status || (ofd.quiet && ofd.found) || (ofd.limit && ofd.found >= ofd.limit);
}

static void ofd_walk(const char *directory, const char *display, o_num depth) {
    if (depth >= ofd.max_depth)
        return;
    DIR *dir = opendir(directory);
    if (!dir) {
        ofd_io_error(directory);
        return;
    }
    ofd_strings names = {0};
    struct dirent *entry;
    errno = 0;
    while ((entry = readdir(dir))) {
        const char *s = entry->d_name;
        if (*s == '.' && (!ofd.hidden || !strcmp(s, ".") || !strcmp(s, "..")))
            continue;
        ofd_push(&names, ofd_join("", s));
    }
    if (errno)
        ofd_io_error(directory);
    closedir(dir);
    // Use a stack, releasing entries as we descend. No open descriptor per level.
    while (names.n && !ofd_done()) {
        char *name = names.items[--names.n];
        char *path = ofd_join(directory, name);
        char *shown = ofd_join(display, name);
        struct stat st;
        if (lstat(path, &st))
            ofd_io_error(path);
        else {
            o_bool child = S_ISDIR(st.st_mode);
            o_bool match = depth + 1 >= ofd.min_depth && ofd_selected(name, path);
            if (match)
                ofd_record(shown, child);
            if (child && !(ofd.prune && match) && !ofd_done())
                ofd_walk(path, shown, depth + 1);
        }
        free(shown);
        free(path);
        free(name);
    }
    ofd_clear(&names);
}

static void ofd_search(void) {
    char *base = realpath(ofd.base ? ofd.base : ".", NULL);
    struct stat st;
    if (!base || stat(base, &st) || !S_ISDIR(st.st_mode)) {
        ofd_error(1, "invalid base directory");
        free(base);
        return;
    }
    o_bool implicit = !ofd.roots.n, valid = 0;
    if (implicit)
        ofd_push(&ofd.roots, ofd_join("", "."));
    for (size_t i = 0; i < ofd.roots.n && !ofd_done(); i++) {
        char *root = ofd.roots.items[i];
        const char *relative = root;
        while (!strncmp(relative, "./", 2))
            relative += 2;
        if (!strcmp(relative, "."))
            relative = "";
        char *path = *root == '/' ? ofd_join("", root) : ofd_join(base, relative);
        if (ofd.absolute) {
            char *resolved = realpath(path, NULL);
            free(path);
            path = resolved;
        }
        if (path && !stat(path, &st) && S_ISDIR(st.st_mode)) {
            valid = 1;
            ofd_walk(path, ofd.absolute ? path : implicit ? "" : root, 0);
        } else
            fprintf(stderr, "ofd: %s: invalid search directory\n", root);
        free(path);
    }
    if (!valid)
        ofd_error(1, "no valid search directories");
    free(base);
}

static o_num o_fd_finish(void) {
    if (!ofd.status)
        ofd_prepare();
    if (!ofd.status)
        ofd_search();
    ofd_flush();
    if (ofd.found && !ofd.quiet && fflush(stdout))
        ofd_error(1, "stdout write failed");
    if (ofd.regex)
        for (size_t i = 0; i < ofd.patterns.n; i++)
            pcre2_code_free(ofd.regex[i]);
    pcre2_match_data_free(ofd.match);
    free(ofd.regex);
    free(ofd.results);
    free(ofd.base);
    ofd_clear(&ofd.patterns);
    ofd_clear(&ofd.roots);
    o_num status = ofd.status ? ofd.status : ofd.quiet && !ofd.found;
    ofd = (typeof(ofd)){0};
    return status;
}
