// Run in a small parent so the Python harness's resident set isn't attributed
// to the child. stdin and stdout have already been redirected by the harness.
#include <stdio.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000.0 + t.tv_nsec / 1e6;
}

int main(int argc, char **argv) {
    if (argc < 2)
        return 2;
    double start = now();
    pid_t pid = fork();
    if (pid == 0) {
        execv(argv[1], argv + 1);
        _exit(127);
    }
    struct rusage u;
    int status;
    if (pid < 0 || wait4(pid, &status, 0, &u) < 0 || !WIFEXITED(status) || WEXITSTATUS(status))
        return 1;
    double cpu = (u.ru_utime.tv_sec + u.ru_stime.tv_sec) * 1000.0 +
                 (u.ru_utime.tv_usec + u.ru_stime.tv_usec) / 1000.0;
    fprintf(stderr, "%.4f %.4f %ld\n", now() - start, cpu, u.ru_maxrss);
    return 0;
}
