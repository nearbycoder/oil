// Native du engine. Options and paths may be borrowed Oil slices. Finish owns
// traversal, output and cleanup, including after a rejected option or input.
#pragma once
#include <ctype.h>
#include <limits.h>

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

typedef struct {
    o_num unit;
    unsigned human_base;
    char suffix[4];
} od_format;

static struct {
    od_strings paths;
    o_bool failed, all, apparent, inodes, total, separate, nul, summarize, depth_set;
    o_bool count_links, one_fs, upper_limit;
    od_follow follow;
    od_format format;
    od_id *seen;
    size_t used, capacity;
    o_num max_depth, grand, threshold;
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

static o_num o_du_input(o_bytes path) {
    return od.failed || od_append(&od.paths, path);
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
static o_bool od_size(const char *s, od_format *out, o_bool *upper_limit) {
    if (!upper_limit && *s == '\'')
        ++s; // Grouping has no effect in the C locale.
    if (!*s)
        return 0;
    *out = (od_format){.unit = 1};
    if (!upper_limit) {
        size_t len = strlen(s);
        if (!strncmp("human-readable", s, len) || !strncmp("si", s, len)) {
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
        if (!strchr(upper_limit ? "kKmMGTPEZYRQ" : "kKmMgGtTPEZY", *end))
            return 0;
        char prefix = toupper((unsigned char)*end);
        size_t power = strchr(od_prefixes, prefix) - od_prefixes;
        const char *suffix = end + 1;
        o_bool decimal = !strcmp(suffix, "B") || !strcmp(suffix, "D");
        if (!decimal && *suffix && strcmp(suffix, "iB"))
            return 0;
        if (end == s) {
            out->unit = 1;
            out->suffix[0] = prefix == 'K' && *suffix == 'B' ? 'k' : prefix;
            if (*suffix != 'D')
                strcpy(out->suffix + 1, suffix);
        }
        for (size_t i = 0; i < power; ++i) {
            o_result n = o_checked_mul(out->unit, decimal ? 1000 : 1024);
            if (!n.ok)
                return 0;
            out->unit = n.value;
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
        return od_error(threshold ? "invalid --threshold argument" : "invalid --block-size argument");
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
        if (!value || !od_size(value, &od.format, NULL))
            od.format = (od_format){.unit = getenv("POSIXLY_CORRECT") ? 512 : 1024};
    }
    if (od.inodes) {
        od.format.unit = 1;
        strcpy(od.format.suffix, strchr(od.format.suffix, 'B') ? "B" : "");
    }
}

static o_num o_du_option(o_bytes name, o_bytes value) {
    if (od.failed)
        return 1;
#define OD_OPT(s) o_equal(name, O_BYTES(s))
    if (OD_OPT("max-depth"))
        return od_depth(value);
    if (OD_OPT("block-size") || OD_OPT("threshold"))
        return od_size_option(value, OD_OPT("threshold"));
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

static void od_print(o_num amount, const char *path) {
    if (od.format.human_base)
        od_human(amount, od.format.human_base);
    else
        printf("%llu%s", od_ceil(amount, od.format.unit), od.format.suffix);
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

// Keep a single growable display path. Directory-relative lookups allow the
// names produced while descending a tree to exceed PATH_MAX.
typedef struct od_dir {
    struct od_dir *parent;
    DIR *stream;
    size_t length;
    o_num amount;
    od_id id;
} od_dir;

typedef struct {
    od_dir *top;
    char *path;
    size_t cap, depth;
} od_walk;

static void od_record(od_walk *w, o_num amount, o_bool directory) {
    o_bool show = od.upper_limit ? amount <= od.threshold : amount >= od.threshold;
    if (show && (!w->depth || directory || od.all) && w->depth <= od.max_depth)
        od_print(amount, w->path);
    if (w->top && !(directory && od.separate))
        w->top->amount = o_sat_add(w->top->amount, amount);
}

static void od_visit(od_walk *w, int parent, const char *name, size_t length) {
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
    o_bool remember = !od.count_links &&
                      (od.paths.len > 1 || od.follow == OD_LOGICAL ||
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
    o_num amount = od_usage(&st);
    od.grand = o_sat_add(od.grand, amount);
    if (!S_ISDIR(st.st_mode)) {
        od_record(w, amount, 0);
        return;
    }
    int flags = O_RDONLY | O_DIRECTORY | O_CLOEXEC;
    int fd = openat(parent, name, follow ? flags : flags | O_NOFOLLOW);
    DIR *stream = fd < 0 ? NULL : fdopendir(fd);
    if (!stream) {
        od_path_error("cannot read directory", w->path);
        if (fd >= 0)
            close(fd);
        od_record(w, amount, 1);
        return;
    }
    od_dir *dir = malloc(sizeof(*dir));
    if (!dir) {
        closedir(stream);
        od_error("allocation failed");
        return;
    }
    *dir = (od_dir){w->top, stream, length, amount, id};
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
        errno = 0;
        struct dirent *entry = readdir(dir->stream);
        if (!entry) {
            w.path[dir->length] = 0;
            if (errno)
                od_path_error("reading directory", w.path);
            if (closedir(dir->stream))
                od_path_error("closing directory", w.path);
            w.top = dir->parent;
            w.depth--;
            od_record(&w, dir->amount, 1);
            free(dir);
            continue;
        }
        const char *name = entry->d_name;
        if (!strcmp(name, ".") || !strcmp(name, ".."))
            continue;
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
        od_visit(&w, dirfd(dir->stream), name, len);
    }
    free(w.path);
}

static o_num o_du_finish(void) {
    if (od.summarize && od.all)
        od_error("cannot both summarize and show all entries");
    if (od.summarize && od.depth_set && od.max_depth)
        od_error("summarizing conflicts with --max-depth");
    if (!od.depth_set && !od.summarize)
        od.max_depth = ~0ULL;
    if (!od.paths.len)
        o_du_input(O_BYTES("."));
    if (!od.failed) {
        if (od.summarize && od.depth_set)
            fprintf(stderr, "odu: warning: summarizing is the same as using --max-depth=0\n");
        if (od.inodes && od.apparent)
            fprintf(stderr, "odu: warning: options --apparent-size and -b are ineffective with --inodes\n");
        od_units();
        for (size_t i = 0; i < od.paths.len; ++i)
            od_traverse(od.paths.items[i]);
        if (od.total)
            od_print(od.grand, "total");
        if (fflush(stdout) || ferror(stdout))
            od_error("write error");
    }
    o_num status = od.failed;
    od_free_strings(&od.paths);
    free(od.seen);
    memset(&od, 0, sizeof od);
    return status;
}
