/* Count user-mode events for one child compiler. Never sample other tasks. */
#include <linux/perf_event.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

static int counter(unsigned type, unsigned config) {
    struct perf_event_attr attr = {
        .type = type, .size = sizeof(attr), .config = config,
        .disabled = 1, .inherit = 1, .enable_on_exec = 1,
        .exclude_kernel = 1, .exclude_hv = 1,
        .read_format = PERF_FORMAT_TOTAL_TIME_ENABLED | PERF_FORMAT_TOTAL_TIME_RUNNING
    };
    return syscall(SYS_perf_event_open, &attr, 0, -1, -1, PERF_FLAG_FD_CLOEXEC);
}

static int read_misses(unsigned cache) {
    return counter(PERF_TYPE_HW_CACHE, cache | (PERF_COUNT_HW_CACHE_OP_READ << 8)
                   | (PERF_COUNT_HW_CACHE_RESULT_MISS << 16));
}

int main(int argc, char **argv) {
    if (argc < 2) return 1;
    int events[5];
    events[0] = counter(PERF_TYPE_HARDWARE, PERF_COUNT_HW_CPU_CYCLES);
    events[1] = counter(PERF_TYPE_HARDWARE, PERF_COUNT_HW_INSTRUCTIONS);
    events[2] = read_misses(PERF_COUNT_HW_CACHE_L1I);
    events[3] = read_misses(PERF_COUNT_HW_CACHE_L1D);
    events[4] = read_misses(PERF_COUNT_HW_CACHE_ITLB);
    for (int i = 0; i < 5; i++) {
        if (events[i] < 0) {
            perror("perf_event_open");
            return 1;
        }
    }

    pid_t child = fork();
    if (child == 0) {
        char *empty[] = {NULL};
        execve(argv[1], argv + 1, empty);
        perror("execve");
        _exit(1);
    }
    int status;
    if (child < 0 || waitpid(child, &status, 0) != child || status != 0) {
        fputs("compiler did not exit successfully\n", stderr);
        return 1;
    }
    for (int i = 0; i < 5; i++) {
        uint64_t values[3];
        if (read(events[i], values, sizeof(values)) != sizeof(values)
                || !values[1] || values[1] != values[2]) {
            fputs("missing or multiplexed performance counter\n", stderr);
            return 1;
        }
        printf("%llu%c", (unsigned long long)values[0], i == 4 ? '\n' : ' ');
    }
    return 0;
}
