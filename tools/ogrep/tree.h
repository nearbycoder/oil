// File selection for ogrep. Explicit operands bypass discovery filters.
// FTS_NOCHDIR keeps relative path arguments and pattern files independent.
#include "search.h"
#include <fts.h>
#include <limits.h>
#include <strings.h>
#include "types.h"

static o_num o_tree_pcre2_version(void) {
    PCRE2_UCHAR version[128];
    int size = pcre2_config(PCRE2_CONFIG_VERSION, NULL);
    uint32_t jit;
    if (size < 1 || (size_t)size > sizeof version ||
        pcre2_config(PCRE2_CONFIG_VERSION, version) < 0 || pcre2_config(PCRE2_CONFIG_JIT, &jit) < 0)
        return 2;
    // The linked library may differ from the one used by system ripgrep.
    version[strcspn((const char *)version, " ")] = 0;
    return printf("PCRE2 %s is available (JIT is %savailable)\n", version, jit ? "" : "not ") < 0 ? 2 : 0;
}

typedef struct ot_rule {
    struct ot_rule *next, *skip;
    pcre2_code *code;
    size_t base, length;
    uint64_t endings;
    unsigned char group, first;
    o_bool exclude, relative, directory, suffix;
    char literal[];
} ot_rule;

static uint64_t ot_ending(char c) {
    return UINT64_C(1) << ((unsigned char)c & 63);
}

// Convert only glob syntax. Never interpret a path component as a regex.
typedef enum { OT_GLOB, OT_IGNORE, OT_TYPE } ot_syntax;

