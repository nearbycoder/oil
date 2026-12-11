// File selection for ogrep. Explicit operands bypass discovery filters.
// FTS_NOCHDIR keeps relative path arguments and pattern files independent.
#include "search.h"
#include <fts.h>
#include "types.h"

typedef struct ot_rule {
    struct ot_rule *next;
    pcre2_code *code;
    size_t base;
    o_bool exclude, relative, directory;
} ot_rule;

// Convert only glob syntax. Never interpret a path component as a regex.
static pcre2_code *ot_compile(const char *s, size_t n, o_bool fold) {
    if (n > (PTRDIFF_MAX - 8) / 10)
        return NULL;
    char *regex = malloc(10 * n + 8);
    if (!regex)
        return NULL;
    char *out = stpcpy(regex, "\\A");
    size_t braces = 0;
    for (size_t i = 0; i < n; i++) {
        char c = s[i];
        if (c == '*') {
            if (i + 1 < n && s[i + 1] == '*') {
                i++;
                if (i + 1 < n && s[i + 1] == '/') {
                    out = stpcpy(out, "(?:.*/)?");
                    i++;
                } else
                    out = stpcpy(out, ".*");
            } else
                out = stpcpy(out, "[^/]*");
        } else if (c == '?')
            out = stpcpy(out, "[^/]");
        else if (c == '[') {
            *out++ = '[';
            if (i + 1 < n && s[i + 1] == '!') {
                *out++ = '^';
                i++;
            }
            while (++i < n && s[i] != ']') {
                if (s[i] == '\\' || s[i] == '[')
                    *out++ = '\\';
                *out++ = s[i];
            }
            if (i == n)
                goto invalid;
            *out++ = ']';
        } else if (c == '{') {
            out = stpcpy(out, "(?:");
            braces++;
        } else if (c == '}' && braces) {
            *out++ = ')';
            braces--;
        } else if (c == ',' && braces)
            *out++ = '|';
        else {
            if (c == '\\' && i + 1 < n)
                c = s[++i];
            if (strchr("\\.+()[]{}?*^$|", c))
                *out++ = '\\';
            *out++ = c;
        }
    }
    if (braces)
        goto invalid;
    out = stpcpy(out, "\\z");
    int error;
    PCRE2_SIZE where;
    pcre2_code *re =
        pcre2_compile((PCRE2_SPTR)regex, out - regex, PCRE2_DOTALL | (fold ? PCRE2_CASELESS : 0),
                      &error, &where, NULL);
    free(regex);
    return re;
invalid:
    free(regex);
    return NULL;
}

static o_num ot_add(ot_rule **rules, const char *s, size_t n, size_t base, o_bool ignore,
                    o_bool fold) {
    o_bool invert = n && *s == '!';
    if (invert) {
        n--;
        s++;
    }
    o_bool dir = n && s[n - 1] == '/';
    if (dir)
        n--;
    o_bool relative = memchr(s, '/', n) != NULL;
    if (n && *s == '/') {
        n--;
        s++;
    }
    pcre2_code *code = ot_compile(s, n, fold);
    if (!code)
        return og_error("invalid glob");
    ot_rule *rule = malloc(sizeof *rule);
    if (!rule) {
        pcre2_code_free(code);
        return og_error("allocation failed");
    }
    *rule = (ot_rule){*rules, code, base, ignore != invert, relative, dir};
    *rules = rule;
    return 0;
}

static void ot_pop(ot_rule **rules, ot_rule *end) {
    while (*rules != end) {
        ot_rule *rule = *rules;
        *rules = rule->next;
        pcre2_code_free(rule->code);
        free(rule);
    }
}

static struct {
    ot_rule *globs, *types, *ignore[4];
    o_bool typed;
    o_bool no_dot, no_vcs, no_parent, no_require_git, no_exclude, ignore_case;
    pcre2_match_data *match;
    o_bool positive, size_limited;
    o_num size;
    o_bool files, hidden, follow, limited, initialized;
    int filename, sort;
    o_num depth;
} ot;

// A positive match bypasses implicit filtering. A negative match vetoes a path.
static int ot_select(ot_rule *rules, const FTSENT *e) {
    const char *path = e->fts_path;
    if (path[0] == '.' && path[1] == '/')
        path += 2;
    size_t length = strlen(path);
    for (ot_rule *r = rules; r; r = r->next) {
        if ((r->directory && e->fts_info != FTS_D) || length < r->base)
            continue;
        const char *text = r->relative ? path + r->base : e->fts_name;
        int rc = pcre2_match(r->code, (PCRE2_SPTR)text, strlen(text), 0, 0, ot.match, NULL);
        if (rc >= 0)
            return r->exclude ? -1 : 1;
        if (rc != PCRE2_ERROR_NOMATCH) {
            og_error("glob match failed");
            return -1;
        }
    }
    return 0;
}

