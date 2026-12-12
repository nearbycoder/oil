// Executable names and argv boundaries come solely from the Oil option
// parser. A decorated filename always occupies one argument, never a command.
#include <signal.h>
#include <spawn.h>
#include <sys/wait.h>

enum {
    OFD_COMMAND_BYTES = 2 * 1024 * 1024,
    OFD_ARGUMENT_BYTES = 128 * 1024,
    OFD_COMMAND_MARGIN = 4096,
};

struct ofd_command {
    ofd_command *next;
    ofd_strings words, batch;
    o_bool *dynamic;
    size_t slot, budget;
    char *pending;
};

static o_num ofd_command_word(o_bytes value, o_bool first, o_bool batch) {
    if (value.n >= OFD_ARGUMENT_BYTES)
        return ofd_error(2, "command argument is too large");
    // Templates are text, whereas matched Linux filenames may contain
    // arbitrary non-NUL bytes. Validate only the caller's template words.
    for (size_t i = 0; i < value.n;) {
        unsigned char c = value.p[i++];
        if (c >= 128 && !ofd_multibyte(c, (const char *)value.p, value.n, &i))
            return ofd_error(2, "invalid UTF-8 in command template");
    }
    if (first) {
        if (ofd.commands && batch != ofd.exec_batch)
            return ofd_error(2, "--exec conflicts with --exec-batch");
        ofd_command *cmd = o_resize(NULL, sizeof(*cmd));
        *cmd = (ofd_command){0};
        if (ofd.last_command)
            ofd.last_command->next = cmd;
        else
            ofd.commands = cmd;
        ofd.last_command = cmd;
        ofd.exec_batch = batch;
    } else if (!ofd.last_command)
        return ofd_error(2, "command argument without an executable");
    ofd_push(&ofd.last_command->words, ofd_copy(value));
    return ofd.status;
}

static void ofd_free_commands(void) {
    while (ofd.commands) {
        ofd_command *cmd = ofd.commands;
        ofd.commands = cmd->next;
        ofd_clear(&cmd->words);
        ofd_clear(&cmd->batch);
        free(cmd->pending);
        free(cmd->dynamic);
        free(cmd);
    }
}

static o_bool ofd_has_placeholder(const char *word) {
    while (*word)
        if (ofd_token(&word) >= OFD_PATH)
            return 1;
    return 0;
}

// Leave room for the environment, both vectors and the platform's
// bookkeeping before counting the selected names. Even when --batch-size
// is zero, both pending strings and the argument count remain bounded.
static size_t ofd_command_budget(void) {
    long maximum = sysconf(_SC_ARG_MAX);
    size_t budget = maximum > 0 && maximum < OFD_COMMAND_BYTES ? (size_t)maximum : OFD_COMMAND_BYTES;
    if (budget < OFD_COMMAND_MARGIN)
        return 0;
    budget -= OFD_COMMAND_MARGIN;
    for (char **e = environ; *e; e++) {
        size_t n = strlen(*e) + 1 + sizeof(char *);
        if (n > budget)
            return 0;
        budget -= n;
    }
    return budget;
}

static void ofd_prepare_commands(void) {
    ofd.batch_budget = ofd_command_budget();
    for (ofd_command *cmd = ofd.commands; cmd && !ofd.status; cmd = cmd->next) {
        ofd_strings *words = &cmd->words;
        cmd->dynamic = o_resize(NULL, (words->n + 1) * sizeof(*cmd->dynamic));
        cmd->budget = ofd.batch_budget;
        for (size_t i = 0; i < words->n; i++) {
            char *word = words->items[i];
            cmd->dynamic[i] = ofd_has_placeholder(word);
            if (cmd->dynamic[i]) {
                if (!i) {
                    ofd_error(2, "the executable must be fixed");
                    return;
                }
                if (ofd.exec_batch && cmd->slot) {
                    ofd_error(2, "only one batch argument can contain placeholders");
                    return;
                }
                cmd->slot = i;
            } else {
                // Unescape static words exactly once, including the program.
                char *out = word;
                const char *p = word;
                while (*p)
                    *out++ = ofd_token(&p);
                *out = 0;
                size_t n = out - word + 1;
                if (n > OFD_ARGUMENT_BYTES || n + sizeof(char *) > cmd->budget) {
                    ofd_error(1, "command arguments are too large");
                    return;
                }
                cmd->budget -= n + sizeof(char *);
            }
        }
        if (!cmd->slot) {
            cmd->slot = words->n;
            cmd->dynamic[words->n] = 1;
            ofd_push(words, ofd_join("", "{}"));
        }
        if (ofd.exec_batch && cmd->budget < ofd.batch_budget)
            ofd.batch_budget = cmd->budget;
    }
}

