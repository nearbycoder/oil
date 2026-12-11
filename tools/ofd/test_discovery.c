// Standalone adapter. The part before "--" is a sequence of name[=value] pairs.
#define _GNU_SOURCE
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../../runtime/core.h"
#include "../../runtime/host.h"
#include "discovery.h"

static o_bytes view(const char *s) { return (o_bytes){(const unsigned char *)s, strlen(s)}; }

static void test_abi(void) {
    // Borrow non-NUL-terminated spans and invalidate them before finish.
    unsigned char pattern[] = "foox", root[] = "libx", ext[] = "rsx";
    assert(!o_fd_pattern((o_bytes){pattern, 3}));
    assert(!o_fd_input((o_bytes){root, 3}));
    assert(!o_fd_option(O_BYTES("extension"), (o_bytes){ext, 2}));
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
    return o_fd_finish();
}
