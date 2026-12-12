# Self-hosted compiler scaling

[The runner](run.py) compares two Linux Oil compilers on the same
[generated programs](workloads.py). Each compiler runs on the host CPU and
builds every program for both Linux x64 and Linux ARM64. QEMU runs only the
foreign executables, outside the compile timer.

## Recorded builds

We compared [Oil at 56cc08d](https://github.com/nearbycoder/oil/tree/56cc08da4080c8060c1c74a2e1f88eb534828881)
with [Oil at 42c141f](https://github.com/nearbycoder/oil/tree/42c141fb802ee49a345eb1772865084b8089b890)
on logical CPU 8 of an AMD Ryzen AI Max+ 395 running Linux x64. Each time
is the median of 31 builds after two warmups. Percentages use the unrounded
medians. The Linux x64 compiler seed grew from 184,868 to 186,884 bytes
(+1.1%). Both compilers produced byte-identical executables for all 16
matched combinations of program, declaration order and target.

### Callees first

The [raw samples](results.json) show a 33.9% to 49.2% reduction in median
build time. The largest drop was for the 8,193-function program targeting
ARM64. The new compiler limits lexer lookahead to punctuation and emits
common instructions directly, including function entry and exit code.
The comparison covers all changes between the revisions, including support
for inferred generic functions.

| Program | Target | Before (ms) | After (ms) | Time saved |
|---|---|---:|---:|---:|
| `many_functions` | linux-x64 | 14.008 | 8.088 | 42.3% |
| `many_functions` | linux-arm64 | 15.683 | 7.974 | 49.2% |
| `fanout` | linux-x64 | 11.874 | 7.552 | 36.4% |
| `fanout` | linux-arm64 | 12.472 | 7.419 | 40.5% |
| `deep_chain` | linux-x64 | 10.081 | 6.538 | 35.1% |
| `deep_chain` | linux-arm64 | 10.582 | 6.443 | 39.1% |
| `repeated_files` | linux-x64 | 10.027 | 6.625 | 33.9% |
| `repeated_files` | linux-arm64 | 10.404 | 6.456 | 37.9% |

### Callers first

The [second comparison](callers.json) reverses declaration and file
order for both revisions. Each program starts with `main`. The compiler
indexes dependencies on demand, then visits them before emitting calls.
Median build times fell by 33.1% to 46.9%.
The [forward call suite](../../bootstrap/tests/forward/) exercises cycles,
long dependency chains and shared callees.

| Program | Target | Before (ms) | After (ms) | Time saved |
|---|---|---:|---:|---:|
| `many_functions` | linux-x64 | 14.430 | 8.652 | 40.0% |
| `many_functions` | linux-arm64 | 16.113 | 8.557 | 46.9% |
| `fanout` | linux-x64 | 12.103 | 7.926 | 34.5% |
| `fanout` | linux-arm64 | 12.707 | 7.796 | 38.7% |
| `deep_chain` | linux-x64 | 10.271 | 6.857 | 33.2% |
| `deep_chain` | linux-arm64 | 10.819 | 6.778 | 37.4% |
| `repeated_files` | linux-x64 | 10.146 | 6.793 | 33.1% |
| `repeated_files` | linux-arm64 | 10.517 | 6.638 | 36.9% |

## Declaration order

The [order study](order.json) uses only the compiler at `42c141f`.
Putting callers first increased median build time by 4.1% to 8.8%.
These samples come from a separate run that pairs the two layouts in
each round. The difference includes indexing, lookup, code layout and
measurement noise.

| Program | Target | Callees first (ms) | Callers first (ms) | Change in time |
|---|---|---:|---:|---:|
| `many_functions` | linux-x64 | 7.966 | 8.648 | +8.6% |
| `many_functions` | linux-arm64 | 7.853 | 8.545 | +8.8% |
| `fanout` | linux-x64 | 7.497 | 7.940 | +5.9% |
| `fanout` | linux-arm64 | 7.363 | 7.803 | +6.0% |
| `deep_chain` | linux-x64 | 6.444 | 6.841 | +6.2% |
| `deep_chain` | linux-arm64 | 6.388 | 6.788 | +6.3% |
| `repeated_files` | linux-x64 | 6.512 | 6.777 | +4.1% |
| `repeated_files` | linux-arm64 | 6.340 | 6.630 | +4.6% |

Reordering declarations preserved executable sizes and stdout in all
eight cases. It changed the executable bytes for `many_functions` and
`repeated_files` on both targets.

The `oil.order.v1` report uses `before` for callees first and `after`
for callers first. `forward_args` and `forward_input_sha256` identify
the reordered inputs. Both columns must use the same compiler digest.
The ratio `speedup` divides the median with callees first by the median
with callers first. The table shows the percentage change in time.

## Reproduce offline

Use a Linux x64 or ARM64 host, Python 3.11 or later, an executable temporary
directory and a local Git checkout containing
[`56cc08d`](https://github.com/nearbycoder/oil/commit/56cc08da4080c8060c1c74a2e1f88eb534828881).
The runner reads the earlier seed from that commit and the later seed from
`bootstrap/seeds/` in this checkout. It checks each against its own
`bootstrap/SHA256SUMS` before running either. The order study uses only
the checkout seed. To replay the three recorded reports, use this runner
on Linux x64 with the checkout seed from `42c141f`. Review
[seed provenance](../../bootstrap/README.md#verification-and-provenance)
before executing binaries.

Put `qemu-aarch64` on PATH on x64, or `qemu-x86_64` on ARM64. Alternatively
set `QEMU_AARCH64` or `QEMU_X86_64` to the emulator path. From the project
root, run the tests and replay the published reports.

```sh
python3 -m unittest bench.language.test_run
python3 -m bench.language.run --check bench/language/results.json
python3 -m bench.language.run --callers-first --check bench/language/callers.json
python3 -m bench.language.run --compare-order --check bench/language/order.json
```

For fresh measurements, choose an allowed logical CPU with `--core`
or omit it to use the first allowed CPU.

```sh
python3 -m bench.language.run --core 8 > language-local.json
python3 -m bench.language.run --callers-first --core 8 > callers-local.json
python3 -m bench.language.run --compare-order --core 8 > order-local.json
```

For a smoke test use `--warmups 0 --runs 1`. The unit tests can run without
Git history. They skip the cross-target integration test if QEMU is absent.
The comparison and replay commands require both targets.

To compare other trusted host compiler binaries, set `--before`, `--after`
or both. A path override bypasses manifest verification for that side.
The report records the SHA-256 digest and size of each compiler. Supply the
same overrides during replay.

```sh
python3 -m bench.language.run --before ./old-oil --after ./new-oil > custom.json
python3 -m bench.language.run --before ./old-oil --after ./new-oil --check custom.json
```

### Earlier reports

Use the runner and seeds at the linked revision to replay each set of
archived reports. Each study has its own samples and compiler digests.

| Revision | Callees first | Callers first | Declaration order |
|---|---|---|---|
| [`7d582fc`](https://github.com/nearbycoder/oil/tree/7d582fcc47c9f3654b26102ba0b86a703953107e) | [results](7d582fc-results.json) | [callers](7d582fc-callers.json) | [order](7d582fc-order.json) |
| [`b9a0b81`](https://github.com/nearbycoder/oil/tree/b9a0b81f89b5df0abdaed2c3818116baa0cf36b2) | [results](previous.json) | — | [order](previous-order.json) |

## Programs

The default inputs put callees first. With `--callers-first`, both compilers read the same reordered source files.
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
