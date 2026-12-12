# Linux commands after the strict checks

Oil at `eb9798d1` built all five commands with `--must-use --strict-borrows`.
Each strict image was byte-identical to its default build. Since the
[preceding study](../commands-options/), ogrep now checks capture replay
and odu checks diagnostic writes. Their executable hashes changed.
The ofd, ojq and oawk images stayed identical, as did all ten Blood and
system executables. [The runner](replay.py) pins the revised inputs and
checks the rebuilt compiler against its seed.

## What repeated

In [two new runs](results.md), sparse counting and reading JSON `.ok`
favored Oil every time against both peers. The directory comparisons
were sensitive to launch order. All eight individual 95% intervals for
disk usage included zero. Both listing workloads favored Oil against fd.
The second run's interval for finding Rust files against bfd included zero.

Changing a filter on the same input changed the result.

| Workload | Oil wall median, ms | Blood wall median, ms | System wall median, ms |
|---|---:|---:|---:|
| Read JSON `.ok` | 1.13 / 1.11 | 1.97 / 1.98 | 18.00 / 18.01 |
| Compare JSON `.status == 200` | 26.53 / 26.35 | 6.79 / 6.82 | 19.38 / 19.29 |
| Filter CSV on `$3 >= 95` | 2.10 / 2.12 | 1.61 / 1.63 | 6.22 / 6.23 |
| Filter CSV on `$3+0 >= 95` | 32.65 / 32.69 | 2.94 / 2.97 | 6.50 / 6.49 |

The two JSON filters produce identical output here. The two CSV filters
also agree. Oil lost all 72 rounds of both the JSON comparison and the
arithmetic filter to each peer. The simple CSV filter beat GNU awk every
time and lost to bawk every time. These inputs exercise known slow paths.

## Method and limits

The [same collector](../commands-options/collect.py) ran two warmups and
36 rounds per workload in each run, balancing all six launch orders.
Each of the 1,944 measured processes had to exit successfully. Before
and after each run, all 27 commands had to reproduce their expected
output. The [original protocol](../commands-options/README.md) describes
the tree, inputs, order-balanced blocks and paired sign intervals.
The intervals are individual, with no adjustment for multiple comparisons.

CPU 9 ran on shared Linux x64 hardware with warm tmpfs inputs while
other verification was in progress. One-minute system load ranged from
5.74 to 5.89. These whole commands cannot isolate a compiler change or
predict ARM64 performance. The normal workloads do not force stderr to
fail or exercise every regex capture.

## Reproduce

From the repository root, audit the recorded samples and regenerate
the table offline.

```bash
set -euo pipefail
d=bench/agent/commands-checked
m=bench.agent.commands-checked
(cd "$d" && sha256sum -c SHA256SUMS)
python3 -B -m unittest "$m.test_replay"
python3 -B -m "$m.replay" | diff -u "$d/results.md" -
```

For an untimed rebuild and output replay on the same host, use the
[prerequisites and Blood image pins](../commands-options/README.md#verify-offline).
A fresh collection needs a new directory.

```bash
export TMPDIR=/tmp
python3 -B -m "$m.replay" --replay "$BLOOD_DIR" | diff -u "$d/results.md" -
out=$(mktemp -d)
python3 -B -m "$m.replay" --directory "$out" --collect "$BLOOD_DIR"
```
