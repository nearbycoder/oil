// Standalone adapter. The part before "--" is a sequence of name[=value] pairs.
#define _GNU_SOURCE
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <spawn.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../../runtime/core.h"
#include "../../runtime/host.h"

// Exercise both kinds of filesystem on the same fixture. Use DT_REG only
// for the flat regular-file fixture that checks the number of lookups.
static int test_kind = -1;
static _Atomic size_t lookups;

// Rendezvous at the first marked directory read on each thread. This
// checks actual concurrent traversal even on a single CPU, without sleeps
// or relying on the number of threads created by the runtime.
static pthread_barrier_t reads;
static unsigned expected;
static atomic_uint arrivals;

static ssize_t test_getdents64(int fd, void *buffer, size_t n) {
    static _Thread_local o_bool joined;
    if (expected && !joined && !faccessat(fd, ".rendezvous", F_OK, 0)) {
        joined = 1;
        assert(atomic_fetch_add(&arrivals, 1) < expected);
        int status = pthread_barrier_wait(&reads);
        assert(!status || status == PTHREAD_BARRIER_SERIAL_THREAD);
    }
    ssize_t bytes = getdents64(fd, buffer, n);
    if (bytes > 0 && test_kind >= 0) {
        for (size_t pos = 0; pos < (size_t)bytes;) {
            struct dirent64 *entry = (void *)((char *)buffer + pos);
            entry->d_type = test_kind;
            pos += entry->d_reclen;
        }
    }
    return bytes;
}

static int test_lstat(const char *path, struct stat *st) {
    ++lookups;
    return lstat(path, st);
}

// Every case in this adapter is an ordinary search or rejected input.
// Fail before launching anything if an opt-in boundary ever regresses.
// test_commands.py exercises real execution with a local fixture binary.
static int unexpected_spawn(pid_t *pid) {
    (void)pid;
    abort();
}

#define posix_spawnp(pid, ...) unexpected_spawn(pid)
#define getdents64 test_getdents64
#define lstat test_lstat
#include "discovery.h"
#undef lstat
#undef getdents64
#undef posix_spawnp

static o_bytes view(const char *s) { return (o_bytes){(const unsigned char *)s, strlen(s)}; }

static void test_abi(void) {
    // Template arguments are byte strings. A brace in the selected name
    // cannot trigger a second substitution, even when adjacent to a quote.
    const char expected[] = "{}|./sub/{} '\xff.rs|{} '\xff.rs|./sub|sub/{} '\xff|{} '\xff";
    const char *format = "{{}}|{}|{/}|{//}|{.}|{/.}";
    const char *path = "./sub/{} '\xff.rs";
    char *arg = ofd_expand_arg(format, path, sizeof expected);
    assert(arg && !memcmp(arg, expected, sizeof expected));
    free(arg);
    arg = ofd_expand_arg("", path, 1);
    assert(arg && !*arg);
    free(arg);
    assert(!ofd_expand_arg(format, path, sizeof expected - 1));
    assert(o_fd_finish() == 1);
    assert(!ofd_expand_arg("", path, 0));
    assert(o_fd_finish() == 1);

    // Reject malformed command words and reset the whole command chain
    // without running even an earlier valid template.
    assert(o_fd_option(O_BYTES("exec-arg"), O_BYTES("orphan")) == 2);
    assert(o_fd_finish() == 2);
    assert(!o_fd_option(O_BYTES("exec"), O_BYTES("not-a-command")));
    assert(o_fd_option(O_BYTES("exec-arg"), O_BYTES("a\0b")) == 2);
    assert(o_fd_finish() == 2);
    assert(!o_fd_option(O_BYTES("exec-batch"), O_BYTES("not-a-command")));
    assert(o_fd_option(O_BYTES("exec-arg"), O_BYTES("\xff")) == 2);
    assert(o_fd_finish() == 2);
    assert(!o_fd_option(O_BYTES("exec-batch"), O_BYTES("not-a-command")));
    assert(o_fd_option(O_BYTES("exec"), O_BYTES("not-a-command")) == 2);
    assert(o_fd_finish() == 2);

    // Borrow non-NUL-terminated spans and invalidate them before finish.
    unsigned char pattern[] = "foox", root[] = "libx", ext[] = "rsx";
    assert(!o_fd_pattern((o_bytes){pattern, 3}));
    assert(!o_fd_input((o_bytes){root, 3}));
    assert(!o_fd_option(O_BYTES("extension"), (o_bytes){ext, 2}));
    assert(!o_fd_option(O_BYTES("threads"), O_BYTES("8")));
    assert(!o_fd_option(O_BYTES("quiet"), O_BYTES("")));
    pattern[0] = root[0] = ext[0] = 'z';
    assert(!o_fd_finish());

    assert(!o_fd_pattern(O_BYTES("[")));
    assert(o_fd_finish() == 1);
    assert(o_fd_input(O_BYTES("a\0b")) == 2);
    assert(o_fd_finish() == 2);
    assert(!o_fd_pattern(O_BYTES("abc")));
    assert(o_fd_pattern(O_BYTES("")) == 2);
    assert(o_fd_finish() == 2);
    assert(!o_fd_option(O_BYTES("max-depth"), O_BYTES("1")));
    assert(!o_fd_option(O_BYTES("exact"), O_BYTES("")));
    assert(!o_fd_pattern(O_BYTES("AbC")));
    assert(!o_fd_finish());
}

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--test-abi")) {
        test_abi();
        return 0;
    }
    int i = 1;
    if (i < argc && !strncmp(argv[i], "--test-workers=", 15)) {
        expected = atoi(argv[i++] + 15);
        assert(expected && !pthread_barrier_init(&reads, NULL, expected));
    }
    if (i < argc && !strcmp(argv[i], "--test-unknown")) {
        test_kind = DT_UNKNOWN;
        ++i;
    } else if (i < argc && !strcmp(argv[i], "--test-regular")) {
        test_kind = DT_REG;
        ++i;
    }
    for (; i < argc && strcmp(argv[i], "--"); i++) {
        char *value = strchr(argv[i], '=');
        if (value)
            *value++ = 0;
        if (o_fd_option(view(argv[i]), view(value ? value : "")))
            return o_fd_finish();
    }
    if (++i < argc)
        o_fd_pattern(view(argv[i++]));
    for (; i < argc; i++)
        o_fd_input(view(argv[i]));
    int result = o_fd_finish();
    if (expected) {
        assert(arrivals == expected);
        assert(!pthread_barrier_destroy(&reads));
    }
    if (test_kind >= 0)
        fprintf(stderr, "lookups=%zu\n", lookups);
    return result;
}