static o_bool ot_skip(const FTSENT *e) {
    if (!e->fts_level)
        return 0;
    o_bool dir = e->fts_info == FTS_D;
    if (ot.size_limited && e->fts_info == FTS_F && (o_num)e->fts_statp->st_size > ot.size)
        return 1;
    int glob = ot_select(ot.globs, e);
    if (glob)
        return glob < 0;
    if (!dir && ot.positive)
        return 1;
    if (!dir) {
        int type = ot_select(ot.types, e);
        if (type < 0 || (!type && ot.typed))
            return 1;
    }
    for (size_t i = 0; i < 4; i++) {
        int match = ot_select(ot.ignore[i], e);
        if (match)
            return match < 0;
    }
    return !ot.hidden && e->fts_name[0] == '.';
}

// Read regular files only. A FIFO named .ignore must never block discovery.
static void ot_load(ot_rule **rules, const char *path, size_t base, o_bool explicit) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK | (explicit ? 0 : O_NOFOLLOW));
    if (fd < 0) {
        if (explicit && !og.no_messages)
            fprintf(stderr, "ogrep: %s: %s\n", path, strerror(errno));
        return;
    }
    struct stat st;
    FILE *file = NULL;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode))
        file = fdopen(fd, "r");
    if (!file) {
        close(fd);
        return;
    }
    char *line = NULL;
    size_t cap = 0;
    ssize_t length;
    while ((length = getline(&line, &cap, file)) >= 0) {
        size_t n = length;
        while (n && (line[n - 1] == '\n' || line[n - 1] == '\r' ||
                     (line[n - 1] == ' ' && (n < 2 || line[n - 2] != '\\'))))
            --n;
        if (!n || line[0] == '#' || memchr(line, 0, n))
            continue;
        if (ot_add(rules, line, n, base, 1, ot.ignore_case))
            break;
    }
    free(line);
    fclose(file);
}

// Match nested ignore patterns relative to the directory where they were read.
// Keep .rgignore, .ignore and Git rules at distinct precedence levels.
typedef struct ot_scope {
    struct ot_scope *up;
    ot_rule *saved[3];
    int depth;
    o_bool git;
} ot_scope;

static void ot_leave(ot_scope **scope, int depth) {
    while (*scope && (*scope)->depth >= depth) {
        ot_scope *old = *scope;
        *scope = old->up;
        for (size_t i = 0; i < 3; i++)
            ot_pop(&ot.ignore[i], old->saved[i]);
        free(old);
    }
}

static o_num ot_enter(ot_scope **scope, const char *path, int depth) {
    if (ot.no_dot && ot.no_vcs)
        return 0;
    size_t n = strlen(path);
    if (n > PTRDIFF_MAX - 32)
        return og_error("path too long");
    char *file = malloc(n + 32);
    ot_scope *node = malloc(sizeof *node);
    if (!node || !file) {
        free(node);
        free(file);
        return og_error("allocation failed");
    }
    node->depth = depth;
    node->up = *scope;
    memcpy(node->saved, ot.ignore, sizeof node->saved);
    *scope = node;
    memcpy(file, path, n);
    if (n && path[n - 1] != '/')
        file[n++] = '/';
    size_t base = n - (n >= 2 && !memcmp(file, "./", 2) ? 2 : 0);
    strcpy(file + n, ".git");
    o_bool root = !ot.no_vcs && access(file, F_OK) == 0;
    node->git = root || (node->up && node->up->git);
    if (!ot.no_vcs && (node->git || ot.no_require_git)) {
        if (root && !ot.no_exclude) {
            strcpy(file + n, ".git/info/exclude");
            ot_load(&ot.ignore[2], file, base, 0);
        }
        strcpy(file + n, ".gitignore");
        ot_load(&ot.ignore[2], file, base, 0);
    }
    if (!ot.no_dot) {
        strcpy(file + n, ".ignore");
        ot_load(&ot.ignore[1], file, base, 0);
        strcpy(file + n, ".rgignore");
        ot_load(&ot.ignore[0], file, base, 0);
    }
    free(file);
    return 0;
}

