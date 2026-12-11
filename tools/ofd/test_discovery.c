// Standalone adapter. The part before "--" is a sequence of name[=value] pairs.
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
#include "discovery.h"

static o_bytes view(const char *s) { return (o_bytes){(const unsigned char *)s, strlen(s)}; }

int main(int argc, char **argv) {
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