// A foreground interrupt may be delivered to ofd alone or to its whole
// process group. Block it across spawn so the child cannot be lost between
// creation and wait. Pass the caller's original signal mask to the child.
static int ofd_spawn(char **argv, pid_t *pid, const sigset_t *original) {
    if (!*argv[0])
        return ENOENT;
    posix_spawnattr_t attr;
    int error = posix_spawnattr_init(&attr);
    if (error)
        return error;
    error = posix_spawnattr_setsigmask(&attr, original);
    if (!error)
        error = posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSIGMASK);
    posix_spawn_file_actions_t actions;
    if (!error)
        error = posix_spawn_file_actions_init(&actions);
    if (!error) {
        if (ofd.base)
            error = posix_spawn_file_actions_addchdir_np(&actions, ofd.base);
        // Direct Linux spawn, never an execvp fallback to a shell for
        // executable text without a shebang. -C changes only the child.
        if (!error)
            error = posix_spawnp(pid, argv[0], &actions, &attr, argv, environ);
        posix_spawn_file_actions_destroy(&actions);
    }
    posix_spawnattr_destroy(&attr);
    return error;
}

static o_bool ofd_wait_child(pid_t pid, const sigset_t *events, int *cancel) {
    const struct timespec grace = {.tv_nsec = 250000000};
    int status;
    for (;;) {
        pid_t done = waitpid(pid, &status, WNOHANG);
        if (done == pid)
            return WIFEXITED(status) && !WEXITSTATUS(status);
        if (done < 0) {
            if (errno == EINTR)
                continue;
            ofd_error(1, "could not wait for command");
            return 0;
        }
        // No other thread can reap this pid. Wait without polling until
        // exit or cancellation, then give a direct child time to clean up.
        int event = sigtimedwait(events, NULL, *cancel ? &grace : NULL);
        if (event == SIGCHLD || (event < 0 && errno == EINTR))
            continue;
        if (event > 0 && !*cancel) {
            *cancel = event;
            kill(pid, event);
            continue;
        }
        if (event < 0 && errno != EAGAIN)
            ofd_error(1, "could not wait for child signal");
        // A repeated interrupt or expired grace period cannot leave the
        // active command running. Only signal the unreaped direct child.
        kill(pid, SIGKILL);
        while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
        return 0;
    }
}

static o_bool ofd_launch(char **argv) {
    sigset_t events, original;
    sigemptyset(&events);
    sigaddset(&events, SIGCHLD);
    const int interrupts[] = {SIGINT, SIGTERM, SIGHUP};
    for (size_t i = 0; i < sizeof interrupts / sizeof *interrupts; i++) {
        struct sigaction action;
        int signal = interrupts[i];
        if (!sigaction(signal, NULL, &action) && action.sa_handler != SIG_IGN)
            sigaddset(&events, signal);
    }
    if (sigprocmask(SIG_BLOCK, &events, &original)) {
        ofd_error(1, "could not block command interrupts");
        return 0;
    }
    for (size_t i = 0; i < sizeof interrupts / sizeof *interrupts; i++)
        if (sigismember(&original, interrupts[i]))
            sigdelset(&events, interrupts[i]);
    // Explicit SIG_IGN and SA_NOCLDWAIT cause automatic reaping, so
    // sigtimedwait could otherwise sleep forever without a SIGCHLD.
    struct sigaction previous;
    int error = sigaction(SIGCHLD, NULL, &previous) < 0 ? errno : 0;
    o_bool reset = !error && (previous.sa_handler == SIG_IGN ||
                              (previous.sa_flags & SA_NOCLDWAIT));
    if (reset) {
        struct sigaction normal = {.sa_handler = SIG_DFL};
        sigemptyset(&normal.sa_mask);
        if (sigaction(SIGCHLD, &normal, NULL))
            error = errno;
    }
    pid_t pid;
    int cancel = 0;
    if (!error)
        error = ofd_spawn(argv, &pid, &original);
    o_bool ok = !error && ofd_wait_child(pid, &events, &cancel);
    if (reset && sigaction(SIGCHLD, &previous, NULL))
        ofd_error(1, "could not restore child signal disposition");
    if (sigprocmask(SIG_SETMASK, &original, NULL)) {
        ofd_error(1, "could not restore command signal mask");
        return 0;
    }
    if (cancel) {
        ofd.status = 1;
        raise(cancel);
        return 0;
    }
    if (error) {
        fprintf(stderr, "ofd: cannot execute %s: %s\n", argv[0], strerror(error));
        if (ofd.exec_batch)
            ofd.status = 1;
    }
    if (!ok)
        ofd.exec_failed = 1;
    return ok;
}

