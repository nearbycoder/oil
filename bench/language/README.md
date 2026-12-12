# Self-hosted compiler scaling

[The runner](run.py) compares two Linux Oil compilers on the same
[generated programs](workloads.py). Each compiler runs on the host CPU and
builds every program for both Linux x64 and Linux ARM64. QEMU runs only the
foreign executables, outside the compile timer.

## Recorded builds

[Oil at 7d582fc](https://github.com/nearbycoder/oil/tree/7d582fcc47c9f3654b26102ba0b86a703953107e) and
[the preceding seed](https://github.com/nearbycoder/oil/tree/b9a0b81f89b5df0abdaed2c3818116baa0cf36b2)
each compiled four programs for two output targets. The Linux x64 host
used logical CPU 19 of an AMD Ryzen AI Max+ 395. Every cell is a median
of 31 builds after two warmups. We checked the executable and stdout
outside each timed build. The x64 seed grew from 163,532 to 176,800 bytes.

### Callees first

[Raw samples](results.json) show a 26.8% to 33.8% reduction in median
time. The compiler handles these programs directly. It stops scanning
a signature at its closing parenthesis, reads packed token positions
once per comparison and handles common expression states first.

| Program | Target | Before (ms) | After (ms) | Time saved |
|---|---|---:|---:|---:|
| `many_functions` | linux-x64 | 21.283 | 14.796 | 30.5% |
| `many_functions` | linux-arm64 | 23.179 | 16.977 | 26.8% |
| `fanout` | linux-x64 | 18.018 | 11.993 | 33.4% |
| `fanout` | linux-arm64 | 18.634 | 12.747 | 31.6% |
| `deep_chain` | linux-x64 | 15.497 | 10.258 | 33.8% |
| `deep_chain` | linux-arm64 | 16.191 | 10.945 | 32.4% |
| `repeated_files` | linux-x64 | 15.246 | 10.281 | 32.6% |
| `repeated_files` | linux-arm64 | 15.771 | 10.745 | 31.9% |

### Callers first

The [second comparison](callers.json) reverses declaration and file
order for both revisions. Each program starts with `main`. The compiler
indexes dependencies on demand, then visits them before emitting calls.
Changes to name lookup and graph traversal also apply on this path.
Median build times fell by 33.6% to 43.7%. The two compiler versions
produced byte-identical programs for every matched source order and target.
The [forward call suite](../../bootstrap/tests/forward/) exercises cycles,
long dependency chains and shared callees.

| Program | Target | Before (ms) | After (ms) | Time saved |
|---|---|---:|---:|---:|
| `many_functions` | linux-x64 | 25.559 | 16.053 | 37.2% |
| `many_functions` | linux-arm64 | 27.455 | 18.226 | 33.6% |
| `fanout` | linux-x64 | 22.088 | 12.548 | 43.2% |
| `fanout` | linux-arm64 | 22.655 | 13.317 | 41.2% |
| `deep_chain` | linux-x64 | 19.191 | 10.802 | 43.7% |
| `deep_chain` | linux-arm64 | 19.623 | 11.427 | 41.8% |
| `repeated_files` | linux-x64 | 18.416 | 10.742 | 41.7% |
| `repeated_files` | linux-arm64 | 18.897 | 11.171 | 40.9% |

## Declaration order

The [order study](order.json) compares the two input layouts using
only the new compiler. It measures the cost of putting callers first.
The percentage includes indexing, lookup, layout and measurement noise.

| Program | Target | Callees first (ms) | Callers first (ms) | Change in time |
|---|---|---:|---:|---:|
| `many_functions` | linux-x64 | 14.415 | 15.735 | +9.2% |
| `many_functions` | linux-arm64 | 16.309 | 17.691 | +8.5% |
| `fanout` | linux-x64 | 11.666 | 12.362 | +6.0% |
| `fanout` | linux-arm64 | 12.373 | 13.084 | +5.7% |
| `deep_chain` | linux-x64 | 9.985 | 10.599 | +6.1% |
| `deep_chain` | linux-arm64 | 10.604 | 11.241 | +6.0% |
| `repeated_files` | linux-x64 | 9.975 | 10.469 | +4.9% |
| `repeated_files` | linux-arm64 | 10.431 | 10.904 | +4.5% |

Before this change the measured overhead was 19.5% to 24.7%. It is now
4.5% to 9.2% on these inputs. See the previous [revision comparison](previous.json)
and [order study](previous-order.json). To replay either earlier report,
use [the earlier runner and seeds](https://github.com/nearbycoder/oil/tree/b9a0b81f89b5df0abdaed2c3818116baa0cf36b2).
The studies use different samples. The direct comparison of two revisions
with the same input order above controls for that difference.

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
[`b9a0b81f`](https://github.com/nearbycoder/oil/commit/b9a0b81f89b5df0abdaed2c3818116baa0cf36b2).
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
python3 bench/language/run.py --callers-first --core 19 > callers-local.json
python3 bench/language/run.py --callers-first --check callers-local.json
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
