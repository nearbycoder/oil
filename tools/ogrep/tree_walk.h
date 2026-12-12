// Fast physical walks. Keep one compact list per active directory and close
// the stream before descending. FTS remains responsible for logical walks,
// mount boundaries and platforms without directory-entry type information.
#if defined(DT_REG) && defined(DT_DIR) && defined(DT_UNKNOWN) && defined(AT_SYMLINK_NOFOLLOW)
#define OT_DIRECTORY_TYPES 1

typedef struct {
    union {
        size_t offset;
        const char *name;
    };
    size_t length;
    int error;
    o_bool directory;
} ot_child;

typedef struct ot_frame {
    struct ot_frame *up;
    char *path, *names;
    size_t length, path_capacity, used, capacity;
    ot_child *items;
    size_t count, allocated, next;
    int depth, error;
    unsigned marks;
    o_bool sorted, ready;
} ot_frame;

static ot_frame *ot_frame_new(ot_frame *up, const char *path, size_t n, o_bool sorted) {
    ot_frame *f = calloc(1, sizeof *f);
    if (!f || !(f->path = strdup(path))) {
        free(f);
        return NULL;
    }
    f->length = n;
    f->path_capacity = n + 1;
    f->up = up;
    f->depth = up ? up->depth + 1 : 0;
    f->sorted = sorted;
    return f;
}

static ot_frame *ot_frame_pop(ot_frame *f) {
    ot_frame *up = f->up;
    free(f->path);
    free(f->items);
    free(f->names);
    free(f);
    return up;
}

static int ot_name_order(const void *left, const void *right) {
    return strcmp(((const ot_child *)left)->name, ((const ot_child *)right)->name);
}

static int ot_append(ot_frame *f, const char *name, o_bool directory, int error) {
    if (f->count == f->allocated) {
        if (f->count >= PTRDIFF_MAX / sizeof(ot_child) / 2)
            return EOVERFLOW;
        size_t cap = f->count ? f->count * 2 : 32;
        ot_child *items = realloc(f->items, cap * sizeof *items);
        if (!items)
            return ENOMEM;
        f->items = items;
        f->allocated = cap;
    }
    size_t n = strlen(name);
    if (n >= PTRDIFF_MAX - f->used)
        return EOVERFLOW;
    size_t need = f->used + n + 1;
    if (need > f->capacity) {
        size_t cap = need < 256 ? 512 : need < PTRDIFF_MAX / 2 ? need * 2 : need;
        char *names = realloc(f->names, cap);
        if (!names)
            return ENOMEM;
        f->names = names;
        f->capacity = cap;
    }
    f->items[f->count++] = (ot_child){.offset = f->used, .length = n,
                                       .directory = directory, .error = error};
    memcpy(f->names + f->used, name, n + 1);
    f->used = need;
    return 0;
}

// This routine touches only its frame. Defer diagnostics, ignore scopes
// and search output to the thread that consumes the directory.
static void ot_read_directory(ot_frame *f) {
    int flags = O_RDONLY | O_CLOEXEC | O_DIRECTORY;
    if (f->depth)
        flags |= O_NOFOLLOW;
    int fd = open(f->path, flags);
    if (fd < 0) {
        f->error = errno;
        return;
    }
    DIR *stream = fdopendir(fd);
    if (!stream) {
        f->error = errno;
        close(fd);
        return;
    }
    for (;;) {
        errno = 0;
        struct dirent *ent = readdir(stream);
        if (!ent) {
            f->error = errno;
            break;
        }
        const char *name = ent->d_name;
        if (name[0] == '.') {
            if (!name[1] || (name[1] == '.' && !name[2]))
                continue;
            if (!strcmp(name, ".git") || !strcmp(name, ".jj"))
                f->marks |= OT_REPO_MARK;
            else if (!strcmp(name, ".gitignore"))
                f->marks |= OT_GIT_RULES;
            else if (!strcmp(name, ".ignore"))
                f->marks |= OT_DOT_RULES;
            else if (!strcmp(name, ".rgignore"))
                f->marks |= OT_RG_RULES;
        }
        int kind = ent->d_type, error = 0;
        if (kind == DT_UNKNOWN) {
            struct stat st;
            if (fstatat(fd, name, &st, AT_SYMLINK_NOFOLLOW))
                error = errno;
            else if (S_ISREG(st.st_mode))
                kind = DT_REG;
            else if (S_ISDIR(st.st_mode))
                kind = DT_DIR;
        }
        if (!error && kind != DT_REG && kind != DT_DIR)
            continue;
        f->error = ot_append(f, name, kind == DT_DIR, error);
        if (f->error)
            break;
    }
    if (closedir(stream) && !f->error)
        f->error = errno;
    for (size_t i = 0; i < f->count; i++)
        f->items[i].name = f->names + f->items[i].offset;
    if (f->sorted && f->count > 1)
        qsort(f->items, f->count, sizeof *f->items, ot_name_order);
}