static pcre2_code *ot_compile(const char *s, size_t n, o_bool fold, ot_syntax syntax) {
    if (n > (PTRDIFF_MAX - 8) / 10)
        return NULL;
    char *regex = malloc(10 * n + 8);
    if (!regex)
        return NULL;
    char *out = stpcpy(regex, "\\A");
    char *branch[128];
    size_t braces = 0, literal_brackets_until = 0;
    for (size_t i = 0; i < n; i++) {
        char c = s[i];
        if (c == '*') {
            // Only a path component consisting of exactly ** spans slashes.
            size_t start = i;
            while (i + 1 < n && s[i + 1] == '*')
                i++;
            if (i == start + 1 &&
                (!start || s[start - 1] == '/' || (braces && out == branch[braces - 1])) &&
                (i + 1 == n || s[i + 1] == '/' || (braces && strchr(",}", s[i + 1])))) {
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
            if (i < literal_brackets_until) {
                out = stpcpy(out, "\\[");
                continue;
            }
            size_t start = i;
            size_t first_posix = n;
            char *mark = out;
            *out++ = '[';
            if (i + 1 < n && (s[i + 1] == '!' || s[i + 1] == '^')) {
                *out++ = '^';
                i++;
            }
            if (i + 1 < n && s[i + 1] == ']') {
                out = stpcpy(out, "\\]");
                i++;
            }
            while (++i < n && s[i] != ']') {
                if (s[i] == '[' && i + 1 < n && s[i + 1] == ':') {
                    size_t j = i + 2;
                    while (j < n && s[j] >= 'a' && s[j] <= 'z')
                        j++;
                    if (j + 1 < n && s[j] == ':' && s[j + 1] == ']') {
                        if (first_posix == n)
                            first_posix = i;
                        memcpy(out, s + i, j + 2 - i);
                        out += j + 2 - i;
                        i = j + 1;
                        continue;
                    }
                }
                if (s[i] == '\\' || s[i] == '[')
                    *out++ = '\\';
                *out++ = s[i];
            }
            if (i == n) {
                // Ignore files allow unclosed classes as literal brackets.
                if (syntax != OT_IGNORE)
                    goto invalid;
                // No nested opening bracket can close before the first
                // POSIX class. Avoid rescanning the same malformed tail
                // for every '[' in a long ignore line.
                literal_brackets_until = first_posix;
                out = stpcpy(mark, "\\[");
                i = start;
            } else
                *out++ = ']';
        } else if (c == '{') {
            if (braces == sizeof branch / sizeof *branch)
                goto invalid;
            out = stpcpy(out, "(?:");
            branch[braces++] = out;
        } else if (c == '}') {
            if (!braces)
                goto invalid;
            if (out == branch[--braces] && out[-1] == '|')
                out--;
            *out++ = ')';
        } else if (c == ',' && braces) {
            if (out != branch[braces - 1]) {
                *out++ = '|';
                branch[braces - 1] = out;
            }
        } else {
            if (c == '\\') {
                if (++i == n)
                    goto invalid;
                c = s[i];
            }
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

static o_num ot_add(ot_rule **rules, const char *s, size_t n, size_t base, ot_syntax syntax,
                    o_bool exclude, o_bool fold) {
    o_bool dir = 0, relative = 0;
    if (syntax != OT_TYPE) {
        if (n && *s == '!') {
            exclude = !exclude;
            n--;
            s++;
        }
        dir = n && s[n - 1] == '/';
        if (dir)
            n--;
        relative = memchr(s, '/', n) != NULL;
        if (n && *s == '/') {
            n--;
            s++;
        }
    }
    // Exact basenames and *.extension account for most type definitions
    // and many ignore entries. Compare those bytes in place instead of
    // compiling a pattern and invoking PCRE2 for each visited file.
    o_bool simple = !relative && !fold;
    o_bool suffix = n && *s == '*';
    for (size_t i = suffix; simple && i < n; i++)
        if (strchr("*?[{}\\", s[i]))
            simple = 0;
    pcre2_code *code = NULL;
    size_t length = simple ? n - suffix : 0;
    if (!simple) {
        code = ot_compile(s, n, fold, syntax);
        if (!code)
            return syntax == OT_IGNORE ? 1 : og_error("invalid glob");
    }
    if (length > PTRDIFF_MAX - sizeof(ot_rule))
        return og_error("glob too long");
    ot_rule *rule = malloc(sizeof *rule + length);
    if (!rule) {
        pcre2_code_free(code);
        return og_error("allocation failed");
    }
    *rule = (ot_rule){.next = *rules, .code = code, .base = base, .length = length,
                      .exclude = exclude, .relative = relative, .directory = dir, .suffix = suffix};
    if (length) {
        memcpy(rule->literal, s + suffix, length);
        // Skip blocks of impossible suffixes without changing last-rule
        // precedence. Collisions only make us check extra literal bytes.
        rule->endings = ot_ending(s[n - 1]);
        rule->group = 1;
        rule->skip = *rules;
        if (*rules && (*rules)->group && (*rules)->group < 16) {
            rule->endings |= (*rules)->endings;
            rule->group += (*rules)->group;
            rule->skip = (*rules)->skip;
        }
    } else if (code && !relative && !fold && n && !strchr("*?[{}\\", s[0]))
        rule->first = (unsigned char)s[0];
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

// A nested repository cuts off inherited Git rules only. Each source has
// its own stack because a parent .rgignore beats even a child's .ignore.
enum { OT_RG, OT_DOT, OT_GIT, OT_EXCLUDE, OT_SCOPED, OT_GLOBAL = OT_SCOPED, OT_EXTRA, OT_SOURCES };

// Some switches change earlier arguments (notably --glob-case-insensitive
// and --no-ignore-files). Retain owned copies until all flags are known.
typedef enum {
    OT_INCLUDE, OT_EXCLUDE_GLOB, OT_ICASE, OT_FILE,
    OT_ADD_TYPE, OT_CLEAR_TYPE, OT_SELECT_TYPE, OT_REJECT_TYPE
} ot_action;

typedef struct ot_definition {
    struct ot_definition *next;
    char *name, **globs;
    size_t count, capacity;
} ot_definition;
typedef struct ot_arg {
    struct ot_arg *next;
    ot_action action;
    char text[];
} ot_arg;

enum { OT_MAX_WORKERS = 8, OT_BATCH_PATHS = 1024 };
enum { OT_UNSORTED, OT_PATH, OT_MODIFIED, OT_ACCESSED, OT_CREATED };
enum { OT_AUTO_BUFFER, OT_LINE_BUFFER, OT_BLOCK_BUFFER };

typedef struct {
    char *path;
    struct timespec time;
    size_t index;
    o_bool timed, implicit, filename, discovered;
} ot_operand;

typedef struct ot_list {
    struct ot_list *next;
    char **paths;
    size_t count, capacity;
} ot_list;

static struct {
    ot_arg *first, *last;
    ot_list *lists, *tail, *pending;
    o_num listed, stdins;
    ot_operand *operands;
    size_t length, allocated;
    ot_definition *catalog;
    size_t total, glob_bytes;
    o_bool list_types, need_types;
    o_bytes path_separator;
    o_bool glob_case;
    ot_rule *globs, *types, *ignore[OT_SOURCES];
    char *absolute, *cwd;
    size_t prefix, capacity, root_skip, cwd_len;
    o_bool canonical, repository, global_loaded, no_global, no_files;
    o_bool typed;
    o_bool no_dot, no_vcs, no_parent, no_require_git, no_exclude, ignore_case;
    o_bool no_ignore_messages;
    pcre2_match_data *match;
    o_bool positive, size_limited;
    o_num size;
    o_bool files, hidden, follow, limited, initialized;
    int filename, sort, buffering;
    unsigned unrestricted, workers;
    o_bool batching, discovered, probing;
    o_bool same_device;
    o_bool checked_output, regular_output;
    dev_t output_device;
    ino_t output_inode;
    o_num depth;
} ot;

// A borrowed path and component. Matching needs no per-file stat call.
typedef struct {
    const char *path, *name;
    size_t path_len, name_len;
    int depth;
    o_bool directory;
} ot_entry;

static ot_entry ot_from_fts(const FTSENT *e) {
    return (ot_entry){e->fts_path, e->fts_name, e->fts_pathlen, e->fts_namelen,
                      e->fts_level, e->fts_info == FTS_D};
}

// Keep operand spelling for display, but match anchored ignore rules against the
// canonical search root plus the relative name. Build it at most once
// per entry and only if a scoped rule contains a slash.
static const char *ot_absolute(const ot_entry *e) {
    if (!ot.canonical) {
        if (e->path_len < ot.root_skip)
            return NULL;
        const char *tail = e->path + ot.root_skip;
        size_t n = e->path_len - ot.root_skip;
        if (n >= PTRDIFF_MAX - ot.prefix)
            return NULL;
        if (n + ot.prefix + 1 > ot.capacity) {
            size_t needed = n + ot.prefix + 1;
            size_t cap = needed < PTRDIFF_MAX / 2 ? needed * 2 : needed;
            char *p = realloc(ot.absolute, cap);
            if (!p)
                return NULL;
            ot.absolute = p;
            ot.capacity = cap;
        }
        memcpy(ot.absolute + ot.prefix, tail, n + 1);
        ot.canonical = 1;
    }
    return ot.absolute;
}

static o_bool ot_match_ready(void) {
    if (!ot.match)
        ot.match = pcre2_match_data_create(1, NULL);
    if (!ot.match)
        og_error("allocation failed");
    return ot.match != NULL;
}

// A positive match bypasses implicit filtering. A negative match vetoes a path.
static int ot_select(ot_rule *rules, const ot_entry *e) {
    if (!rules)
        return 0;
    const char *path = e->path;
    if (path[0] == '.' && path[1] == '/')
        path += 2;
    if (ot.cwd && !strncmp(path, ot.cwd, ot.cwd_len) && path[ot.cwd_len] == '/')
        path += ot.cwd_len + 1;
    uint64_t ending = e->name_len ? ot_ending(e->name[e->name_len - 1]) : 0;
    for (ot_rule *r = rules, *next; r; r = next) {
        if (r->group && !(ending & r->endings)) {
            next = r->skip;
            continue;
        }
        next = r->next;
        if (r->directory && !e->directory)
            continue;
        if (!r->code) {
            size_t n = e->name_len;
            if (n >= r->length && (r->suffix || n == r->length) &&
                !memcmp(e->name + (n - r->length), r->literal, r->length))
                return r->exclude ? -1 : 1;
            continue;
        }
        if (r->first && r->first != (unsigned char)e->name[0])
            continue;
        if (!ot_match_ready())
            return -1;
        const char *text = r->relative ? path : e->name;
        size_t length = r->relative ? e->path_len - (size_t)(path - e->path) : e->name_len;
        if (r->relative && r->base) {
            const char *full = ot_absolute(e);
            if (!full || ot.prefix + (e->path_len - ot.root_skip) < r->base) {
                og_error("invalid ignore path");
                return -1;
            }
            text = full + r->base;
            length = ot.prefix + (e->path_len - ot.root_skip) - r->base;
        }
        int rc = pcre2_match(r->code, (PCRE2_SPTR)text, length, 0, 0, ot.match, NULL);
        if (rc >= 0)
            return r->exclude ? -1 : 1;
        if (rc != PCRE2_ERROR_NOMATCH) {
            og_error("glob match failed");
            return -1;
        }
    }
    return 0;
}

static o_bool ot_skip_file(const struct stat *st) {
    // Never recursively search our own output, even via another hard link
    // or a followed symlink. Explicit operands and --files still work.
    return (ot.regular_output && st->st_ino == ot.output_inode && st->st_dev == ot.output_device) ||
           (ot.size_limited && (o_num)st->st_size > ot.size);
}

static o_bool ot_skip(const ot_entry *e) {
    ot.canonical = 0;
    o_bool dir = e->directory;
    int glob = ot_select(ot.globs, e);
    if (glob)
        return glob < 0;
    if (!dir && ot.positive)
        return 1;
    int type = dir ? 0 : ot_select(ot.types, e);
    if (type < 0 || (!dir && !type && ot.typed))
        return 1;
    for (size_t i = 0; i < OT_SOURCES; i++) {
        if ((i == OT_GLOBAL && !ot.repository) || (i == OT_EXTRA && ot.no_files))
            continue;
        int match = ot_select(ot.ignore[i], e);
        if (match)
            return match < 0;
    }
    return !type && !ot.hidden && e->name[0] == '.';
}

// Read regular files only. A FIFO named .ignore must never block discovery.
static FILE *ot_regular(const char *path, o_bool explicit) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK | (explicit ? 0 : O_NOFOLLOW));
    if (fd < 0) {
        if (explicit && !og.no_messages && !ot.no_ignore_messages)
            fprintf(stderr, "ogrep: %s: %s\n", path, strerror(errno));
        return NULL;
    }
    struct stat st;
    FILE *file = NULL;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode))
        file = fdopen(fd, "r");
    if (!file)
        close(fd);
    return file;
}

static void ot_load(ot_rule **rules, const char *path, size_t base, o_bool explicit) {
    FILE *file = ot_regular(path, explicit);
    if (!file)
        return;
    char *line = NULL;
    size_t cap = 0;
    ssize_t length;
    size_t number = 0;
    while ((length = getline(&line, &cap, file)) >= 0) {
        number++;
        size_t n = length;
        while (n && (line[n - 1] == '\n' || line[n - 1] == '\r' ||
                     (line[n - 1] == ' ' && (n < 2 || line[n - 2] != '\\'))))
            --n;
        if (!n || line[0] == '#' || memchr(line, 0, n))
            continue;
        o_num status = ot_add(rules, line, n, base, OT_IGNORE, 1, !explicit && ot.ignore_case);
        if (status == 2)
            break;
        if (status == 1 && !og.no_messages && !ot.no_ignore_messages)
            fprintf(stderr, "ogrep: %s: line %zu: invalid glob\n", path, number);
    }
    free(line);
    fclose(file);
}

// A .git directory provides its own info/exclude. A linked worktree
// stores the administrative directory in .git, then a relative or absolute
// commondir points to the repository shared by its worktrees.
static char *ot_join(const char *dir, const char *tail) {
    if (!dir || !*dir)
        return NULL;
    char *path = NULL;
    if (asprintf(&path, "%s/%s", dir, tail) < 0) {
        og_error("allocation failed");
        return NULL;
    }
    return path;
}

static char *ot_pointer(const char *path, const char *prefix) {
    FILE *f = ot_regular(path, 0);
    if (!f)
        return NULL;
    // No useful filesystem path exceeds the kernel's single-path limit.
    char line[PATH_MAX + 16];
    char *s = fgets(line, sizeof line, f);
    fclose(f);
    if (!s || strncmp(s, prefix, strlen(prefix)))
        return NULL;
    s += strlen(prefix);
    s[strcspn(s, "\r\n")] = 0;
    return *s ? strdup(s) : NULL;
}

static void ot_excludes(char *path, size_t n, size_t base) {
    strcpy(path + n, ".git");
    struct stat st;
    if (lstat(path, &st))
        return;
    if (S_ISDIR(st.st_mode)) {
        strcpy(path + n, ".git/info/exclude");
        ot_load(&ot.ignore[OT_EXCLUDE], path, base, 0);
        return;
    }
    if (!S_ISREG(st.st_mode))
        return;
    char *git = ot_pointer(path, "gitdir: ");
    char *pointer = ot_join(git, "commondir");
    char *common = pointer ? ot_pointer(pointer, "") : NULL;
    if (common) {
        char *relative = *common == '/' ? NULL : ot_join(git, common);
        char *file = ot_join(*common == '/' ? common : relative, "info/exclude");
        if (file)
            ot_load(&ot.ignore[OT_EXCLUDE], file, base, 0);
        free(file);
        free(relative);
    }
    free(common);
    free(pointer);
    free(git);
}

// Read the simple core.excludesFile setting without executing Git or
// interpreting includes, shell variables, or commands from configuration.
static char *ot_global_config(const char *path, const char *home) {
    FILE *file = path ? ot_regular(path, 0) : NULL;
    if (!file)
        return NULL;
    char *line = NULL, *result = NULL;
    size_t cap = 0;
    o_bool core = 0;
    while (getline(&line, &cap, file) >= 0) {
        char *s = line + strspn(line, " \t");
        if (*s == '[') {
            core = !strncasecmp(s, "[core]", 6);
            continue;
        }
        if (!core || strncasecmp(s, "excludesfile", 12))
            continue;
        s += 12;
        s += strspn(s, " \t");
        if (*s != '=')
            continue;
        s++;
        s += strspn(s, " \t");
        size_t n = strcspn(s, "\r\n");
        while (n && (s[n - 1] == ' ' || s[n - 1] == '\t'))
            n--;
        if (n >= 2 && *s == '"' && s[n - 1] == '"') {
            n -= 2;
            s++;
        }
        if (!n)
            continue;
        s[n] = 0;
        result = !strncmp(s, "~/", 2) ? ot_join(home, s + 2) : strdup(s);
        break;
    }
    free(line);
    fclose(file);
    return result;
}

static void ot_global_rules(void) {
    if (ot.global_loaded || ot.no_global)
        return;
    ot.global_loaded = 1;
    const char *home = getenv("HOME"), *xdg = getenv("XDG_CONFIG_HOME");
    char *dir = xdg && *xdg ? ot_join(xdg, "git") : ot_join(home, ".config/git");
    char *config = ot_join(home, ".gitconfig");
    char *file = ot_global_config(config, home);
    free(config);
    if (!file) {
        config = ot_join(dir, "config");
        file = ot_global_config(config, home);
        free(config);
    }
    if (!file)
        file = ot_join(dir, "ignore");
    if (file)
        ot_load(&ot.ignore[OT_GLOBAL], file, 0, 0);
    free(file);
    free(dir);
}

// Match nested ignore patterns relative to the directory where they were read.
// Keep .rgignore, .ignore and Git rules at distinct precedence levels.
typedef struct ot_scope {
    struct ot_scope *up;
    ot_rule *saved[OT_SCOPED];
    int depth;
    o_bool git, boundary;
} ot_scope;

static void ot_leave(ot_scope **scope, int depth) {
    while (*scope && (*scope)->depth >= depth) {
        ot_scope *old = *scope;
        *scope = old->up;
        for (size_t i = 0; i < OT_SCOPED; i++) {
            ot_pop(&ot.ignore[i], i >= OT_GIT && old->boundary ? NULL : old->saved[i]);
            ot.ignore[i] = old->saved[i];
        }
        free(old);
        ot.repository = *scope && ((*scope)->git || ot.no_require_git);
    }
}

enum {
    OT_REPO_MARK = 1, OT_GIT_RULES = 2, OT_DOT_RULES = 4, OT_RG_RULES = 8,
    OT_ALL_MARKS = OT_REPO_MARK | OT_GIT_RULES | OT_DOT_RULES | OT_RG_RULES
};

// Physical walks already have a directory listing. Enter a new scope only
// when it might change the current repository or its ignore rule stacks.
static o_num ot_enter(ot_scope **scope, const char *path, int depth, size_t base, unsigned marks) {
    if ((ot.no_dot && ot.no_vcs) || (depth > 0 && !marks))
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
    o_bool root = 0;
    if (!ot.no_vcs && (marks & OT_REPO_MARK)) {
        strcpy(file + n, ".git");
        root = access(file, F_OK) == 0;
        if (!root) {
            strcpy(file + n, ".jj");
            root = access(file, F_OK) == 0;
        }
    }
    node->git = root || (node->up && node->up->git);
    ot.repository = node->git || ot.no_require_git;
    node->boundary = root && !ot.no_require_git;
    if (node->boundary)
        ot.ignore[OT_GIT] = ot.ignore[OT_EXCLUDE] = NULL;
    // --no-ignore-parent suppresses inherited files, while a repository
    // marker in an ancestor still enables the local .gitignore.
    if (depth < 0 && ot.no_parent) {
        free(file);
        return 0;
    }
    if (!ot.no_vcs && ot.repository) {
        ot_global_rules();
        if (root && !ot.no_exclude)
            ot_excludes(file, n, base);
        if (marks & OT_GIT_RULES) {
            strcpy(file + n, ".gitignore");
            ot_load(&ot.ignore[OT_GIT], file, base, 0);
        }
    }
    if (!ot.no_dot && (marks & OT_DOT_RULES)) {
        strcpy(file + n, ".ignore");
        ot_load(&ot.ignore[OT_DOT], file, base, 0);
    }
    if (!ot.no_dot && (marks & OT_RG_RULES)) {
        strcpy(file + n, ".rgignore");
        ot_load(&ot.ignore[OT_RG], file, base, 0);
    }
    free(file);
    return 0;
}

static void ot_problem(const char *path, int error);

// Enter ancestors from the filesystem root down, then let FTS handle
// all descendants. All ancestors are released together after this operand.
static o_num ot_directory(ot_scope **scope, const ot_entry *e, unsigned marks) {
    if (ot.no_dot && ot.no_vcs)
        return 0;
    if (e->depth) {
        size_t suffix = e->path_len - ot.root_skip;
        return ot_enter(scope, e->path, e->depth, ot.prefix + suffix + 1, marks);
    }
    char *resolved = realpath(e->path, NULL);
    if (!resolved) {
        ot_problem(e->path, errno);
        return 2;
    }
    size_t n = strlen(resolved);
    ot.absolute = realloc(resolved, n + 2);
    if (!ot.absolute) {
        free(resolved);
        return og_error("allocation failed");
    }
    ot.capacity = n + 2;
    ot.root_skip = e->path_len + (e->path[e->path_len - 1] != '/');
    if (n > 1 && (!ot.no_parent || !ot.no_vcs)) {
        if (ot_enter(scope, "/", -1, 1, OT_ALL_MARKS))
            return 2;
        for (size_t i = 1; i < n; i++) {
            if (ot.absolute[i] != '/')
                continue;
            ot.absolute[i] = 0;
            if (ot_enter(scope, ot.absolute, -1, i + 1, OT_ALL_MARKS))
                return 2;
            ot.absolute[i] = '/';
        }
    }
    if (n > 1)
        ot.absolute[n++] = '/';
    ot.absolute[n] = 0;
    ot.prefix = n;
    return ot_enter(scope, e->path, 0, n, marks);
}

static o_num ot_defer(ot_action action, o_bytes arg) {
    if (arg.n >= PTRDIFF_MAX - sizeof(ot_arg) || (arg.n && memchr(arg.p, 0, arg.n)))
        return og_error("invalid argument");
    ot_arg *item = malloc(sizeof *item + arg.n + 1);
    if (!item)
        return og_error("allocation failed");
    item->next = NULL;
    item->action = action;
    if (arg.n)
        memcpy(item->text, arg.p, arg.n);
    item->text[arg.n] = 0;
    if (ot.last)
        ot.last->next = item;
    else
        ot.first = item;
    ot.last = item;
    return 0;
}

// Definitions are applied in command order, then selectors use the final
// definitions. Includes copy the named globs at the point of the include.
static ot_definition *ot_type(const char *name, o_bool create) {
    ot_definition **slot = &ot.catalog;
    while (*slot && strcmp((*slot)->name, name) < 0)
        slot = &(*slot)->next;
    if (*slot && !strcmp((*slot)->name, name))
        return *slot;
    if (!create)
        return NULL;
    ot_definition *d = calloc(1, sizeof *d);
    if (!d || !(d->name = strdup(name))) {
        free(d);
        og_error("allocation failed");
        return NULL;
    }
    d->next = *slot;
    *slot = d;
    return d;
}

static void ot_clear(ot_definition *d) {
    if (!d)
        return;
    ot.total -= d->count;
    for (size_t i = 0; i < d->count; i++) {
        ot.glob_bytes -= strlen(d->globs[i]);
        free(d->globs[i]);
    }
    free(d->globs);
    d->globs = NULL;
    d->count = d->capacity = 0;
}

static o_num ot_extend(ot_definition *d, const char *glob, size_t n) {
    // Self-inclusion can otherwise double the pattern count for every flag.
    if (ot.total >= 65536 || n > 16 * 1024 * 1024 - ot.glob_bytes)
        return og_error("too many file type globs");
    if (d->count == d->capacity) {
        size_t cap = d->capacity ? d->capacity * 2 : 4;
        char **globs = realloc(d->globs, cap * sizeof *globs);
        if (!globs)
            return og_error("allocation failed");
        d->capacity = cap;
        d->globs = globs;
    }
    if (!(d->globs[d->count] = strndup(glob, n)))
        return og_error("allocation failed");
    d->count++;
    ot.total++;
    ot.glob_bytes += n;
    return 0;
}

static o_num ot_catalog(void) {
    // The checked-in definitions are in lexical order. Insert backwards
    // so each new definition can be added at the head in constant time.
    for (size_t i = sizeof ot_types / sizeof *ot_types; i--;) {
        ot_definition *d = ot_type(ot_types[i].name, 1);
        if (!d)
            return 2;
        const char *rule = ot_types[i].globs;
        while (*rule) {
            size_t n = strcspn(rule, ";");
            if (ot_extend(d, rule, n))
                return 2;
            rule += n;
            if (*rule)
                rule++;
        }
    }
    return 0;
}

static o_bool ot_valid_name(const char *name) {
    if (!*name || !strcmp(name, "all") || !ot_match_ready())
        return 0;
    // Type names accept Unicode letters and numbers, without punctuation.
    int error;
    PCRE2_SIZE where;
    pcre2_code *code = pcre2_compile((PCRE2_SPTR)"\\A[\\p{L}\\p{N}]+\\z", PCRE2_ZERO_TERMINATED,
                                     PCRE2_UTF, &error, &where, NULL);
    if (!code)
        return 0;
    int rc = pcre2_match(code, (PCRE2_SPTR)name, strlen(name), 0, 0, ot.match, NULL);
    pcre2_code_free(code);
    return rc >= 0;
}

static o_num ot_define(char *spec) {
    char *rule = strchr(spec, ':');
    if (!rule || !rule[1])
        return og_error("expected TYPE:GLOB or TYPE:include:TYPES");
    *rule++ = 0;
    if (!ot_valid_name(spec))
        return og_error("invalid file type name");
    ot_definition *d = ot_type(spec, 1);
    if (!d)
        return 2;
    if (!strchr(rule, ':'))
        return ot_extend(d, rule, strlen(rule));
    if (strncmp(rule, "include:", 8))
        return og_error("invalid type include");
    char *names = rule + 8;
    size_t before = d->count;
    for (;;) {
        char *comma = strchr(names, ',');
        if (comma)
            *comma = 0;
        ot_definition *src = ot_type(names, 0);
        size_t count = src == d ? before : src ? src->count : 0;
        if (!count)
            return og_error("unknown included file type");
        for (size_t i = 0; i < count; i++)
            if (ot_extend(d, src->globs[i], strlen(src->globs[i])))
                return 2;
        if (!comma)
            return 0;
        names = comma + 1;
    }
}

static o_num ot_choose(const char *name, o_bool exclude) {
    o_bool all = !strcmp(name, "all");
    ot_definition *d = all ? ot.catalog : ot_type(name, 0);
    if (!d || (!all && !d->count))
        return og_error("unknown file type");
    for (; d; d = all ? d->next : NULL) {
        for (size_t i = 0; i < d->count; i++) {
            const char *glob = d->globs[i];
            if (ot_add(&ot.types, glob, strlen(glob), 0, OT_TYPE, exclude, 0))
                return 2;
        }
    }
    ot.typed |= !exclude;
    return 0;
}

static int ot_glob_order(const void *a, const void *b) {
    return strcmp(*(char *const *)a, *(char *const *)b);
}

static void ot_list_types(void) {
    for (ot_definition *d = ot.catalog; d; d = d->next) {
        if (!d->count)
            continue;
        qsort(d->globs, d->count, sizeof *d->globs, ot_glob_order);
        printf("%s: %s", d->name, d->globs[0]);
        for (size_t i = 1; i < d->count; i++)
            printf(", %s", d->globs[i]);
        putchar('\n');
    }
    og.hit = 1;
}

static o_num ot_apply(void) {
    if (ot.need_types) {
        if (ot_catalog())
            return 2;
        for (ot_arg *item = ot.first; item; item = item->next) {
            if (item->action == OT_CLEAR_TYPE)
                ot_clear(ot_type(item->text, 0));
            if (item->action == OT_ADD_TYPE && ot_define(item->text))
                return 2;
        }
    }
    for (ot_arg *item = ot.first; item; item = item->next) {
        char *s = item->text;
        if (item->action == OT_CLEAR_TYPE || item->action == OT_ADD_TYPE)
            continue;
        if (item->action == OT_SELECT_TYPE || item->action == OT_REJECT_TYPE) {
            if (ot_choose(s, item->action == OT_REJECT_TYPE))
                return 2;
            continue;
        }
        if (item->action == OT_FILE) {
            if (!ot.no_files)
                ot_load(&ot.ignore[OT_EXTRA], s, 0, 1);
            continue;
        }
        o_bool negative = item->action == OT_EXCLUDE_GLOB;
        size_t n = strlen(s);
        while (n && s[n - 1] == ' ' && (n < 2 || s[n - 2] != '\\'))
            n--;
        if (!n || (!negative && *s == '#') || (negative && n == 1 && *s == '!'))
            continue;
        if (ot_add(&ot.globs, s, n, 0, OT_GLOB, negative, ot.glob_case || item->action == OT_ICASE))
            return 2;
        ot.positive |= !ot.globs->exclude;
    }
    return og.failed ? 2 : 0;
}

static o_num o_tree_option(o_bytes name, o_bytes value) {
    if (ot.initialized)
        return og_error("options must precede traversal");
#define OT_OPT(s) o_equal(name, O_BYTES(s))
    if (OT_OPT("unrestricted")) {
        // Repeated -u adds exactly one change at a time. Earlier flags
        // can be reset independently between repeated occurrences.
        switch (++ot.unrestricted) {
        case 1:
            ot.no_dot = ot.no_vcs = ot.no_parent = ot.no_exclude = ot.no_global = 1;
            break;
        case 2:
            ot.hidden = 1;
            break;
        case 3:
            return o_search_option(O_BYTES("binary"), O_BYTES(""));
        default:
            return og_error("unrestricted may be given at most three times");
        }
    } else if (OT_OPT("no-ignore") || OT_OPT("ignore"))
        ot.no_dot = ot.no_vcs = ot.no_parent = ot.no_exclude = ot.no_global = OT_OPT("no-ignore");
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
    else if (OT_OPT("no-ignore-global") || OT_OPT("ignore-global"))
        ot.no_global = OT_OPT("no-ignore-global");
    else if (OT_OPT("no-ignore-files") || OT_OPT("ignore-files"))
        ot.no_files = OT_OPT("no-ignore-files");
    else if (OT_OPT("no-ignore-messages") || OT_OPT("ignore-messages"))
        ot.no_ignore_messages = OT_OPT("no-ignore-messages");
    else if (OT_OPT("ignore-file"))
        return ot_defer(OT_FILE, value);
    else if (OT_OPT("glob-case-insensitive") || OT_OPT("no-glob-case-insensitive"))
        ot.glob_case = OT_OPT("glob-case-insensitive");
    else if (OT_OPT("glob") || OT_OPT("iglob") || OT_OPT("glob-not"))
        return ot_defer(OT_OPT("glob-not") ? OT_EXCLUDE_GLOB
                        : OT_OPT("iglob") ? OT_ICASE
                                          : OT_INCLUDE, value);
    else if (OT_OPT("type") || OT_OPT("type-not") || OT_OPT("type-add") || OT_OPT("type-clear")) {
        ot.need_types = 1;
        return ot_defer(OT_OPT("type-add") ? OT_ADD_TYPE
                        : OT_OPT("type-clear") ? OT_CLEAR_TYPE
                        : OT_OPT("type-not") ? OT_REJECT_TYPE
                                             : OT_SELECT_TYPE, value);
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
    } else if (OT_OPT("path-separator")) {
        if (og_separator(&ot.path_separator, value))
            return 2;
        if (ot.path_separator.n > 1)
            return og_error("expected at most one path separator byte");
    } else if (OT_OPT("files") || OT_OPT("type-list")) {
        ot.files = OT_OPT("files");
        ot.list_types = !ot.files;
        ot.need_types |= ot.list_types;
    } else if (OT_OPT("hidden") || OT_OPT("no-hidden"))
        ot.hidden = OT_OPT("hidden");
    else if (OT_OPT("follow") || OT_OPT("no-follow"))
        ot.follow = OT_OPT("follow");
    else if (OT_OPT("one-file-system") || OT_OPT("no-one-file-system"))
        ot.same_device = OT_OPT("one-file-system");
    else if (OT_OPT("line-buffered") || OT_OPT("block-buffered"))
        ot.buffering = OT_OPT("line-buffered") ? OT_LINE_BUFFER : OT_BLOCK_BUFFER;
    else if (OT_OPT("no-line-buffered") || OT_OPT("no-block-buffered"))
        ot.buffering = OT_AUTO_BUFFER;
    else if (OT_OPT("max-depth") || OT_OPT("threads")) {
        o_result n = o_parse_u64(value);
        if (!n.ok)
            return og_error("invalid numeric traversal option");
        if (OT_OPT("max-depth")) {
            ot.limited = 1;
            ot.depth = n.value;
        } else {
            // Leave parallelism opt-in. Explicit -j0 requests the host count.
            o_num threads = n.value;
            if (!threads) {
                long cpus = sysconf(_SC_NPROCESSORS_ONLN);
                threads = cpus > 0 ? (o_num)cpus : 1;
            }
            ot.workers = threads < OT_MAX_WORKERS ? (unsigned)threads : OT_MAX_WORKERS;
        }
    } else if (OT_OPT("sort-files") || OT_OPT("no-sort-files")) {
        ot.sort = OT_OPT("sort-files") ? OT_PATH : OT_UNSORTED;
    } else if (OT_OPT("sort") || OT_OPT("sortr")) {
        if (o_equal(value, O_BYTES("path")))
            ot.sort = OT_PATH;
        else if (o_equal(value, O_BYTES("none")))
            ot.sort = OT_UNSORTED;
        else if (o_equal(value, O_BYTES("modified")))
            ot.sort = OT_MODIFIED;
        else if (o_equal(value, O_BYTES("accessed")))
            ot.sort = OT_ACCESSED;
        else if (o_equal(value, O_BYTES("created")))
            ot.sort = OT_CREATED;
        else
            return og_error("invalid traversal order");
        if (OT_OPT("sortr"))
            ot.sort = -ot.sort;
    } else {
        if (OT_OPT("no-filename") || OT_OPT("with-filename"))
            ot.filename = OT_OPT("no-filename") ? -1 : 1;
        return o_search_option(name, value);
    }
#undef OT_OPT
    return 0;
}

// --in and --in0 have to be expanded before choosing whether to display
// filenames, but their operands retain their position among other paths.
static o_num o_tree_read_list(o_bytes path, o_bool nul) {
    if (ot.initialized)
        return og_error("read file lists before traversal");
    ot_list *list = calloc(1, sizeof *list);
    if (!list)
        return og_error("allocation failed");
    if (ot.tail)
        ot.tail->next = list;
    else
        ot.lists = list;
    ot.tail = list;
    FILE *file = og_open(path);
    if (!file)
        return 2;
    if (file == stdin)
        ot.stdins++;
    char *line = NULL;
    size_t cap = 0;
    int sep = nul ? 0 : '\n';
    ssize_t length;
    while ((length = getdelim(&line, &cap, sep, file)) >= 0) {
        size_t n = length;
        if (n && line[n - 1] == sep) {
            n--;
            if (!nul && n && line[n - 1] == '\r')
                n--;
        }
        if (memchr(line, 0, n)) {
            og_error("NUL byte in --in path list, use --in0");
            break;
        }
        if (list->count == list->capacity) {
            if (list->count > PTRDIFF_MAX / sizeof *list->paths / 2) {
                og_error("too many listed paths");
                break;
            }
            size_t next = list->count ? list->count * 2 : 16;
            char **paths = realloc(list->paths, next * sizeof *paths);
            if (!paths) {
                og_error("allocation failed");
                break;
            }
            list->paths = paths;
            list->capacity = next;
        }
        char *name = strndup(line, n);
        if (!name) {
            og_error("allocation failed");
            break;
        }
        list->paths[list->count++] = name;
        ot.listed++;
        if (n == 1 && *name == '-')
            ot.stdins++;
    }
    if (!feof(file) && !og.failed)
        og_error("cannot read path list");
    free(line);
    if (file != stdin)
        fclose(file);
    return og.failed ? 2 : 0;
}

static o_num o_tree_list_count(o_bool stdin_only) { return stdin_only ? ot.stdins : ot.listed; }

static o_num o_tree_init(void) {
    if (ot.initialized || og.failed)
        return og_error("invalid traversal state");
    // struct stat has no creation time on this Linux host. Do not
    // substitute inode change time, which changes on chmod and rename.
    if (abs(ot.sort) == OT_CREATED)
        return og_error("sorting by creation time is unavailable");
    // Configure stdio once, before --type-list or any search can write.
    if (ot.buffering != OT_AUTO_BUFFER &&
        setvbuf(stdout, NULL, ot.buffering == OT_LINE_BUFFER ? _IOLBF : _IOFBF, BUFSIZ))
        return og_error("cannot set output buffering");
    if (ot_apply())
        return 2;
    ot.pending = ot.lists;
    ot.initialized = 1;
    if (ot.list_types) {
        ot_list_types();
        return 0;
    }
    return ot.files ? 0 : o_search_init();
}

static struct timespec ot_timestamp(const struct stat *st) {
    return abs(ot.sort) == OT_ACCESSED ? st->st_atim : st->st_mtim;
}

static int ot_time_order(struct timespec a, struct timespec b) {
    if (a.tv_sec != b.tv_sec)
        return a.tv_sec > b.tv_sec ? 1 : -1;
    return (a.tv_nsec > b.tv_nsec) - (a.tv_nsec < b.tv_nsec);
}

static int ot_compare(const FTSENT **left, const FTSENT **right) {
    return strcmp((*left)->fts_name, (*right)->fts_name);
}

// A path is an ordered sequence of components. For example a/x precedes
// a+ even though the slash byte comes after the plus byte in ASCII.
static int ot_path_order(const char *a, const char *b) {
    while (*a && *a == *b) {
        a++;
        b++;
    }
    if (!*a || !*b)
        return !!*a - !!*b;
    if (*a == '/' || *b == '/')
        return (*b == '/') - (*a == '/');
    return (unsigned char)*a - (unsigned char)*b;
}

// Ascending path order streams one sorted directory at a time. Reverse
// order and time-based sorts interleave files from all roots, retaining
// discovery order when keys compare equal.
static int ot_file_order(const void *left, const void *right) {
    const ot_operand *a = left, *b = right;
    int order;
    if (abs(ot.sort) == OT_PATH)
        order = ot_path_order(a->path, b->path);
    else if (a->timed != b->timed)
        order = a->timed ? -1 : 1;
    else
        order = ot_time_order(a->time, b->time);
    if (!order)
        return (a->index > b->index) - (a->index < b->index);
    return ot.sort > 0 ? order : (order < 0 ? 1 : -1);
}

// Open the original name, even when the displayed path contains a NUL
// separator or the file found by an implicit directory search is named "-".
static o_num ot_visit(o_bytes source, o_bool implicit) {
    o_bytes path = source;
    if (o_equal(source, O_BYTES("-")))
        path = O_BYTES("<stdin>");
    else if (implicit && path.n >= 2 && !memcmp(path.p, "./", 2)) {
        path.p += 2;
        path.n -= 2;
    }
    char *display = NULL;
    if (ot.path_separator.n && (ot.files || og.mode != OG_JSON) && memchr(path.p, '/', path.n)) {
        display = og_copy(path);
        if (!display)
            return og_error("allocation failed");
        for (size_t i = 0; i < path.n; i++)
            if (display[i] == '/')
                display[i] = ot.path_separator.p[0];
        path.p = (unsigned char *)display;
    }
    o_num status = 0;
    if (ot.files) {
        if (!og.quiet)
            og_path(path, '\n');
        og.hit = 1;
    } else {
        status = og_search_source(source, path, ot.discovered);
    }
    free(display);
    return status;
}

// Pending operands own their names and keep the display policy in effect
// when they were selected. A range never changes its caller's policy.
static o_num ot_visit_range(size_t start, size_t end) {
    o_bool filename = og.filename, discovered = ot.discovered;
    o_num status = 1;
    for (size_t i = start; i < end && !(og.quiet && og.hit); i++) {
        const ot_operand *item = ot.operands + i;
        og.filename = item->filename;
        ot.discovered = item->discovered;
        o_bytes path = {(unsigned char *)item->path, strlen(item->path)};
        o_num code = ot_visit(path, item->implicit);
        if (status == 1 || code == 2)
            status = code;
    }
    og.filename = filename;
    ot.discovered = discovered;
    return status;
}

static void ot_clear_paths(void) {
    for (size_t i = 0; i < ot.length; i++)
        free(ot.operands[i].path);
    ot.length = 0;
}

#include "tree_jobs.h"

static o_num ot_collect(o_bytes path, o_bool implicit, const struct stat *st) {
    if (!ot.batching && (ot.sort == OT_UNSORTED || ot.sort == OT_PATH))
        return ot_visit(path, implicit);
    if (ot.length == ot.allocated) {
        if (ot.length > PTRDIFF_MAX / sizeof(ot_operand) / 2)
            return og_error("too many paths");
        size_t count = ot.length ? ot.length * 2 : 8;
        ot_operand *list = realloc(ot.operands, count * sizeof *list);
        if (!list)
            return og_error("allocation failed");
        ot.allocated = count;
        ot.operands = list;
    }
    char *name = og_copy(path);
    if (!name)
        return og_error("allocation failed");
    ot_operand item = {.path = name, .index = ot.length, .implicit = implicit,
                       .filename = og.filename, .discovered = ot.discovered};
    if (abs(ot.sort) != OT_PATH && st) {
        item.timed = 1;
        item.time = ot_timestamp(st);
    }
    ot.operands[ot.length++] = item;
    if (ot.batching)
        return ot.length == OT_BATCH_PATHS ? ot_flush_batch() : 1;
    return 0;
}

static void ot_problem(const char *path, int error) {
    if (!og.no_messages)
        fprintf(stderr, "ogrep: %s: %s\n", path, strerror(error));
    og.failed = 1;
}

#include "tree_walk.h"

static o_num ot_walk(o_bytes path, o_bool implicit) {
    if (!ot.initialized)
        return og_error("call tree_init first");
    if (ot.list_types || (og.quiet && og.hit))
        return 0;
    if (o_equal(path, O_BYTES("-")))
        return ot_collect(path, 0, NULL);
    if (!path.n) {
        ot_problem("", ENOENT);
        return 2;
    }
    if (memchr(path.p, 0, path.n))
        return og_error("NUL in file name");
    char *root = og_copy(path);
    if (!root)
        return og_error("allocation failed");
    if (!ot.cwd && root[0] == '/') {
        ot.cwd = getcwd(NULL, 0);
        ot.cwd_len = ot.cwd ? strlen(ot.cwd) : 0;
    }
    char *paths[] = {root, NULL};
    int flags = FTS_NOCHDIR | (ot.follow ? FTS_LOGICAL : FTS_PHYSICAL | FTS_COMFOLLOW);
    if (ot.same_device)
        flags |= FTS_XDEV;
    FTS *walker = fts_open(paths, flags, ot.sort == OT_PATH ? ot_compare : NULL);
    if (!walker) {
        ot_problem(root, errno);
        free(root);
        return 2;
    }
    // FTS collapses repeated trailing slashes on a directory operand.
    // Keep the original spelling for paths shown to callers.
    size_t prefix = path.n;
    while (prefix > 1 && path.p[prefix - 1] == '/' && path.p[prefix - 2] == '/')
        prefix--;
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
        ot_entry entry = ot_from_fts(e);
        if (e->fts_level && ((e->fts_info == FTS_F && ot_skip_file(e->fts_statp)) || ot_skip(&entry))) {
            if (directory)
                fts_set(walker, e, FTS_SKIP);
            continue;
        }
        if (directory) {
            if (!ot.files && !ot.checked_output) {
                struct stat st;
                ot.checked_output = 1;
                if (!fstat(STDOUT_FILENO, &st) && S_ISREG(st.st_mode)) {
                    ot.regular_output = 1;
                    ot.output_device = st.st_dev;
                    ot.output_inode = st.st_ino;
                }
            }
            og.filename = ot.filename >= 0;
            ot.discovered = 1;
            if (!e->fts_level && (ot.sort == OT_UNSORTED || ot.sort == OT_PATH))
                ot.batching = ot_can_batch();
            if (ot.limited && (o_num)e->fts_level >= ot.depth) {
                fts_set(walker, e, FTS_SKIP);
                continue;
            }
#ifdef OT_DIRECTORY_TYPES
            if (!e->fts_level && !ot.follow && !ot.same_device) {
                status = ot_physical(root, path.n, implicit, &scope);
                break;
            }
#endif
            if (ot_directory(&scope, &entry, OT_ALL_MARKS)) {
                status = 2;
                break;
            }
        } else if (e->fts_info == FTS_F || (!e->fts_level && e->fts_info == FTS_DEFAULT)) {
            o_bytes source = {(unsigned char *)e->fts_path, e->fts_pathlen};
            unsigned char *expanded = NULL;
            if (prefix < path.n && e->fts_level && prefix <= source.n) {
                size_t n = path.n + source.n - prefix;
                expanded = malloc(n);
                if (!expanded) {
                    status = og_error("allocation failed");
                    break;
                }
                memcpy(expanded, path.p, path.n);
                memcpy(expanded + path.n, source.p + prefix, source.n - prefix);
                source = (o_bytes){expanded, n};
            }
            o_num code = ot_collect(source, implicit, e->fts_statp);
            free(expanded);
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
    free(ot.absolute);
    ot.absolute = NULL;
    if (fts_close(walker)) {
        ot_problem(root, errno);
        status = 2;
    }
    if (ot.batching) {
        o_num code = ot_flush_batch();
        if (status == 1 || code == 2)
            status = code;
        ot.batching = 0;
    }
    free(root);
    og.filename = old_filename;
    ot.discovered = 0;
    return status;
}

// Ripgrep's automatic mapped-file count semantics apply only to at most
// ten regular operands. A single directory, stream or missing path puts
// every operand on streaming count semantics, even the preceding files.
static o_num o_tree_probe_counts(o_num paths) {
    if (paths < 2 || ot.files || ot.list_types || og.text || og.null_data ||
        (og.mode != OG_COUNT && og.mode != OG_OCCURRENCES))
        return 0;
    og.stream_counts = paths > 10;
    ot.probing = !og.stream_counts;
    return ot.probing;
}

static o_num o_tree_input(o_bytes path) {
    if (!ot.probing)
        return ot_walk(path, 0);
    if (og.stream_counts)
        return 0;
    if (o_equal(path, O_BYTES("-"))) {
        og.stream_counts = 1;
        return 0;
    }
    char *name = og_copy(path);
    if (!name)
        return og_error("allocation failed");
    struct stat st;
    og.stream_counts = stat(name, &st) || !S_ISREG(st.st_mode);
    free(name);
    return 0;
}

static o_num o_tree_resume_inputs(void) {
    ot.probing = 0;
    ot.pending = ot.lists;
    return 0;
}

static o_num o_tree_input_list(void) {
    ot_list *list = ot.pending;
    if (!ot.initialized || !list)
        return og_error("missing path list");
    ot.pending = list->next;
    for (size_t i = 0; i < list->count && !(og.quiet && og.hit); i++) {
        const char *path = list->paths[i];
        o_tree_input((o_bytes){(const unsigned char *)path, strlen(path)});
    }
    return 0;
}

static o_num o_tree_default(void) {
    if (ot.lists && !ot.list_types)
        return og_error("expected at least one path from --in or --in0");
    // A pipe, regular file or socket supplies data. An inherited terminal
    // or /dev/null leaves ripgrep's default directory search enabled.
    struct stat st;
    if (!ot.files && !fstat(STDIN_FILENO, &st) &&
        (S_ISFIFO(st.st_mode) || S_ISREG(st.st_mode) || S_ISSOCK(st.st_mode)))
        return ot_walk(O_BYTES("-"), 0);
    return ot_walk(O_BYTES("."), 1);
}

static o_num o_tree_finish(void) {
    if (ot.length > 1)
        qsort(ot.operands, ot.length, sizeof *ot.operands, ot_file_order);
    ot_emit_sorted();
    ot_clear_paths();
    free(ot.operands);
    while (ot.lists) {
        ot_list *list = ot.lists;
        ot.lists = list->next;
        for (size_t i = 0; i < list->count; i++)
            free(list->paths[i]);
        free(list->paths);
        free(list);
    }
    while (ot.first) {
        ot_arg *item = ot.first;
        ot.first = item->next;
        free(item);
    }
    while (ot.catalog) {
        ot_definition *d = ot.catalog;
        ot.catalog = d->next;
        ot_clear(d);
        free(d->name);
        free(d);
    }
    ot_pop(&ot.types, NULL);
    ot_pop(&ot.globs, NULL);
    for (size_t i = 0; i < OT_SOURCES; i++)
        ot_pop(&ot.ignore[i], NULL);
    free(ot.cwd);
    free((void *)ot.path_separator.p);
    pcre2_match_data_free(ot.match);
    memset(&ot, 0, sizeof ot);
    return o_search_finish();
}
