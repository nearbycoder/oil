# Self-hosted compiler scaling

[The runner](run.py) compares two Linux Oil compilers on the same
[generated programs](workloads.py). Each compiler runs on the host CPU and
builds every program for both Linux x64 and Linux ARM64. QEMU runs only the
foreign executables, outside the compile timer.

## Recorded builds

[Source at 0a601d1](https://github.com/nearbycoder/oil/tree/0a601d12e49d5dbe08aec7f9464b38ed13d37e15)
and [raw samples](results.json) cover 31 timed builds per cell on an
AMD Ryzen AI Max+ 395 running Linux x64, pinned to logical CPU 19.
Both compiler versions produced the expected output on each target.
Each cell reports a median. The image change refers to the generated
executable. The x64 seed itself grew from 151,140 to 163,532 bytes.

| Program | Target | Before (ms) | After (ms) | Time saved | Image change (bytes) |
|---|---|---:|---:|---:|---:|
| `many_functions` | linux-x64 | 21.731 | 20.594 | 5.2% | -3 |
| `many_functions` | linux-arm64 | 23.667 | 22.694 | 4.1% | 0 |
| `fanout` | linux-x64 | 18.324 | 17.428 | 4.9% | -351 |
| `fanout` | linux-arm64 | 18.998 | 18.050 | 5.0% | 0 |
| `deep_chain` | linux-x64 | 15.972 | 14.969 | 6.3% | -6,395 |
| `deep_chain` | linux-arm64 | 16.425 | 15.542 | 5.4% | 0 |
| `repeated_files` | linux-x64 | 15.659 | 14.802 | 5.5% | -4,099 |
| `repeated_files` | linux-arm64 | 16.021 | 15.277 | 4.6% | 0 |

The compiler takes the direct path for programs that declare dependencies
first. It builds a call graph on demand when a call precedes its definition.
These fixtures exercise the direct path. They cannot isolate the impact of
a particular optimization or predict timings for forward calls. The
[forward call suite](../../bootstrap/tests/forward/) covers correctness
including long chains, cycles and shared callees.

To replay the checked-in snapshot, check out the compiler and sources
at the revision linked above and pass the saved JSON path to `--check`.
The runner validates source, compiler, program and sample integrity.
Replays do not require identical wall times.

## Declaration order

The [order study](order.json) uses the same x64 seed from
[0a601d1](https://github.com/nearbycoder/oil/tree/0a601d12e49d5dbe08aec7f9464b38ed13d37e15)
for both sides. It reverses whole function declarations within each
fixture and reverses input file order for the 33-file project. The
caller-first programs start with `main`. Each CPU label identifies the
output target. All builds ran on the same x64 host and core as the
compiler comparison, with 31 timed rounds after two warmups.

| Program | Target | Callees first (ms) | Callers first (ms) | Change in time |
|---|---|---:|---:|---:|
| `many_functions` | linux-x64 | 20.693 | 24.870 | +20.2% |
| `many_functions` | linux-arm64 | 22.744 | 27.183 | +19.5% |
| `fanout` | linux-x64 | 17.220 | 21.354 | +24.0% |
| `fanout` | linux-arm64 | 18.084 | 22.191 | +22.7% |
| `deep_chain` | linux-x64 | 14.874 | 18.546 | +24.7% |
| `deep_chain` | linux-arm64 | 15.555 | 19.212 | +23.5% |
| `repeated_files` | linux-x64 | 14.704 | 17.879 | +21.6% |
| `repeated_files` | linux-arm64 | 15.340 | 18.392 | +19.9% |

Executable sizes and observed program outputs stayed the same. Function
layout changed the executable hashes for `many_functions` and
`repeated_files`. The current compiler builds the dependency graph only
when needed. The timing difference includes changes in declaration order,
lookup and layout, so it cannot be attributed to a single function.

Use these commands for a new run. The comparison requires only the
current seed and the matching emulator. No earlier compiler is used.

```sh
python3 bench/language/run.py --compare-order --core 19 > order-local.json
python3 bench/language/run.py --compare-order --check order-local.json
```

The `oil.order.v1` report uses `before` for callees first and `after`
for callers first. `forward_args` and `forward_input_sha256` identify
the reordered inputs. Both columns must use the same compiler digest.
The ratio `speedup` divides the median with callees first by the median
with callers first. The table shows the percentage change in time.

## Reproduce offline

Use a Linux x64 or ARM64 host, Python 3.11 or later, an executable temporary
directory and a local Git checkout containing
[`77dbeced`](https://github.com/nearbycoder/oil/commit/77dbeced14d787101510725139bdbab8c230981d).
The runner reads the earlier seed from that commit and the later seed from
`bootstrap/seeds/` in this checkout. It checks each against its own
`bootstrap/SHA256SUMS` before running either. Review
[seed provenance](../../bootstrap/README.md#verification-and-provenance)
before executing binaries.

Put `qemu-aarch64` on PATH on x64, or `qemu-x86_64` on ARM64. Alternatively
set `QEMU_AARCH64` or `QEMU_X86_64` to the emulator path. From the project
root, run the following commands. Choose an allowed logical CPU with
`--core` or omit it to use the first allowed CPU.

```sh
python3 -m unittest bench.language.test_run
python3 bench/language/run.py --core 19 > language-local.json
python3 bench/language/run.py --check language-local.json
```

For a smoke test use `--warmups 0 --runs 1`. The unit tests can run without
Git history. They skip the cross-target integration test if QEMU is absent.
The comparison and replay commands require both targets.

To compare other trusted host compiler binaries, set `--before`, `--after`
or both. A path override bypasses manifest verification for that side.
The report records the SHA-256 digest and size of each compiler. Supply the
same overrides during replay.

```sh
python3 bench/language/run.py --before ./old-oil --after ./new-oil > custom.json
python3 bench/language/run.py --before ./old-oil --after ./new-oil --check custom.json
```

## Programs

The default inputs place callees before callers so both seeds accept the same bytes.
Counts include `main` and exclude builtins. Each program must exit zero, keep
stderr empty and print exactly the decimal value shown plus one newline.

| Program | Files | Functions | Source bytes | Expected stdout |
|---|---:|---:|---:|---:|
| `many_functions` | 1 | 8,193 | 227,248 | 12287 |
| `fanout` | 1 | 2,049 | 149,207 | 2865409024 |
| `deep_chain` | 1 | 2,049 | 135,955 | 12756640576407371743 |
| `repeated_files` | 33 | 2,049 | 123,628 | 196960 |

- **Many functions** declares 8,192 independent functions returning their
  ordinals. The entry point sums the first, middle and last.
- **Fanout** calls all 2,048 distinct leaves directly from `main`. A balanced
  sum bounds parser depth. The expected result is the sum of squares.
- **Deep chain** evaluates 2,048 stages. Starting at 1, each stage multiplies
  by 31 and adds its index, wrapping at 64 bits.
- **Repeated files** gives 64 helpers in each of 32 files the same body
  `3 * x + 7`. Names stay unique because the original seed shares a namespace
  across files. A final file calls the first and last helper from each file.

## Reading the JSON

By default, each of two warmups and 31 measured rounds contains all 16
combinations in shuffled order using random seed 73547. The runner pins
itself and its children to one logical CPU. The compiler gets an empty
environment, the same working directory and the same filenames on both
sides. Each build creates a fresh executable. The monotonic timer covers
process launch through exit and pipe collection, including source reads,
checking, code generation and output creation. Generation of inputs, reading
the output back, execution checks and cleanup happen outside this interval.

The runner checks the ELF machine type and executes the first image from
each combination. Every subsequent image from that combination must match
byte for byte. The two revisions may emit different code. Source sizes and
hashes include Oil's newline separator between files. `output_bytes` counts
the complete ELF image including headers and runtime. `bytes_delta` is the
later size minus the earlier size. `speedup` divides the earlier median by
the later median, so values above one mean a faster later build. Warmups
are stored separately from the measured samples in nanoseconds.

`--check` regenerates the programs and replays each combination once using
only local compiler inputs and commands defined in the runner. It checks
the recorded hashes, sizes, outputs, schedule and recomputed statistics.
It cannot authenticate the original machine or timings. These measurements
describe whole-program builds on a shared host with warm caches. They do
not measure incremental compilation or the speed of the resulting programs.
