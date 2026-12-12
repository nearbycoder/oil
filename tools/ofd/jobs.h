// The caller walks each explicit root and helps drain its jobs before
// changing the display prefix or loading the next root's ignore policy.
typedef struct {
    char *path;
    size_t length;
    o_num depth;
    ofd_dir here;
    ofd_repo repo;
} ofd_job;

struct ofd_pool {
    pthread_t threads[OFD_MAX_WORKERS - 1];
    pthread_mutex_t lock;
    pthread_cond_t changed;
    unsigned helpers, active, count, spare;
    o_bool closing;
    ofd_job jobs[OFD_MAX_WORKERS - 1];
    const ofd_scan *root;
};

static void ofd_walk(ofd_scan *scan, size_t length, size_t offset, o_num depth,
                     ofd_dir here, ofd_repo repo);

// Never wait for space. With one pending slot per helper, a full stack
// sends the caller down the ordinary depth-first path with its own buffers.
static o_bool ofd_offer(ofd_scan *scan, size_t length, o_num depth, ofd_dir here, ofd_repo repo) {
    ofd_pool *pool = scan->pool;
    pthread_mutex_lock(&pool->lock);
    if (pool->count == pool->helpers) {
        pthread_mutex_unlock(&pool->lock);
        return 0;
    }

    // Only -L consults the chain. Copy the identities, never pointers to
    // a producer's stack frames, and keep distinct aliases independent.
    if (ofd.follow) {
        ofd_dir *parents = o_resize(NULL, depth * sizeof(*parents));
        const ofd_dir *p = here.parent;
        for (size_t i = 0; i < depth; i++, p = p->parent) {
            parents[i] = *p;
            parents[i].parent = i + 1 < depth ? &parents[i + 1] : NULL;
        }
        here.parent = parents;
    } else
        here.parent = NULL;
    ofd_retain_rules(repo);
    char *path = ofd_join("", scan->path.data);
    pool->jobs[pool->count++] = (ofd_job){path, length, depth, here, repo};
    pthread_cond_signal(&pool->changed);
    pthread_mutex_unlock(&pool->lock);
    return 1;
}

// A job remains active while it can still produce children. On a limit
// or error drain the bounded stack without opening any more directories.
static void ofd_run_jobs(ofd_scan *scan, o_bool caller) {
    ofd_pool *pool = scan->pool;
    pthread_mutex_lock(&pool->lock);
    for (;;) {
        while (!pool->count) {
            if (pool->closing || (caller && !pool->active)) {
                pthread_mutex_unlock(&pool->lock);
                return;
            }
            pthread_cond_wait(&pool->changed, &pool->lock);
        }
        ofd_job job = pool->jobs[--pool->count];
        pool->active++;
        pthread_mutex_unlock(&pool->lock);

        if (!ofd_done()) {
            if (!caller) {
                scan->display = pool->root->display;
                scan->prefix = pool->root->prefix;
                scan->relative = pool->root->relative;
            }
            ofd_store(&scan->path, 0, job.path, job.length);
            ofd_walk(scan, job.length, 0, job.depth, job.here, job.repo);
        }
        ofd_release_rules(job.repo);
        free((void *)job.here.parent);
        free(job.path);

        pthread_mutex_lock(&pool->lock);
        if (!--pool->active)
            pthread_cond_broadcast(&pool->changed);
    }
}

static void ofd_free_scan(ofd_scan *scan) {
    free(scan->path.data);
    free(scan->names.data);
    free(scan->entries);
}

static void *ofd_worker(void *arg) {
    ofd_scan scan = {.pool = arg};
    ofd_init_match();
    ofd_run_jobs(&scan, 0);
    pcre2_match_data_free(ofd_match);
    ofd_free_scan(&scan);
    return NULL;
}

static void ofd_start_pool(ofd_pool *pool, ofd_scan *scan) {
    // Command execution relies on process signals and synchronous child
    // reaping. Keep it on the original single-threaded discovery path.
    if (ofd.workers < 2 || ofd.commands || ofd.max_depth < 2)
        return;
    // Each walker can hold a directory and an ignore file together.
    // Count actual free slots so inherited descriptors and a low soft
    // limit cannot silently turn parallel subtrees into failed opens.
    long limit = sysconf(_SC_OPEN_MAX);
    unsigned slots = 0;
    for (int fd = 3; fd < limit && fd < 64 && slots < 4 * ofd.workers; fd++)
        if (fcntl(fd, F_GETFD) < 0 && errno == EBADF)
            slots++;
    pool->root = scan;
    for (unsigned i = 1; i < ofd.workers && i < slots / 2; i++) {
        if (pthread_create(&pool->threads[pool->helpers], NULL, ofd_worker, pool))
            break;
        pool->helpers++;
    }
    if (pool->helpers) {
        pool->spare = slots / (pool->helpers + 1) - 2;
        scan->pool = pool;
    }
}

static void ofd_stop_pool(ofd_pool *pool) {
    if (pool->helpers) {
        pthread_mutex_lock(&pool->lock);
        pool->closing = 1;
        pthread_cond_broadcast(&pool->changed);
        pthread_mutex_unlock(&pool->lock);
        for (unsigned i = 0; i < pool->helpers; i++)
            pthread_join(pool->threads[i], NULL);
    }
    pthread_cond_destroy(&pool->changed);
    pthread_mutex_destroy(&pool->lock);
}