static o_num o_tree_option(o_bytes name, o_bytes value) {
    if (ot.initialized)
        return og_error("options must precede traversal");
#define OT_OPT(s) o_equal(name, O_BYTES(s))
    if (OT_OPT("no-ignore") || OT_OPT("ignore"))
        ot.no_dot = ot.no_vcs = ot.no_parent = ot.no_exclude = OT_OPT("no-ignore");
    else if (OT_OPT("no-ignore-dot") || OT_OPT("ignore-dot"))
        ot.no_dot = OT_OPT("no-ignore-dot");
    else if (OT_OPT("no-ignore-parent") || OT_OPT("ignore-parent"))
        ot.no_parent = OT_OPT("no-ignore-parent");
    else if (OT_OPT("no-ignore-vcs") || OT_OPT("ignore-vcs"))
        ot.no_vcs = OT_OPT("no-ignore-vcs");
    else if (OT_OPT("no-ignore-exclude") || OT_OPT("ignore-exclude"))
        ot.no_exclude = OT_OPT("no-ignore-exclude");
    else if (OT_OPT("no-require-git") || OT_OPT("require-git"))
        ot.no_require_git = OT_OPT("no-require-git");
    else if (OT_OPT("ignore-file-case-insensitive") || OT_OPT("no-ignore-file-case-insensitive"))
        ot.ignore_case = OT_OPT("ignore-file-case-insensitive");
    else if (OT_OPT("no-ignore-files"))
        ot_pop(&ot.ignore[3], NULL);
    else if (OT_OPT("ignore-file")) {
        if (memchr(value.p, 0, value.n))
            return og_error("NUL in ignore file name");
        char *file = og_copy(value);
        if (!file)
            return og_error("allocation failed");
        ot_load(&ot.ignore[3], file, 0, 1);
        free(file);
    } else if (OT_OPT("glob") || OT_OPT("iglob")) {
        if (ot_add(&ot.globs, (const char *)value.p, value.n, 0, 0, OT_OPT("iglob")))
            return 2;
        ot.positive |= !ot.globs->exclude;
    } else if (OT_OPT("type") || OT_OPT("type-not")) {
        o_bool exclude = OT_OPT("type-not"), known = 0;
        for (size_t i = 0; i < sizeof ot_types / sizeof *ot_types; i++) {
            const char *type = ot_types[i].name;
            if (!o_equal(value, O_BYTES("all")) &&
                !o_equal(value, ((o_bytes){(unsigned char *)type, strlen(type)})))
                continue;
            known = 1;
            const char *rule = ot_types[i].globs;
            while (*rule) {
                size_t len = strcspn(rule, ";");
                if (ot_add(&ot.types, rule, len, 0, exclude, 0))
                    return 2;
                rule += len;
                if (*rule)
                    rule++;
            }
        }
        if (!known)
            return og_error("unknown file type");
        ot.typed |= !exclude;
    } else if (OT_OPT("max-filesize")) {
        o_num factor = 1;
        if (value.n) {
            switch (value.p[value.n - 1]) {
            case 'K':
                factor = 1024;
                break;
            case 'M':
                factor = 1024 * 1024;
                break;
            case 'G':
                factor = 1024 * 1024 * 1024;
                break;
            }
        }
        if (factor > 1)
            value.n--;
        o_result size = o_parse_u64(value);
        if (!size.ok || size.value > ~0ULL / factor)
            return og_error("invalid --max-filesize");
        ot.size = size.value * factor;
        ot.size_limited = 1;
    } else if (OT_OPT("files"))
        ot.files = 1;
    else if (OT_OPT("hidden") || OT_OPT("no-hidden"))
        ot.hidden = OT_OPT("hidden");
    else if (OT_OPT("follow") || OT_OPT("no-follow"))
        ot.follow = OT_OPT("follow");
    else if (OT_OPT("max-depth") || OT_OPT("threads")) {
        o_result n = o_parse_u64(value);
        if (!n.ok)
            return og_error("invalid numeric traversal option");
        // This implementation searches on one thread.
        if (OT_OPT("max-depth")) {
            ot.limited = 1;
            ot.depth = n.value;
        }
    } else if (OT_OPT("sort") || OT_OPT("sortr")) {
        if (o_equal(value, O_BYTES("path")))
            ot.sort = OT_OPT("sort") ? 1 : -1;
        else if (o_equal(value, O_BYTES("none")))
            ot.sort = 0;
        else
            return og_error("expected path or none for traversal order");
    } else {
        if (OT_OPT("no-filename") || OT_OPT("with-filename"))
            ot.filename = OT_OPT("no-filename") ? -1 : 1;
        return o_search_option(name, value);
    }
#undef OT_OPT
    return 0;
}

