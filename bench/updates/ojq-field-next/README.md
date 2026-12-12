# Direct array construction from static paths in ojq

On the shared Linux x64 host, the new build took less wall time in
all 90 pairs across the six field-array cases below. Median time fell
21% to 45% on those inputs. On the CSV case from the
[earlier scanner study](../ojq-scan/), the median fell from 38.386
to 25.122 ms. **jq still had
lower median times on all six.** Two comparison controls showed
slowdowns in individual runs, detailed below.

## What changed

The baseline already includes `abaff72f`, which skips an intermediate
stream for a field or literal subscript on the current input. Building
`[.job.id,.job.user,.latency,.state]` still ran the VM for each comma,
nested access and operand. The [updated evaluator](../../../bootstrap/tools/ojq/expression.oil)
reuses the comparison planner to link static accesses once. It writes
the elements in order into a fresh array. A missing key produces null.
An incompatible input discards the tentative array and runs the
original expression so the VM handles errors and catches.

Each list must consist entirely of identity, number and string literals
or static paths on the input. Path tracking, computed keys, optional accesses,
generators, arrays over 512 tokens and evaluations near the VM's limits
retain the ordinary evaluator. The CSV formatter and input reader are
unchanged. The x64 image grew by 1,076 bytes to 359,013 bytes. The
ARM64 image grew by 1,192 bytes to 411,448 bytes.

## Measurements

Times are median wall milliseconds per process. Each gap is the median
of within-round differences with a two-sided [sign-test interval](../../gaps.py).
The last column counts rounds with a strictly shorter time for the new
build than for its predecessor. The intervals assume independent rounds
with a common median. They have no correction for multiple comparisons.

| Case | Before | After | jq | After − before [95% interval] | Faster pairs |
|---|---:|---:|---:|---:|---:|
| `jobs` | 33.584 | 18.353 | 9.175 | -15.872 [-17.573, -14.332] | 15/15 |
| `csv` | 38.386 | 25.122 | 11.564 | -13.128 [-13.793, -11.328] | 15/15 |
| `columns` | 64.108 | 44.080 | 18.008 | -20.804 [-22.592, -18.695] | 15/15 |
| `indices` | 50.819 | 33.547 | 13.260 | -17.053 [-18.417, -16.169] | 15/15 |
| `mapped` | 37.785 | 24.033 | 18.629 | -13.723 [-14.271, -12.750] | 15/15 |
| `caught` | 19.651 | 15.456 | 5.737 | -4.920 [-5.160, -4.199] | 15/15 |
| `dynamic` | 35.112 | 35.564 | 9.553 | +0.203 [-1.052, +0.723] | 6/15 |
| `fields` | 27.046 | 29.165 | 12.222 | +1.281 [+0.415, +2.344] | 1/15 |
| `control` | 44.515 | 44.713 | 14.930 | +0.340 [-0.916, +0.699] | 6/15 |
| `projection` | 3.499 | 3.437 | 67.564 | -0.112 [-0.140, +0.074] | 10/15 |

The first five cases construct arrays of nested job fields, the same
fields followed by `@csv`, three flat fields, three literal indices
(including one out of range), and three fields inside `map`. They use
the earlier study's `csv`, `csv`, `fields`, `joined` and `diff` inputs,
respectively. The sixth, `caught`, runs `try [.id,.times[0]] catch null`
on 5,000 generated records. In 963 of them the last lookup encounters a
string and must fall back. The [runner](run.py) defines all filters and
the deterministic input generator.

The `dynamic` control uses `.job.user // "anon"` in the array and
produces the same bytes as `jobs`. The other controls are
`.actual >= .goal`, `.actual + .goal` and the packed `.ok` projection.
The interval for the field comparison favored the baseline. The other
three control intervals include zero.

### Separate comparison run