// Only dynamic words need a copy for a particular result. Each element
// has its own length cap as well as a share of the command's total budget.
static char *ofd_next_arg(const char *word, const char *path, size_t *room) {
    size_t available = *room > sizeof(char *) ? *room - sizeof(char *) : 0;
    if (available > OFD_ARGUMENT_BYTES)
        available = OFD_ARGUMENT_BYTES;
    char *value = ofd_expand_arg(word, path, available);
    if (value)
        *room -= strlen(value) + 1 + sizeof(char *);
    return value;
}

static void ofd_execute_one(const char *path) {
    for (ofd_command *cmd = ofd.commands; cmd && !ofd.status; cmd = cmd->next) {
        char **argv = o_resize(NULL, (cmd->words.n + 1) * sizeof(*argv));
        size_t room = cmd->budget, used = 0;
        while (used < cmd->words.n && !ofd.status) {
            char *word = cmd->words.items[used];
            argv[used] = cmd->dynamic[used] ? ofd_next_arg(word, path, &room) : word;
            used++;
        }
        argv[used] = NULL;
        o_bool ok = !ofd.status && ofd_launch(argv);
        for (size_t i = 0; i < used; i++)
            if (cmd->dynamic[i])
                free(argv[i]);
        free(argv);
        // Failure skips the rest of this path's chain, then traversal
        // continues. The overall exit status remembers any failed child.
        if (!ok)
            break;
    }
    if (ofd.nul && putchar(0) == EOF)
        ofd_error(1, "stdout write failed");
}

static void ofd_flush_commands(void) {
    for (ofd_command *cmd = ofd.commands; cmd && !ofd.status; cmd = cmd->next) {
        size_t count = cmd->batch.n;
        if (!count)
            continue;
        size_t tail = cmd->words.n - cmd->slot - 1;
        char **argv = o_resize(NULL, (cmd->words.n + count) * sizeof(*argv));
        memcpy(argv, cmd->words.items, cmd->slot * sizeof(*argv));
        memcpy(argv + cmd->slot, cmd->batch.items, count * sizeof(*argv));
        memcpy(argv + cmd->slot + count, cmd->words.items + cmd->slot + 1, tail * sizeof(*argv));
        argv[cmd->slot + count + tail] = NULL;
        ofd_launch(argv);
        free(argv);
        for (size_t i = 0; i < count; i++)
            free(cmd->batch.items[i]);
        cmd->batch.n = 0;
    }
    ofd.queued_bytes = 0;
}

static void ofd_queue_match(const char *path) {
    // Prepare a whole result before committing it to any command. All
    // templates operate on the same batches even with different expansions.
    size_t room = ofd.batch_budget;
    for (ofd_command *cmd = ofd.commands; cmd; cmd = cmd->next) {
        cmd->pending = ofd_next_arg(cmd->words.items[cmd->slot], path, &room);
        if (!cmd->pending)
            return;
    }
    if (room < ofd.queued_bytes)
        ofd_flush_commands();
    if (ofd.status)
        return;
    for (ofd_command *cmd = ofd.commands; cmd; cmd = cmd->next) {
        ofd_push(&cmd->batch, cmd->pending);
        cmd->pending = NULL;
    }
    ofd.queued_bytes += ofd.batch_budget - room;
    if (ofd.commands->batch.n == ofd.batch_size)
        ofd_flush_commands();
}

static void ofd_execute(const ofd_scan *scan) {
    char *path = ofd_join(scan->display, scan->path.data + scan->relative);
    if (ofd.implicit && *path == '-') {
        char *safe = ofd_join(".", path);
        free(path);
        path = safe;
    }
    if (ofd.exec_batch)
        ofd_queue_match(path);
    else
        ofd_execute_one(path);
    free(path);
}
