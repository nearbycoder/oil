// The hosted matcher owns mutable captures and counters. Fork after parsing
// and compilation to share immutable pages, but isolate all matching state.
// There is no exec, temporary output file or external helper program.
#include <sys/wait.h>

typedef struct {
    pid_t pid;
    int reader;
} ot_worker;

static o_bool ot_can_batch(void) {
    // Heading and context separators depend on whether an earlier file
    // printed a row. JSON additionally owns a single summary for the run.
    o_bool independent_lines = og.mode == OG_LINES && !og.heading && !og.before && !og.after;
    return ot.workers > 1 && !ot.files && !og.quiet && og.max &&
           ot.buffering != OT_LINE_BUFFER &&
           (independent_lines || og.mode == OG_COUNT || og.mode == OG_OCCURRENCES ||
            og.mode == OG_FILES || og.mode == OG_WITHOUT);
}

static void ot_start_worker(ot_worker *workers, unsigned i, size_t start, size_t end) {
    int channel[2];
    if (pipe(channel))
        return;
    pid_t pid = fork();
    if (!pid) {
        close(channel[0]);
        for (unsigned j = 1; j < i; j++)
            if (workers[j].pid)
                close(workers[j].reader);
        if (dup2(channel[1], STDOUT_FILENO) < 0)
            _exit(3);
        close(channel[1]);
        og.hit = og.failed = og.printed = 0;
        o_num status = ot_visit_range(start, end);
        if (fflush(stdout) || ferror(stdout))
            _exit(3);
        _exit((int)status);
    }
    close(channel[1]);
    if (pid < 0) {
        close(channel[0]);
        return;
    }
    workers[i] = (ot_worker){pid, channel[0]};
}

// A worker writes only to its own pipe. Drain before waiting and never
// wait for later workers first: an output larger than a pipe must progress.
static o_num ot_join_worker(ot_worker worker) {
    unsigned char buf[32768];
    o_bool failed = 0;
    for (;;) {
        ssize_t n = read(worker.reader, buf, sizeof buf);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0) {
            failed |= n < 0;
            break;
        }
        if (!failed && fwrite(buf, 1, (size_t)n, stdout) != (size_t)n)
            failed = 1;
    }
    close(worker.reader);
    int result;
    pid_t pid;
    do {
        pid = waitpid(worker.pid, &result, 0);
    } while (pid < 0 && errno == EINTR);
    if (failed || pid < 0 || !WIFEXITED(result) || WEXITSTATUS(result) > 2)
        return og_error("directory search worker failed");
    o_num status = WEXITSTATUS(result);
    og.hit |= status == 0;
    og.failed |= status == 2;
    return status;
}

static o_num ot_run_batch(size_t base, size_t count) {
    unsigned width = count < ot.workers ? (unsigned)count : ot.workers;
    if (width < 2 || fcntl(STDOUT_FILENO, F_GETFD) < 0)
        return ot_visit_range(base, base + count);
    // Flush once before copying stdio state, including earlier explicit
    // operands. The caller handles the first range while workers scan ahead.
    if (fflush(stdout))
        return og_error("failed to flush search output");
    ot_worker workers[OT_MAX_WORKERS] = {0};
    for (unsigned i = 1; i < width; i++)
        ot_start_worker(workers, i, base + count * i / width, base + count * (i + 1) / width);
    o_num status = 1;
    for (unsigned i = 0; i < width; i++) {
        // If fork or pipe creation failed, search exactly that range here.
        o_num code = workers[i].pid ? ot_join_worker(workers[i])
                                    : ot_visit_range(base + count * i / width, base + count * (i + 1) / width);
        if (status == 1 || code == 2)
            status = code;
    }
    return status;
}

static o_num ot_flush_batch(void) {
    o_num status = ot_run_batch(0, ot.length);
    ot_clear_paths();
    return status;
}

// Reverse and timestamp sorts can interleave directories, explicit files
// and stdin. Never send stdin or an explicit device to a worker.
static void ot_emit_sorted(void) {
    if (!ot_can_batch()) {
        ot_visit_range(0, ot.length);
        return;
    }
    for (size_t i = 0; i < ot.length;) {
        size_t start = i;
        o_bool directory = ot.operands[i].discovered;
        do {
            i++;
        } while (i < ot.length && ot.operands[i].discovered == directory &&
                 i - start < OT_BATCH_PATHS);
        if (directory)
            ot_run_batch(start, i - start);
        else
            ot_visit_range(start, i);
    }
}
