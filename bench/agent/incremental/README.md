# Replaying focused Oil tests across edits

The separate [d853660 follow-up](risk.md) compares check, build and test
results with clean commands. It measures which failures a passing selection
can hide, including after changing an imported constant or a private helper.

The [local run](local.json) matched **1,147 of 1,147 measured pairs** across
37 steps and 31 rounds. Both commands ran on the same locked bytes and named
the same tests. They agreed even when a test returned false, the checker
rejected the program or discovery lost a test. Matching focused results
still missed a failing test outside the selection.

Caching cost time on the small project. On the larger one, the cache helped
most when repeating the same request. Across its four edits after the initial
build, caching cost a median **8.53 ms extra** per four-command sequence.
Including the cold start and two unchanged repeats, it saved **17.16 ms**
per seven-command sequence. These are paired differences on one shared host.

## Reproduce

Run from the repository root with Python 3.11+, Linux x64, Bash, GNU
coreutils, Git, a trusted checkout and an executable temporary filesystem.
The runner uses the local [oproject](../../../bootstrap/tools/oproject/)
driver and its checked-in Linux x64 seed. All project writes, candidate locks,
baseline files and caches are private temporary copies. No network or compiler
installation is required.

```sh
python3 -B -m unittest bench.agent.incremental.test_replay
python3 -B -m bench.agent.incremental.report --check-inputs
TMPDIR=/tmp python3 -B -m bench.agent.incremental.run --core 12 --runs 31 > /tmp/oil-replay.json
python3 -B -m bench.agent.incremental.report --check-inputs /tmp/oil-replay.json
```

Use an available logical CPU and `--runs 1` for a smoke run. The runner pins
itself and all children before measuring. The first two rounds always serve
as warmups. [report.py](report.py) checks the saved observations, expected
cache transitions, sample counts, timings and pair order without running Oil.
`--check-inputs` also requires matching SHA-256 hashes for the measurement
code, project and toolchain. The saved `checkout` is the Git HEAD at measurement
time, `28139afd7daf46f7df96e0a84bbae24a3069ac17`. The new runner was in
the working tree. Its exact source hashes are in the report.

## What changed

[The two sequences](cases.py) start from the
[stock project](../../../bootstrap/examples/project/). Every round starts
each sequence with a fresh copy and empty cache. Within a sequence, edits
accumulate and one cache survives. Each edit must find exactly one occurrence
of its old text. The runner writes the changed files, calls `oproject lock`
when required and checks the lock against independent hashes in resolved
file order. One deliberately stale request keeps the previous lock.

The 30-step stock sequence begins with the original 1,229 source bytes.

* **Unrelated edit and errors.** Inserting an unused function shifts
  `test_remaining`. The check misses, the runner hits, and the new row
  location must match the edited file. Returning 256 from the new `u8`
  function stops both modes before runner lookup, including on retry.
  Adding an unknown call in the vendor produces two independent errors.
  Both project commands report the first. A separate seed
  `check --json --all` must report both in order, with exact file and
  combined byte offsets, lines, columns, codes and messages.
* **Real test bodies.** Changing the shortfall assertion from 5 to 6
  leaves both focused runs passing. The full suite reports E081.
  Changing the selected remaining-stock assertion from 12 to 11 gives
  E081 even on an unchanged cache hit. Weakening it to `>= 11` passes
  the full identity guard. The guard checks names and files, so it cannot
  establish the strength of an assertion.
* **Stale graphs.** Moving the receipt source into a new dependency
  package with the old lock fails at `pack` before lookup. Refreshing
  the lock changes both keys despite unchanged source paths and bytes.
  A separate edit switches a transitive vendor call between two initially
  equivalent helpers. Changing the former callee reuses the runner.
  Changing the new one invalidates it and fails both selected tests.
* **Reordered record and spills.** An eight-field record stays live as
  the first argument while the second uses a record update with a call to
  obtain its base. The 16-word call checks every field in both arguments.
  Reversing equally typed fields breaks positional construction. Labels
  restore the result. A 65,536-byte comment inside a retained declaration
  forces the suite helper's large-declaration write path. An edit beyond
  that buffer boundary must fail the test. Undoing it reuses the earlier
  passing snapshot and image.
* **Lost identity and fallback.** After a test rename, the old selection
  fails at discovery and the full guard reports the missing and added
  identities. Retargeting succeeds. An invalid parameterized test forces
  the whole-project runner, with E080 on cold and warm runs and no
  separate focused runner entry.

The seven-step wide sequence adds balanced trees of 8,191 selected and
4,095 unselected functions, bringing the initial source to 459,587 bytes.
The original tests check the sums. Changing an unselected leaf breaks the
full suite. Changing a selected leaf breaks the focused suite as well.
Editing the selected assertion makes it pass again, then restoring the
other leaf repairs the full suite. This synthetic scale case separates
the costs of two runner hits, two rebuilds and unchanged repeats.

