# Native Apple silicon build latency

Run the [benchmark](run.py) with a native ARM64 Python 3 on a Mac.
Use a trusted [Oil compiler bundle](../../bootstrap/targets/macos/) containing
`oil-macos`, the [hello sample](../../bootstrap/targets/macos/hello.oil) as
`hello.oil`, and the compiler's Oil sources. The script runs the compiler
and the executables it produces.

```sh
python3 -IB bench/macos/run.py /path/to/bundle --rounds 31
```

An optional `sources.txt` in the bundle lists one relative compiler input
path per line in build order. Without it, the runner uses these files in
`src/`, in order.

```text
before.oil literals.oil after.oil sha256.oil image.oil
stat.oil redirect.oil runtime.oil macho.oil
```

Each round builds the sample and the compiler once, in a seeded random
order. The timer covers native process launch through exit, including
reading source, generating and signing the Mach-O image, and writing to
a fresh path. The Mac schedules the processes normally. Transfer the
bundle before running so network latency stays outside the measurement.

Outside the timer, every compiler rebuild must match the input compiler
byte for byte. Every sample must match the first sample binary, return
zero, print the expected text, and write nothing to stderr. Temporary
outputs are removed even on failure. A failed check aborts the run.

The JSON on stdout includes the CPU model, OS and Python versions, input
and output hashes, order, two warmup rounds and raw timings. The medians
in `workloads.hello.median_ms` and `workloads.compiler.median_ms` exclude
the warmups. Input byte totals count source files before the compiler
inserts separators.

## Paired SHA-256 comparison

The [raw measurements](sha256.json) cover 51 measured rounds on one
Apple M6 running macOS 27.3 with native Python 3.9.6. The integrated
compiler at `2523686` supplied both source sets. For the baseline only,
the runner restored [sha256.oil](../../bootstrap/targets/macos/sha256.oil)
from `db2f137`. That function hashes Mach-O pages for code signing.

| Native build | Original median | Updated median | Time reduction | Faster rounds |
| --- | ---: | ---: | ---: | ---: |
| Same current compiler sources | 15.710 ms | 14.137 ms | 10.01% | 37/51 |
| Each compiler rebuilding itself | 14.327 ms | 12.787 ms | 10.75% | 37/51 |
| Hello sample | 2.605 ms | 2.218 ms | 14.86% | 45/51 |

The first row holds all 166,598 source bytes and the output image
constant. Use it to compare compiler work on the same input. The second
row tests a real self-build, where the updated source adds 2,413 bytes.
The fixed workload uses shared absolute source paths, while self-builds
use relative paths in each compiler's own directory. Compare variants
within each row. Percentages use unrounded medians. Faster rounds count
paired wins within a round. Thermal state, scheduling and filesystem
caches can change the results, especially for a process as short as
hello. These timings describe end-to-end compilation on this Mac.
They do not isolate hashing throughput or measure application speed.

Run the [paired harness](compare.sh) from the repository root with Git
history containing `db2f137` and a trusted Apple silicon SSH destination.
Use the same Oil seed and compiler sources as `2523686` to reproduce these
inputs. The script checks the rebuilt compiler against the Mac seed in
the checkout. No benchmark files need to be installed on the Mac.

```sh
bench/macos/compare.sh SSH_HOST 51 > /tmp/oil-sha256.json
```

The [Mac runner](compare.py) checks both signatures, tests both digests
against Python's SHA-256, requires exact self-rebuilds and compares
seven sample executables byte for byte. Each round shuffles all six
builds using a fixed seed. The first three rounds warm up the machine
and are excluded from the medians. Each timed result must match its
reference binary, and every hello executable must print the expected
output. Validation, SSH transfer and cleanup are outside the timer.
The JSON records all timings, execution order and input and output
hashes. The scripts remove both staging directories on exit.
