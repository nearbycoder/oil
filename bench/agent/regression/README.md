# Check paired compiler builds

From the repository root, use Python 3.11+ to check the saved
[synthetic](../compiler.json) and [application](../applications.json)
studies and run the offline tests.

```sh
python3 -B -m bench.agent.regression.compare
python3 -B -m unittest bench.agent.regression.test_compare
```

These commands only analyze files in memory. They need no compiler, emulator,
Crude checkout, network or clock measurements. They can run in CI without
starting competing timing jobs. The saved results describe the compiler
hashes in the JSON. They say nothing about unmeasured working tree changes.
The application report also identifies the Git revisions. With only a
synthetic report the checker leaves `revisions` null.

For a new comparison, time both compilers together with the
[paired runners](../README.md#compiler-speed) on a quiet, pinned host. Run
one timing job at a time, outside shared CI. Keep each report separate from
the checked-in results. The application runner's `--agent` selects a fixed
historical pair. For new revisions its `measure` function needs the new
before and after commit IDs. Check either full report on its own or pass
both reports from the same compiler pair.

```sh
python3 -B -m bench.agent.regression.compare /tmp/compiler.json /tmp/applications.json
python3 -B -m bench.agent.regression.compare --margin 0 /tmp/compiler.json
```

## Reading the JSON

Each job compares adjacent process timings in the same shuffled round.
For every pair, the checker computes `after - before` in nanoseconds and
`100 * (after - before) / before` in percent. It reports both medians and
their two-sided 95% sign-test intervals. Percentages here use the median of
paired changes. The [study table](../README.md#compiler-speed) uses the
change between two separate medians. Positive changes mean slower builds.
Wins count faster after builds. All samples, including ties and outliers,
count. Warmups and stored summaries never enter the estimates.

The default margin of 5% follows the [general benchmark allowance](../../README.md#track-performance-during-changes).
The checker applies it to the **lower bound** of the paired percentage
interval, before rounding. Use `--margin 0` to flag every supported slowdown.
For example, the strict check below exits 1 on six slower builds in the
[declaration order experiment](../../order-followup/).

```sh
python3 -B -m bench.agent.regression.compare --margin 0 bench/order-followup/compiler.json
```

| Status | Paired percentage interval |
|---|---|
| `regression` | Entirely above the margin |
| `slower` | Entirely positive, lower bound at or below the margin |
| `faster` | Entirely negative |
| `inconclusive` | Includes zero |

Exit 1 means at least one job is in `regressions`. Gains on other jobs cannot
offset it. Exit 0 means no flagged job. Review slow or inconclusive rows and
repeat noisy measurements before drawing conclusions. The intervals assume
independent rounds with a common median. Coverage is per job, without a
multiple-comparison correction. Scheduling and shared host load can violate
the assumptions.

Exit 2 means invalid input, with a diagnostic on stderr and no partial JSON.
Checks include the full job matrix, seeded schedule including warmups, at
least six pairs, positive integer durations and matching compiler hashes
across suites. Synthetic workloads are regenerated to check their inputs,
commands and expected output. The original runners verify executable bytes
during collection. A saved digest alone cannot establish that every timed
output was correct.