## Comparisons and controls

[run.py](run.py) invokes fresh processes for
`oproject test --locked --only test_remaining --only test_exact_stock`,
with the first name updated after the rename. Only the cached invocation
adds `--cache-dir`. The fresh command recompiles a whole-project test entry
that calls the selected tests. The cached command can build a standalone
runner with the retained declarations. A hit still executes the tests.
This measures the two complete driver paths, including helper builds,
snapshot work, discovery, validation, execution, reporting and cleanup.

Each pair must have empty stderr, matching exit codes and identical parsed
JSON after removing only the cached command's `cache` object. The
[oracle](oracle.py) independently checks the expected report, including
test order, source coordinates and failure diagnostics. It checks both key
histories and hit flags, including reuse of earlier snapshots after undo.
Rejected checks must leave no entry. Absolute driver filenames contribute
to the keys, so different checkout paths can produce different digests.

Each sequence captures a real, successful, uncached full-suite report on
its first snapshot. Later full controls use that file with `--baseline`
in separate commands. Focused requests cannot use a baseline. The multi-error
controls run the seed directly with the same ordered paths. These controls
follow each relevant pair. They are excluded from the comparison.

## Local timings

These are median wall milliseconds on logical CPU 12 of a shared AMD Ryzen
AI Max+ 395 Linux x64 host, with Python 3.14.8, Bash 5.3.20 and tmpfs.
Seed 73547 chooses the first mode within each adjacent pair. The two
sequences and their steps stay in order. The timer includes process launch,
pipe collection and exit. It excludes Python fixture generation, report
validation and cleanup of the outer temporary project. OS caches can be
warm even when the project cache starts empty.

| Sequence and step | Fresh | Cached | Paired cached − fresh [95% interval] | Cached faster |
|---|---:|---:|---:|---:|
| Stock cold | 12.02 | 21.02 | +8.69 [8.26, 9.15] | 0/31 |
| Stock unchanged | 11.57 | 17.73 | +6.20 [5.96, 6.42] | 0/31 |
| Stock unrelated | 11.50 | 18.44 | +6.80 [6.66, 7.09] | 0/31 |
| Stock selected assertion | 11.56 | 19.21 | +7.48 [7.25, 7.63] | 0/31 |
| Wide cold | 87.96 | 95.31 | +6.65 [6.29, 7.54] | 1/31 |
| Wide unchanged | 87.64 | 71.22 | −16.23 [−17.37, −15.25] | 31/31 |
| Wide unrelated | 87.27 | 85.52 | −2.06 [−2.61, −1.22] | 29/31 |
| Wide selected leaf | 87.24 | 93.36 | +6.16 [5.81, 6.74] | 0/31 |
| Wide unchanged failure | 87.42 | 71.08 | −16.16 [−16.71, −15.65] | 31/31 |
| Wide selected assertion | 87.62 | 94.42 | +6.05 [5.33, 7.61] | 0/31 |
| Wide unselected repair | 87.94 | 85.83 | −1.51 [−2.63, −0.93] | 28/31 |
| Wide four relocks after cold, test commands only | 350.29 | 358.87 | +8.53 [6.44, 10.76] | 0/31 |
| Wide all seven test commands | 611.39 | 597.18 | −17.16 [−19.21, −13.31] | 31/31 |

**Setup costs** below are medians of sums within each round. The last two
columns add the same measured copy, source writes and lock work to each
mode's test commands. They estimate one path through the sequence. The
full-suite and compiler controls are separate verification work.

| Sequence | Copy | File writes | Lock refreshes | Controls | Setup + fresh | Setup + cached |
|---|---:|---:|---:|---:|---:|---:|
| Stock, 30 steps | 0.30 | 0.82 | 140.33 (23) | 64.08 | 494.64 | 679.10 |
| Wide, 7 steps | 0.27 | 0.68 | 65.13 (5) | 299.75 | 677.82 | 662.86 |

The initial full baseline command alone cost 11.67 ms for stock and
87.59 ms for wide. On the unrelated edits a lock refresh including its
write cost 6.01 and 13.15 ms respectively. Cached command times already
include any cost to create and populate the cache.

[Raw rows](local.json) store which mode ran first and nanoseconds for
edit writes, lock refresh, fresh test, cached test and control. A null
means the operation was absent. Sample indexes align across steps. The
first two rows per step are warmups. The common observation is stored
once after checking equality across all rounds. `snapshot_sha256` hashes
the independently computed candidate lock and `lock_sha256` hashes the
lock in use. They differ only for the stale graph.

The [sign-test intervals](../../gaps.py) use the median of within-round
differences. Subtracting two column medians may yield another number.
Intervals assume independent rounds with a common median and apply
individually without multiple-comparison adjustment. The run measured
one driver, seed, host and workload mix. It cannot establish general
savings, cross-target equivalence or correctness for unselected tests.
