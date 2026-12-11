// Small adapter to test the engine independently of the Oil option parser.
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
#include "search.h"

static o_bytes view(char *s) { return (o_bytes){(unsigned char *)s, strlen(s)}; }

int main(int argc, char **argv) {
    int i = 1;
    for (; i < argc && strcmp(argv[i], "--"); i++) {
        char *value = strchr(argv[i], '=');
        if (value)
            *value++ = 0;
        if (o_search_option(view(argv[i]), view(value ? value : "")))
            return o_search_finish();
    }
    if (o_search_init())
        return o_search_finish();
    i++;
    if (i >= argc)
        o_search_file(O_BYTES("-"));
    else
        for (; i < argc; i++)
            o_search_file(view(argv[i]));
    return o_search_finish();
}