static o_num o_tree_init(void) {
    if (ot.initialized || og.failed)
        return og_error("invalid traversal state");
    ot.match = pcre2_match_data_create(1, NULL);
    if (!ot.match)
        return og_error("allocation failed");
    ot.initialized = 1;
    return ot.files ? 0 : o_search_init();
}

static int ot_compare(const FTSENT **left, const FTSENT **right) {
    return ot.sort > 0 ? strcmp((*left)->fts_name, (*right)->fts_name)
                       : strcmp((*right)->fts_name, (*left)->fts_name);
}

static o_num ot_visit(o_bytes path) {
    if (!ot.files)
        return o_search_file(path);
    if (!og.quiet)
        og_path(o_equal(path, O_BYTES("-")) ? O_BYTES("<stdin>") : path, '\n');
    og.hit = 1;
    return 0;
}

static void ot_problem(const char *path, int error) {
    if (!og.no_messages)
        fprintf(stderr, "ogrep: %s: %s\n", path, strerror(error));
    og.failed = 1;
}

static o_num o_tree_input(o_bytes path) {
    if (!ot.initialized)
        return og_error("call tree_init first");
    if (og.quiet && og.hit)
        return 0;
    if (o_equal(path, O_BYTES("-")))
        return ot_visit(path);
    o_bool implicit = !path.n;
    if (implicit)
        path = O_BYTES(".");
    if (memchr(path.p, 0, path.n))
        return og_error("NUL in file name");
    char *root = og_copy(path);
    if (!root)
        return og_error("allocation failed");
    char *paths[] = {root, NULL};
    FTS *walker =
        fts_open(paths, FTS_NOCHDIR | (ot.follow ? FTS_LOGICAL : FTS_PHYSICAL | FTS_COMFOLLOW),
                 ot.sort ? ot_compare : NULL);
    if (!walker) {
        ot_problem(root, errno);
        free(root);
        return 2;
    }
    ot_scope *scope = NULL;
    o_bool old_filename = og.filename;
    o_num status = 1;
    while (!(og.quiet && og.hit)) {
        errno = 0;
        FTSENT *e = fts_read(walker);
        if (!e) {
            if (errno) {
                ot_problem(root, errno);
                status = 2;
            }
            break;
        }
        o_bool directory = e->fts_info == FTS_D;
        if (e->fts_info == FTS_DP)
            continue;
        ot_leave(&scope, e->fts_level);
        if (ot_skip(e)) {
            if (directory)
                fts_set(walker, e, FTS_SKIP);
            continue;
        }
        if (directory) {
            og.filename = ot.filename >= 0;
            if (ot.limited && (o_num)e->fts_level >= ot.depth) {
                fts_set(walker, e, FTS_SKIP);
                continue;
            }
            if (!e->fts_level && !ot.no_parent && root[0] != '/' && strcmp(root, ".") &&
                strcmp(root, "./"))
                ot_enter(&scope, ".", -1);
            if (ot_enter(&scope, e->fts_path, e->fts_level)) {
                status = 2;
                break;
            }
        } else if (e->fts_info == FTS_F || (!e->fts_level && e->fts_info == FTS_DEFAULT)) {
            const char *display = e->fts_path;
            if (implicit && !strncmp(display, "./", 2) && (ot.files || strcmp(display, "./-")))
                display += 2;
            o_num code = ot_visit((o_bytes){(unsigned char *)display, strlen(display)});
            if (status == 1 || code == 2)
                status = code;
        } else if (e->fts_info == FTS_DNR || e->fts_info == FTS_ERR || e->fts_info == FTS_NS ||
                   e->fts_info == FTS_SLNONE || e->fts_info == FTS_DC) {
            ot_problem(e->fts_path, e->fts_info == FTS_DC ? ELOOP
                                    : e->fts_errno        ? e->fts_errno
                                                          : ENOENT);
            status = 2;
        }
    }
    ot_leave(&scope, -1);
    if (fts_close(walker)) {
        ot_problem(root, errno);
        status = 2;
    }
    free(root);
    og.filename = old_filename;
    return status;
}

static o_num o_tree_default(void) {
    if (!ot.files && !isatty(STDIN_FILENO))
        return o_tree_input(O_BYTES("-"));
    return o_tree_input(O_BYTES(""));
}

static o_num o_tree_finish(void) {
    ot_pop(&ot.types, NULL);
    ot_pop(&ot.globs, NULL);
    for (size_t i = 0; i < 4; i++)
        ot_pop(&ot.ignore[i], NULL);
    pcre2_match_data_free(ot.match);
    memset(&ot, 0, sizeof ot);
    return o_search_finish();
}
