// Exercise the same ABI as generated Oil code, independently of CLI parsing.
#define _GNU_SOURCE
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
#include "usage.h"

static o_bytes view(char *s) { return (o_bytes){(unsigned char *)s, strlen(s)}; }

static int reuse(void) {
    if (o_du_input(O_BYTES("bad\0path")) != 1 || o_du_finish() != 1)
        return 2;
    if (o_du_input(O_BYTES("tree")) || o_du_option(O_BYTES("time-style"), O_BYTES("bad")) ||
        o_du_option(O_BYTES("time"), O_BYTES("")) || o_du_finish() != 1)
        return 2;
    char name[] = "tree?";
    if (o_du_input((o_bytes){(unsigned char *)name, 4}))
        return 2;
    name[0] = '?';
    char pattern[] = "child?";
    if (o_du_option(O_BYTES("exclude"), (o_bytes){(unsigned char *)pattern, 5}))
        return 2;
    pattern[0] = 'X';
    if (o_du_option(O_BYTES("bytes"), O_BYTES("")) || o_du_finish())
        return 2;
    return o_du_input(O_BYTES("tree")) || o_du_finish();
}

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--test-reuse"))
        return reuse();
    int i = 1;
    for (; i < argc && strcmp(argv[i], "--"); i++) {
        char *value = strchr(argv[i], '=');
        if (value)
            *value++ = 0;
        if (o_du_option(view(argv[i]), view(value ? value : "")))
            return o_du_finish();
    }
    for (++i; i < argc; ++i)
        if (o_du_input(view(argv[i])))
            break;
    return o_du_finish();
}
