// POSIX host. The generated module owns every iterator and every borrowed view.
static char **o_args;
static o_num o_arg_count;
static o_num o_argc(void) { return o_arg_count; }
static o_bytes o_arg(o_num index) {
    if (index >= o_arg_count)
        return O_BYTES("");
    const char *arg = o_args[index + 1];
    return (o_bytes){(const unsigned char *)arg, strlen(arg)};
}

static void o_fail(const char *reason) {
    fprintf(stderr, "oil: %s\n", reason);
    exit(2);
}
// The generated expression frees *owner on every normal result path.
// Grow only as input arrives and probe for excess without truncating data.
static o_result o_read_file(o_bytes path, o_num limit, unsigned char **owner) {
    if (path.n >= PTRDIFF_MAX || memchr(path.p, 0, path.n))
        return o_err(5);
    char *name = malloc(path.n + 1);
    if (!name)
        return o_err(7);
    memcpy(name, path.p, path.n);
    name[path.n] = 0;
    int fd = open(name, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    free(name);
    if (fd < 0)
        return o_err(5);

    o_result result = o_err(5);
    struct stat info;
    if (fstat(fd, &info) || !S_ISREG(info.st_mode) || info.st_size < 0)
        goto done;
    if ((o_num)info.st_size > limit || info.st_size > PTRDIFF_MAX) {
        result = o_err(6);
        goto done;
    }
    size_t used = 0, cap = 0;
    unsigned char chunk[16384];
    for (;;) {
        o_num left = limit - used;
        size_t request = left < sizeof chunk ? (size_t)left + 1 : sizeof chunk;
        ssize_t n = read(fd, chunk, request);
        if (n < 0 && errno == EINTR)
            continue;
        if (n < 0)
            break;
        if ((o_num)n > left || (size_t)n > PTRDIFF_MAX - used) {
            result = o_err(6);
            break;
        }
        // Maintain a non-null pointer even for zero-length slices.
        if (!cap || used + n > cap) {
            size_t next = cap && cap <= PTRDIFF_MAX / 2 ? cap * 2 : used + n;
            if (next < used + n)
                next = used + n;
            if (next > limit)
                next = limit;
            unsigned char *p = realloc(*owner, next ? next : 1);
            if (!p) {
                result = o_err(7);
                break;
            }
            *owner = p;
            cap = next;
        }
        if (!n) {
            result = o_ok(used);
            break;
        }
        memcpy(*owner + used, chunk, n);
        used += n;
    }
done:
    if (close(fd))
        return o_err(5);
    return result;
}

static o_unit o_put_bytes(o_bytes b, int newline) {
    if (fwrite_unlocked(b.p, 1, b.n, stdout) != b.n || (newline && putchar_unlocked('\n') == EOF))
        o_fail("stdout write failed");
    return 0;
}
static o_unit o_put_num(o_num n, int newline) {
    unsigned char buf[20], *end = buf + sizeof buf, *p = end;
    do {
        *--p = '0' + n % 10;
        n /= 10;
    } while (n);
    return o_put_bytes((o_bytes){p, end - p}, newline);
}
static o_unit o_put_bool(o_bool b, int newline) {
    return o_put_bytes(b ? O_BYTES("true") : O_BYTES("false"), newline);
}
#define O_PUT(x, nl)                                                                               \
    _Generic((x), o_bytes: o_put_bytes, o_num: o_put_num, default: o_put_bool)(x, nl)
#define o_print(x) O_PUT(x, 1)
#define o_write(x) O_PUT(x, 0)

typedef struct {
    unsigned char *buf;
    size_t pos, end, cap;
} o_lines;
static void *o_resize(void *ptr, size_t count) {
    void *r = realloc(ptr, count);
    if (!r)
        o_fail("host allocation failed");
    return r;
}
static o_lines o_lines_start(void) { return (o_lines){o_resize(NULL, 65536), 0, 0, 65536}; }
static o_bool o_lines_next(o_lines *it, o_bytes *out) {
    size_t searched = 0;
    for (;;) {
        unsigned char *p = it->buf + it->pos;
        size_t n = it->end - it->pos;
        unsigned char *nl = memchr(p + searched, '\n', n - searched);
        if (nl) {
            *out = (o_bytes){p, nl - p};
            it->pos += out->n + 1;
            return 1;
        }
        if (it->pos && n)
            memmove(it->buf, p, n);
        it->pos = 0;
        it->end = searched = n;
        if (n == it->cap) {
            if (n > PTRDIFF_MAX / 2)
                o_fail("input line too long");
            it->cap *= 2;
            it->buf = o_resize(it->buf, it->cap);
        }
        ssize_t count;
        do {
            count = read(0, it->buf + n, it->cap - n);
        } while (count < 0 && errno == EINTR);
        if (count < 0)
            o_fail("stdin read failed");
        if (!count) {
            *out = (o_bytes){it->buf, n};
            it->pos = n;
            return n != 0;
        }
        it->end += count;
    }
}
static void o_lines_end(o_lines *it) { free(it->buf); }

// Look for a possible first byte of a match. Check two adjacent bytes in
// parallel. Use the scalar path for tails and CPUs without AVX2.
#ifdef __x86_64__
__attribute__((target("avx2,popcnt"))) static size_t o_candidate(const unsigned char *p, size_t n,
                                                          o_bytes pattern, o_num *number) {
    typedef char lane __attribute__((ext_vector_type(32)));
    size_t i = 0, lines = 0;
    for (; n - i >= 33; i += 32) {
        lane a, b;
        memcpy(&a, p + i, 32);
        memcpy(&b, p + i + 1, 32);
        lane ok = (a == (char)pattern.p[0]) & (b == (char)pattern.p[1]);
        unsigned hits = __builtin_ia32_pmovmskb256(ok);
        if (number) {
            // Only delimiters strictly before the first candidate are skipped.
            unsigned before = hits ? (hits & -hits) - 1 : ~0U;
            unsigned lf = __builtin_ia32_pmovmskb256(a == '\n');
            lines += __builtin_popcount(lf & before);
        }
        if (hits) {
            i += __builtin_ctz(hits);
            break;
        }
    }
    if (number)
        *number = o_sat_add(*number, lines);
    return i;
}
#endif
static o_bool o_can_filter(o_bytes pattern) {
    return pattern.n >= 2 && !memchr(pattern.p, '\n', pattern.n);
}
static o_bool o_line_step(o_lines *it, o_bytes *out, o_num *number) {
    if (!o_lines_next(it, out))
        return 0;
    if (number)
        *number = o_sat_add(*number, 1);
    return 1;
}
static o_bool o_lines_filter(o_lines *it, o_bytes *out, o_bytes pattern, o_bool fast,
                             o_num *number) {
    if (!fast) {
        while (o_line_step(it, out, number))
            if (o_contains(*out, pattern))
                return 1;
        return 0;
    }
    for (;;) {
        const unsigned char *p = it->buf + it->pos;
        size_t n = it->end - it->pos, skip = 0;
#ifdef __x86_64__
        if (pattern.n >= 2 && __builtin_cpu_supports("avx2") && __builtin_cpu_supports("popcnt"))
            skip = o_candidate(p, n, pattern, number);
#endif
        // The loop preheader excludes patterns containing LF. On a complete match
        // the line's start is needed only if the body actually reads it.
        if (pattern.n <= n - skip && o_prefix(p + skip, pattern)) {
            size_t past = skip + pattern.n;
            const unsigned char *end = memchr(p + past, '\n', n - past);
            if (end) {
                const unsigned char *last = memrchr(p, '\n', skip);
                const unsigned char *start = last ? last + 1 : p;
                *out = (o_bytes){start, end - start};
                it->pos = (size_t)(end - it->buf) + 1;
                if (number)
                    *number = o_sat_add(*number, 1);
                return 1;
            }
        }
        // Discard only whole nonmatching lines. A pattern can span two reads.
        if (skip) {
            const unsigned char *last = memrchr(p, '\n', skip);
            if (last)
                it->pos = (size_t)(last - it->buf) + 1;
        }
        if (!o_line_step(it, out, number))
            return 0;
        if (o_contains(*out, pattern))
            return 1;
    }
}

#ifdef O_JSON
#include <yyjson.h>
typedef yyjson_val *o_json;
typedef struct {
    o_lines lines;
    yyjson_doc *doc;
    yyjson_alc pool;
    void *buf;
    size_t cap;
} o_json_lines;
static o_json_lines o_json_lines_start(void) { return (o_json_lines){.lines = o_lines_start()}; }
static o_bool o_json_lines_next(o_json_lines *it, o_json *out) {
    o_bytes line;
    if (!o_lines_next(&it->lines, &line))
        return 0;
    yyjson_doc_free(it->doc);
    size_t need = yyjson_read_max_memory_usage(line.n, 0);
    if (!need)
        o_fail("JSON record too large");
    if (it->cap < need) {
        it->cap = need < 16384 ? 16384 : need;
        it->buf = o_resize(it->buf, it->cap);
        if (!yyjson_alc_pool_init(&it->pool, it->buf, it->cap))
            o_fail("JSON allocation failed");
    }
    it->doc = yyjson_read_opts((char *)line.p, line.n, 0, &it->pool, NULL);
    if (!it->doc)
        o_fail("invalid JSON record");
    *out = yyjson_doc_get_root(it->doc);
    return 1;
}
static void o_json_lines_end(o_json_lines *it) {
    yyjson_doc_free(it->doc);
    free(it->buf);
    o_lines_end(&it->lines);
}
static inline o_json o_get(o_json obj, o_bytes key) {
    return yyjson_obj_getn(obj, (const char *)key.p, key.n);
}
static inline o_bytes o_string_or(o_json val, o_bytes fallback) {
    return yyjson_is_str(val)
               ? (o_bytes){(const unsigned char *)yyjson_get_str(val), yyjson_get_len(val)}
               : fallback;
}
#else
typedef void *o_json;
#endif

// Depth-first, physical traversal, including ".". The path stays valid until
// the next call. Metadata is loaded on demand for block accounting.
typedef struct {
    o_bytes path;
    int parent;
    const char *name;
    unsigned char kind;
} o_entry;
typedef struct o_dir {
    DIR *dir;
    size_t length;
    struct o_dir *parent;
} o_dir;
typedef struct {
    char *path;
    size_t cap;
    o_dir *top;
    int first;
} o_walk;
static void o_push(o_walk *it, int fd, size_t length) {
    o_dir *dir = o_resize(NULL, sizeof(*dir));
    if (fd < 0 || !(dir->dir = fdopendir(fd)))
        o_fail("could not open directory");
    dir->length = length;
    dir->parent = it->top;
    it->top = dir;
}
static o_walk o_walk_start(void) {
    o_walk it = {.path = o_resize(NULL, 4096), .cap = 4096, .first = 1};
    strcpy(it.path, ".");
    o_push(&it, open(".", O_DIRECTORY | O_RDONLY), 1);
    return it;
}
static o_bool o_walk_next(o_walk *it, o_entry *out) {
    if (it->first) {
        it->first = 0;
        *out = (o_entry){O_BYTES("."), AT_FDCWD, ".", DT_DIR};
        return 1;
    }
    while (it->top) {
        o_dir *dir = it->top;
        errno = 0;
        struct dirent *d = readdir(dir->dir);
        if (!d) {
            if (errno || closedir(dir->dir))
                o_fail("could not read directory");
            it->top = dir->parent;
            free(dir);
            continue;
        }
        const char *s = d->d_name;
        if (!strcmp(s, ".") || !strcmp(s, ".."))
            continue;
        size_t n = strlen(s);
        if (dir->length > (SIZE_MAX / 2) - n - 2)
            o_fail("path too long");
        size_t length = dir->length + 1 + n;
        if (length >= it->cap) {
            it->cap = length * 2;
            it->path = o_resize(it->path, it->cap);
        }
        it->path[dir->length] = '/';
        memcpy(it->path + dir->length + 1, s, n + 1);
        unsigned char kind = d->d_type;
        int fd = dirfd(dir->dir);
        if (kind == DT_UNKNOWN) {
            struct stat st;
            if (fstatat(fd, s, &st, AT_SYMLINK_NOFOLLOW))
                o_fail("could not stat entry");
            kind = IFTODT(st.st_mode);
        }
        *out = (o_entry){{(const unsigned char *)it->path, length}, fd, s, kind};
        if (kind == DT_DIR)
            o_push(it, openat(fd, s, O_RDONLY | O_DIRECTORY | O_NOFOLLOW), length);
        return 1;
    }
    return 0;
}
static void o_walk_end(o_walk *it) { free(it->path); }
static inline o_bytes o_path(o_entry entry) { return entry.path; }
static inline o_bool o_directory(o_entry entry) { return entry.kind == DT_DIR; }
static inline o_bool o_regular(o_entry entry) { return entry.kind == DT_REG; }
static inline o_num o_blocks512(o_entry entry) {
    struct stat st;
    if (fstatat(entry.parent, entry.name, &st, AT_SYMLINK_NOFOLLOW) || st.st_blocks < 0)
        o_fail("could not read allocated blocks");
    return st.st_blocks;
}
static inline o_num o_file_size(o_entry entry) {
    struct stat st;
    if (fstatat(entry.parent, entry.name, &st, AT_SYMLINK_NOFOLLOW) || st.st_size < 0)
        o_fail("could not read file size");
    return st.st_size;
}
