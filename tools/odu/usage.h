// Native du engine. Options and paths may be borrowed Oil slices. Finish owns
// traversal, output and cleanup, including after a rejected option or input.
#pragma once
#include <limits.h>

typedef struct {
    char **items;
    size_t len, cap;
} od_strings;

static struct {
    od_strings paths;
    o_bool failed, all, apparent, bytes, inodes, total, separate, nul, summarize, depth_set;
    o_num max_depth, grand;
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

static o_num o_du_option(o_bytes name, o_bytes value) {
    if (od.failed)
        return 1;
#define OD_OPT(s) o_equal(name, O_BYTES(s))
    if (OD_OPT("max-depth"))
        return od_depth(value);
    if (value.n)
        return od_error("option does not take a value");
    if (OD_OPT("all"))
        od.all = 1;
    else if (OD_OPT("apparent-size"))
        od.apparent = 1;
    else if (OD_OPT("bytes"))
        od.apparent = od.bytes = 1;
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

static void od_print(o_num amount, const char *path) {
    o_num unit = od.bytes || od.inodes ? 1 : 1024;
    printf("%llu\t%s%c", amount / unit + (amount % unit != 0), path, od.nul ? 0 : '\n');
}

// Keep a single growable display path. Directory-relative lookups allow the
// names produced while descending a tree to exceed PATH_MAX.
typedef struct od_dir {
    struct od_dir *parent;
    DIR *stream;
    size_t length;
    o_num amount;
} od_dir;

typedef struct {
    od_dir *top;
    char *path;
    size_t cap, depth;
} od_walk;

static void od_record(od_walk *w, o_num amount, o_bool directory) {
    if ((!w->depth || directory || od.all) && w->depth <= od.max_depth)
        od_print(amount, w->path);
    if (w->top && !(directory && od.separate))
        w->top->amount = o_sat_add(w->top->amount, amount);
}

static void od_visit(od_walk *w, int parent, const char *name, size_t length) {
    struct stat st;
    if (fstatat(parent, name, &st, AT_SYMLINK_NOFOLLOW)) {
        od_path_error("cannot access", w->path);
        return;
    }
    o_num amount = od_usage(&st);
    od.grand = o_sat_add(od.grand, amount);
    if (!S_ISDIR(st.st_mode)) {
        od_record(w, amount, 0);
        return;
    }
    int fd = openat(parent, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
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
    *dir = (od_dir){w->top, stream, length, amount};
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
        for (size_t i = 0; i < od.paths.len; ++i)
            od_traverse(od.paths.items[i]);
        if (od.total)
            od_print(od.grand, "total");
        if (fflush(stdout) || ferror(stdout))
            od_error("write error");
    }
    o_num status = od.failed;
    od_free_strings(&od.paths);
    memset(&od, 0, sizeof od);
    return status;
}
