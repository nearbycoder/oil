// Benign local process used only by test_commands.py. Print one row per
// invocation, with a separate hex field for every argument, even empty ones.
#define _GNU_SOURCE
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static void field(const char *s) {
    static const char hex[] = "0123456789abcdef";
    putchar('|');
    for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
        putchar(hex[*p >> 4]);
        putchar(hex[*p & 15]);
    }
}

int main(int argc, char **argv) {
    const char *mode = argc > 1 ? argv[1] : "";
    if (!strcmp(mode, "--fixture-wait") || !strcmp(mode, "--fixture-stubborn")) {
        if (!strcmp(mode, "--fixture-stubborn")) {
            signal(SIGINT, SIG_IGN);
            signal(SIGTERM, SIG_IGN);
        }
        // The alarm also bounds a failed test that did not send a signal.
        alarm(5);
        printf("ready %ld\n", (long)getpid());
        fflush(stdout);
        pause();
        return 9;
    }
    fputs("argv", stdout);
    for (int i = 1; i < argc; ++i)
        field(argv[i]);
    if (!strcmp(mode, "--fixture-cwd")) {
        char *cwd = getcwd(NULL, 0);
        if (!cwd)
            return 8;
        field(cwd);
        free(cwd);
    }
    if (!strcmp(mode, "--fixture-read")) {
        char input[128] = {0};
        if (ferror(stdin) || fread(input, 1, sizeof(input) - 1, stdin) >= sizeof(input) - 1)
            return 8;
        field(input);
    }
    putchar('\n');
    fflush(stdout);
    if (!strcmp(mode, "--fixture-error"))
        return 7;
    if (!strcmp(mode, "--fixture-signal"))
        raise(SIGTERM);
    if (!strcmp(mode, "--fixture-stderr"))
        fputs("message from fixture\n", stderr);
    return 0;
}
