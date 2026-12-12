# Self-hosted compiler build times

Both Linux x64 compilers built the same sources from
[`0d98969`](https://github.com/nearbycoder/oil/tree/0d989694d614b6f8d9118090115d0e5aececee8a).
The [compiler update](https://github.com/nearbycoder/oil/commit/0d989694d614b6f8d9118090115d0e5aececee8a)
decodes large instruction templates once and writes ELF images from packed
bytes. The [raw report](results/selfhost.json) contains all warmups,
observations, execution order, commands and SHA-256 identities.

| Build | Source bytes | Earlier [`70e9eb7`](https://github.com/nearbycoder/oil/tree/70e9eb78637c046c89f8be0638eb98d3474c93ca) | Updated `0d98969` | Earlier / updated | Output bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Smoke program to x64 | 318 | 3.935 ms | 0.582 ms | 6.76× | 16,713 |
| Levenshtein to x64 | 12,091 | 5.152 ms | 1.723 ms | 2.99× | 23,391 |
| Oil compiler to x64 | 155,397 | 16.568 ms | 10.909 ms | 1.52× | 146,632 |
| Oil compiler to ARM64 | 155,397 | 16.202 ms | 10.961 ms | 1.48× | 156,076 |

Each time is a median of 31 complete builds. Ratios use unrounded medians.
All 264 builds, including warmups, produced byte-identical executables
within each workload. Both compiler outputs also matched the corresponding
`0d98969` bootstrap seeds byte for byte. The ARM64 row measures cross-compilation
on x64. No ARM64 program runs during this benchmark.

## Measurement

[The runner](selfhost.py) reads both commits from local Git archives into a
temporary directory. It checks the compiler binaries against the corresponding
`bootstrap/SHA256SUMS` files before executing either. Both compilers use the
same working directory, empty environment, input path and output filename.
The output file is removed between invocations.

Two warmup rounds precede 31 recorded rounds. Each round contains all eight
compiler and workload combinations in a new pseudorandom order, using seed
73547. The first two entries in `order` index `warmup_ms`. The remaining
31 index `samples_ms`. The runner pins itself and its children to logical CPU
19 on an AMD Ryzen AI Max+ 395 running Linux x64.

The timer spans a direct process launch through process exit and collection
of the output pipes, using Python's monotonic `perf_counter_ns`. This includes
startup, reading source, checking, generating code and creating the executable.
It excludes archiving, reading back and comparing output bytes, and cleanup.
A pilot found that Python's polling timeout added about a millisecond to a
small build. The published measurements use a blocking wait for every process.

These are warm-cache runs on one shared host with CPU affinity. Scheduling,
frequency scaling, filesystem behavior and process creation overhead can affect
results, especially for the tiny program. The experiment compares the whole
compiler change. It cannot isolate individual optimizations or predict
incremental build time, application runtime or performance on other hardware.

## Reproduce offline

Use Linux x64 with an executable temporary directory, Python 3.11 or later
and both Git commits available locally. Run from the repository root. Choose
an allowed CPU with `--core` if logical CPU 19 is unavailable.

```sh
python3 bench/selfhost.py --check bench/results/selfhost.json
python3 bench/selfhost.py --core 19 > selfhost-local.json
python3 bench/selfhost.py --check selfhost-local.json
python3 -m unittest tests.test_selfhost
```

The checker reads the pinned inputs from Git and rebuilds each combination
once. It checks source and compiler identities, output bytes and hashes,
participant order, sample counts, recorded schedule and recomputed statistics.
It does not run commands supplied by the report. A successful check cannot
authenticate the original host or wall-clock observations.
