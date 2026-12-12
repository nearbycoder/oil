# oawk grouped regex filters against GNU awk and Blood

On 8,000 log records, the filter `/^(ERROR|WARN)|timeout/` followed by
regional totals fell from **30.480 to 3.565 ms**. GNU awk took 3.404 ms
and Blood's bawk took 5.579 ms. All four programs printed
`326085 331063 332129`. For `/^WARN|[tu]imeout/` and a single sum,
oawk fell from **30.073 to 3.158 ms** and beat both peers in every round.

The updated oawk had a lower median than its parent on **6 of 12** cases,
GNU awk on **4 of 12**, and bawk on **3 of 11** comparable cases. The
`class` filter and the separate `packed` sum were fastest in oawk among
the three current programs. On `nullable_totals`, even an 81.78% reduction
left oawk slower than both peers.

## Timings

The [raw data](samples.json) contain 51 measured rounds. Times are
median wall milliseconds per process. Change compares unrounded oawk
medians. The paired column reports the median of the within-round
differences (after minus before) and its [95% sign-test interval](../../gaps.py).
Wins count rounds in which the updated oawk finished faster than its parent.

| Workload | Before | After | Change | Paired ms [95% interval] | Wins | GNU awk | bawk |
|---|---:|---:|---:|---:|---:|---:|---:|
| group_totals | 30.480 | 3.565 | -88.30% | -26.933 [-26.965, -26.888] | 51 | 3.404 | 5.579 |
| nullable_totals | 67.384 | 12.280 | -81.78% | -55.141 [-55.336, -54.997] | 51 | 4.822 | 1.126 |
| class | 30.073 | 3.158 | -89.50% | -26.924 [-26.981, -26.880] | 51 | 3.852 | 6.165 |
| case | 34.925 | 4.014 | -88.51% | -30.902 [-30.988, -30.829] | 51 | 4.599 | — |
| empty | 29.446 | 29.919 | +1.60% | +0.517 [+0.447, +0.565] | 0 | 10.178 | 3.458 |
| grouped | 3.092 | 2.566 | -16.99% | -0.526 [-0.542, -0.510] | 51 | 1.804 | 0.721 |
| branches_totals | 2.404 | 2.457 | +2.19% | +0.056 [+0.045, +0.072] | 4 | 2.950 | 1.074 |
| unfiltered | 2.526 | 2.538 | +0.44% | +0.001 [-0.005, +0.022] | 22 | 1.584 | 0.546 |
| value_decimal | 6.288 | 6.717 | +6.83% | +0.426 [+0.418, +0.438] | 0 | 2.664 | 0.812 |
| packed | 2.722 | 2.725 | +0.11% | -0.025 [-0.043, +0.026] | 29 | 13.794 | 2.931 |
| dense | 15.252 | 8.557 | -43.90% | -6.718 [-6.733, -6.691] | 51 | 3.444 | 0.416 |
| dynamic | 19.034 | 19.366 | +1.74% | +0.307 [+0.264, +0.365] | 1 | 5.237 | 2.619 |

**One exclusion.** On `case`, the arguments include `-v IGNORECASE=1`.
Bawk 0.1.1 exited successfully with empty stderr and printed `0` followed
by a newline. GNU awk 5.4.1 and both oawk builds printed `492490` followed
by a newline. The runner records that exact mismatch in `bawk_skip` and
omits bawk from this case alone.

**Regressions.** Four paired intervals lie above zero. These cover the
empty-match fallback, the literal alternatives in `branches_totals`, decimal
aggregation and the changing pattern in `dynamic`. The largest increase
was 6.83% on `value_decimal`, which uses no regex. The intervals for
`unfiltered` and `packed` include zero. Code layout and shared host load
may affect these measurements. The intervals assume independent rounds
with a common median and have no adjustment for multiple comparisons.

The [earlier profile](../oawk-numeric-next/) explains how the matcher
skips impossible starting positions. This run uses its exact inputs and
programs, including 1,000 lines of dense near misses, 8,000 short records
with alternating patterns, 16,384 decimal values and a 150,000-record
packed sum. The four oawk executables match that study byte for byte.
The earlier 17-round run used a different logical CPU and schedule and
reported lower medians for every case. These results stand separately.

## Builds and checks

The [manifest](manifest.json) pins all compiled sources, both seed images,
the six executables and the sample file. Before is the immediate parent
`37554ac18c6033f2010536a60c4c4001d8facea2`. After is
`8691a458b2522c2799c39028a2082a55d502d7a4`. Only `regex.oil` differs
among the five compiled files. The Linux x64 seed from
`480db0b7a6bc1c0ae857938c4f37f38d8ed22308` compiled both versions
for Linux x64 and Linux ARM64. The runner checked their ELF layouts.

| Executable | Bytes | SHA-256 |
|---|---:|---|
| `before` | 185,256 | `511b689556ccd5ee155ab3b1393854c771669b507bd038f34c8d625b6cf1a02b` |
| `after` | 186,536 | `65bb782600f6361dc58c8e856c074ac0e2ac4acd9bb2f58ad825b5b5bf864ec4` |
| `before-arm64` | 212,820 | `78220fa5b01c5d8723685d27b7754b8fa791dd1b6e685db569789b2ea9c1db7f` |
| `after-arm64` | 214,332 | `323983fc48c5780d0cf7876b5cf9ddd131a54520e74052fdf2d2fd068a330428` |
| `gawk` | 1,459,216 | `19deee5f93180e2ffd1ee02c13d29391a2513499661234545c279fd14b360dfe` |
| `bawk` | 1,596,336 | `35e31cca4edb795b48c98275f274681673013db97c426f2593e52c6bea98beeb` |

Before timing, the [runner](run.py) checked all 12 cases on all six
executables, including both untimed ARM64 builds under QEMU 11.1.4.
Each process received the same arguments and regular-file stdin for
its case. The runner required status zero, empty stderr and exact
reference stdout on all 94 warmup and 2,397 measured invocations.
It retained every sample.

The host was a shared AMD Ryzen AI Max+ 395 running Linux 7.2.10.
The driver and timed processes ran on logical CPU 13 with Btrfs inputs
under `out/`. The one-minute load average rose from 5.59 to 5.71.
Seed 73547 shuffled cases, the order of the two adjacent oawk commands
and the position of each eligible peer in every round. Two warmup
rounds preceded measurement. Timed processes ran with `LC_ALL=C` and
`TZ=UTC`. The timer started after opening stdin and included process
startup, execution, output capture and exit.

## Reproduction

From the repository root, Python 3.10+ can regenerate the fixtures,
check the pinned data and references, reconstruct the per-case tool
order and recompute the statistics and tables offline.

```sh
python3 -B -m bench.updates.oawk-groups-next.run --check
```

Replay and measurement also need the three local Git revisions, the
matching GNU awk on PATH, the matching bawk binary and QEMU for ARM64.
Adjust the paths below and set `LD_LIBRARY_PATH` if QEMU needs it.
Measurement uses logical CPU 13 by default. Use `--core` to select
another available CPU. Fresh runs report their own host and filesystem.

```sh
export QEMU_AARCH64=/path/to/qemu-aarch64
python3 -B -m bench.updates.oawk-groups-next.run --replay --bawk /path/to/bawk
python3 -B -m bench.updates.oawk-groups-next.run --measure --bawk /path/to/bawk > /tmp/oawk-fresh.json
```
