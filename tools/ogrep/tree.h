// File selection for ogrep. Explicit operands bypass discovery filters.
// FTS_NOCHDIR keeps relative path arguments and pattern files independent.
#pragma once
#include "search.h"
#include <fts.h>

static struct {
    o_bool files, hidden, follow, limited, initialized;
    int filename, sort;
    o_num depth;
} ot;

static o_num o_tree_option(o_bytes name, o_bytes value) {
    if (ot.initialized)
        return og_error("options must precede traversal");
#define OT_OPT(s) o_equal(name, O_BYTES(s))
    if (OT_OPT("files"))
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
    FTS *walker = fts_open(paths, FTS_NOCHDIR | (ot.follow ? FTS_LOGICAL : FTS_PHYSICAL | FTS_COMFOLLOW),
                           ot.sort ? ot_compare : NULL);
    if (!walker) {
        ot_problem(root, errno);
        free(root);
        return 2;
    }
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
        if (e->fts_level && !ot.hidden && e->fts_name[0] == '.') {
            if (directory)
                fts_set(walker, e, FTS_SKIP);
            continue;
        }
        if (directory) {
            og.filename = ot.filename >= 0;
            if (ot.limited && (o_num)e->fts_level >= ot.depth)
                fts_set(walker, e, FTS_SKIP);
        } else if (e->fts_info == FTS_F || (!e->fts_level && e->fts_info == FTS_DEFAULT)) {
            const char *display = e->fts_path;
            if (implicit && !strncmp(display, "./", 2) && (ot.files || strcmp(display, "./-")))
                display += 2;
            o_num code = ot_visit((o_bytes){(unsigned char *)display, strlen(display)});
            if (status == 1 || code == 2)
                status = code;
        } else if (e->fts_info == FTS_DNR || e->fts_info == FTS_ERR || e->fts_info == FTS_NS ||
                   e->fts_info == FTS_SLNONE || e->fts_info == FTS_DC) {
            ot_problem(e->fts_path, e->fts_info == FTS_DC ? ELOOP : e->fts_errno ? e->fts_errno : ENOENT);
            status = 2;
        }
    }
    if (fts_close(walker)) {
        ot_problem(root, errno);
        status = 2;
    }
    free(root);
    og.filename = old_filename;
    return status;
}

static o_num o_tree_finish(void) {
    memset(&ot, 0, sizeof ot);
    return o_search_finish();
}