// Reuse the parent's path buffer for each child. A pushed frame owns a
// copy, so a deep tree needs neither C recursion nor a stack of open FDs.
static o_bool ot_child_path(ot_frame *f, const ot_child *child, ot_entry *entry) {
    size_t prefix = f->length + (f->path[f->length - 1] != '/');
    if (child->length >= PTRDIFF_MAX - prefix)
        return 0;
    size_t n = prefix + child->length;
    if (n >= f->path_capacity) {
        size_t cap = n < PTRDIFF_MAX / 2 ? (n + 1) * 2 : n + 1;
        char *path = realloc(f->path, cap);
        if (!path)
            return 0;
        f->path = path;
        f->path_capacity = cap;
    }
    f->path[prefix - 1] = '/';
    memcpy(f->path + prefix, child->name, child->length + 1);
    *entry = (ot_entry){f->path, child->name, n, child->length, f->depth + 1, child->directory};
    return 1;
}

static o_num ot_physical(const char *root, size_t n, o_bool implicit, ot_scope **scope) {
    ot_frame *f = ot_frame_new(NULL, root, n, ot.sort == OT_PATH);
    if (!f)
        return og_error("allocation failed");
    o_num status = 1;
    while (f && !(og.quiet && og.hit)) {
        if (!f->ready) {
            ot_read_directory(f);
            f->ready = 1;
            if (f->error) {
                ot_problem(f->path, f->error);
                status = 2;
            }
            ot_entry dir = {.path = f->path, .path_len = f->length, .depth = f->depth, .directory = 1};
            if ((f->count || f->marks) && ot_directory(scope, &dir, f->marks)) {
                status = 2;
                break;
            }
        }
        if (f->next == f->count) {
            ot_leave(scope, f->depth);
            f = ot_frame_pop(f);
            continue;
        }
        const ot_child *child = &f->items[f->next++];
        ot_entry entry;
        if (!ot_child_path(f, child, &entry)) {
            status = og_error("cannot allocate child path");
            break;
        }
        if (ot_skip(&entry))
            continue;
        if (child->error) {
            ot_problem(entry.path, child->error);
            status = 2;
        } else if (entry.directory) {
            if (ot.limited && (o_num)entry.depth >= ot.depth)
                continue;
            ot_frame *nested = ot_frame_new(f, entry.path, entry.path_len, f->sorted);
            if (!nested) {
                status = og_error("allocation failed");
                break;
            }
            f = nested;
        } else {
            // Apply globs, type selectors and ignore rules before requesting
            // a size, timestamp or output identity. Recheck the entry type
            // if it changed between directory enumeration and lstat.
            struct stat st;
            o_bool metadata = ot.size_limited || ot.regular_output || abs(ot.sort) > OT_PATH;
            if (metadata) {
                if (lstat(entry.path, &st)) {
                    ot_problem(entry.path, errno);
                    status = 2;
                    continue;
                }
                if (!S_ISREG(st.st_mode) || ot_skip_file(&st))
                    continue;
            }
            o_bytes source = {(unsigned char *)entry.path, entry.path_len};
            o_num code = ot_collect(source, implicit, metadata ? &st : NULL);
            if (status == 1 || code == 2)
                status = code;
        }
    }
    while (f)
        f = ot_frame_pop(f);
    return status;
}
#endif