After seeing the slower `fields` control, I repeated it with two related
comparisons, `.actual < 100` and `.metrics.actual <= .target`, on the
same CPU and binaries with a fresh schedule. The repeat did not resolve
a difference for `fields` or `threshold`. The new build was slower on
`nested` in 14 of 15 pairs. These comparisons bypass array construction.
The measurements leave the cause open. The [second run](comparisons.json)
is separate from the [main run](samples.json).

| Case | Before | After | jq | After − before [95% interval] | Faster pairs |
|---|---:|---:|---:|---:|---:|
| `fields` | 26.786 | 26.704 | 11.606 | +0.046 [-0.460, +0.156] | 7/15 |
| `threshold` | 24.809 | 24.556 | 10.793 | +0.021 [-0.409, +0.946] | 7/15 |
| `nested` | 29.267 | 30.517 | 12.070 | +1.097 [+0.740, +1.916] | 1/15 |

## Correctness and scope

Before each run, jq 1.8.2 and both revisions on native Linux x64 and
QEMU AArch64 11.1.4 agreed on all 35 scanner cases and six additional
cases. The runner requires exit zero, empty stderr and byte-identical
stdout, and checks the 35 original input and output hashes. It also
checks every warmup and timed invocation against jq after stopping the
clock. Only native x64 processes enter the timings.

A separate untimed probe reproduced a **pre-existing difference**.
For input `[[],{}]` and `map(try [.a.b?] catch "error")`, jq returns
`["error",[null]]`. Both ojq builds return `[[],[null]]` on both
targets. ojq suppresses the error at the earlier `.a` access too.
This expression uses the ordinary evaluator. The `optional` record in
the main samples contains its exact input, filter and outputs.

The [full verification log](verify.log) covers the tool suite on both
targets, including the new [array checks](../../../bootstrap/tools/ojq/tests/check.py)
for type errors, generators, duplicate keys, metadata, token limits,
expression depth and workspace exhaustion. The ARM64 seed under QEMU
also reproduced the ARM64 images from the x64 seed byte for byte.

## Protocol and reproduction

Both runs used logical CPU 10 of a shared 32-thread AMD Ryzen AI Max+
395 Linux host. CPU 26 shares the core. Pinning gave no exclusivity.
The one-minute system load average ranged from 11.95 to 12.71 in the
main run and 8.58 to 8.69 in the repeat. The raw files include UTC
times and the first four fields of `/proc/loadavg` before warmups
and after every round. Load, scheduling and process startup can affect
these short trials.

Python 3.14.8 shuffled case order, adjacent before/after order and
whether jq ran first or last. Each run had two warmup rounds and 15
measured rounds, with seeds 97031 and 15247 respectively. Elapsed
time includes launch, reading the same pre-read Btrfs file, capturing
stdout and stderr, and exit. The raw nanoseconds retain execution order.

The runner uses the x64 seed and sources at
`967db0a8d8e8c98d6b6dd7c945b9565d7905783c` for both builds, replacing
only `tools/ojq/expression.oil` under `bootstrap` with the version at
[`838f76b8`](https://github.com/nearbycoder/oil/commit/838f76b80553c4f06debe72b8daeedc8c8677af2)
for the candidate. The samples retain the original worktree commit
`71ed456d3b964775551678beda97016e0dac706a` for that same source file.
The main samples record the compiler, source and executable hashes.

From the repository root, verify the [digests](manifest.json),
fixtures, schedules and both tables offline with

```sh
python3 -B -m bench.updates.ojq-field-next.run --check
```

For an untimed replay, make both commits available locally, put the
recorded jq on PATH and set `QEMU_AARCH64` to the emulator path.
Set `LD_LIBRARY_PATH` if the emulator needs it.

```sh
python3 -B -m bench.updates.ojq-field-next.run --replay
```

For fresh JSON on stdout, select a Btrfs directory with `TMPDIR` and
replace `--replay` with `--measure --core 10` or `--comparisons --core 10`.
Change the CPU number if needed.
