// Unit driver for the host interface. Each option is a name/key/value triple.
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
#include "query.h"

static o_bytes view(const char *s) {
    return (o_bytes){(const unsigned char *)s, strlen(s)};
}

int main(int argc, char **argv) {
    int i = 1;
    while (i + 2 < argc && strcmp(argv[i], "--") != 0) {
        if (o_jq_option(view(argv[i]), view(argv[i + 1]), view(argv[i + 2])))
            return o_jq_finish();
        i += 3;
    }
    if (i + 1 >= argc || strcmp(argv[i], "--") != 0)
        return 2;
    if (!o_jq_init(view(argv[i + 1])))
        for (i += 2; i < argc; i++)
            if (o_jq_input(view(argv[i])))
                break;
    return o_jq_finish();
}
