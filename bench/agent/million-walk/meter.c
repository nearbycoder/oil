// Linux only. Fork from a small, fresh process so Python's RSS doesn't
// carry over to the walker's high-water mark. Drain before validating.
#define _GNU_SOURCE
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static long long now_ns(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t) < 0) {
        perror("clock_gettime");
        exit(1);
    }
    return t.tv_sec * 1000000000LL + t.tv_nsec;
}

int main(int argc, char **argv) {
    // The full fixture emits less than 21 MiB. Only the reader touches this.
    static char output[32 * 1024 * 1024];
    int channel[2];
    if (argc < 2 || pipe(channel) < 0)
        return 1;
    // The kernel's default varied between 8 and 64 KiB within one run.
    int capacity = fcntl(channel[0], F_SETPIPE_SZ, 8192);
    if (capacity != 8192) {
        fprintf(stderr, "cannot set 8192-byte pipe\n");
        return 1;
    }
    pid_t parent = getpid();
    long long start = now_ns();
    pid_t pid = fork();
    if (pid < 0)
        return 1;
    if (pid == 0) {
        // Also stop a stuck walker if the driver times out the meter.
        if (prctl(PR_SET_PDEATHSIG, SIGKILL) < 0 || getppid() != parent ||
            dup2(channel[1], STDOUT_FILENO) < 0)
            _exit(126);
        close(channel[0]);
        close(channel[1]);
        execv(argv[1], argv + 1);
        _exit(127);
    }

    close(channel[1]);
    long long first = 0;
    size_t used = 0;
    while (used < sizeof output) {
        ssize_t n = read(channel[0], output + used, sizeof output - used);
        if (n < 0 || used + n == sizeof output) {
            fprintf(stderr, "read failed or output limit reached\n");
            return 1;
        }
        if (n == 0)
            break;
        if (!first && memchr(output + used, '\0', n))
            first = now_ns();
        used += n;
    }
    close(channel[0]);
    int status;
    struct rusage usage;
    if (wait4(pid, &status, 0, &usage) < 0)
        return 1;
    long long finish = now_ns();
    if (!WIFEXITED(status) || !first) {
        fprintf(stderr, "walk failed or no complete path (wait status %d)\n", status);
        return 1;
    }

    // Forward the entire stream to Python outside the timed interval.
    printf("%lld %lld %ld %d %d\n", first - start, finish - start,
           usage.ru_maxrss, capacity, WEXITSTATUS(status));
    return fwrite(output, 1, used, stdout) != used || fflush(stdout) != 0;
}
