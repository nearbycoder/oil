# Cost of checking the full test list on rename

On this locked counter project, the extra check added **3.062 ms warm**
and **3.113 ms cold** to the median paired cost of a successful
`oagent rename`. Both intervals for the early conflict refusal include
zero. Each row covers 192 adjacent pairs on Linux x64, CPU 15.

| Input pages and outcome | Parent median (ms) | Change median (ms) | Paired change in ms [95% interval] | Change slower |
|---|---:|---:|---:|---:|
| Warm, publish | 61.401 | 63.259 | +3.062 [2.479, 3.568] | 156/192 |
| Cold, publish | 66.444 | 68.961 | +3.113 [2.669, 3.748] | 149/192 |
| Warm, conflict | 25.263 | 25.126 | +0.020 [−0.134, 0.162] | 98/192 |
| Cold, conflict | 29.059 | 29.006 | +0.090 [−0.112, 0.314] | 102/192 |

The paired change is the median of change minus parent within each
pair. Subtracting the two separate medians can give a different result.
The [sign intervals](../regression/compare.py) describe this run, with
no adjustment for correlated rounds or multiple comparisons.

When the parent ran first, successful edits added 2.823 ms warm and
3.130 ms cold. When the change ran first, they added 3.354 and 3.072 ms.
All four order-specific intervals excluded zero. Across the four blocks
the warm paired medians were +3.515, +2.481, +3.363 and +2.445 ms.
Cold medians were +3.220, +3.737, +1.712 and +3.885 ms.

**Host load varied substantially.** On this shared Ryzen AI Max+ 395
with Btrfs, one-minute load averages at block boundaries were 5.53,
5.88, 5.72, 9.67 and 55.04. The last block includes a 956 ms command.
Its warm publication interval alone included zero [−0.298, 4.749] ms.
All 1,536 measured commands remain in the comparison. These timings
cover one small project, one edit and one conflict on this machine.

## What changed

The [driver](../../../bootstrap/tools/oagent/oagent) already ran two
full suites. The original report is a baseline for the candidate. That
check allows new tests. Commit `bc0e42be3ab4080ab019005fc345eb4c64b505d3`
also builds the suite helper and checks the candidate report against the
original declarations without rerunning tests. Its direct parent
is `93fb8d6d93d7e245942ca500b78f7796e68111b7`.

The [replay](checks.py) extracts both revisions from local Git objects,
checks each seed against its own manifest and compares all inputs. Only
the Bash driver differs among files used for timing. Both revisions
rename `receipt` to `make_receipt` in the locked [two-package counter](../../../bootstrap/examples/project/).
The selected context names two tests. The complete suite also includes
`test_exact_stock` in the vendor file.

## Correctness controls

Every successful rename must match an independently constructed unified
diff, including the recomputed lock. The ordinary edit produces the same
1,597 bytes on both revisions and both targets. Its SHA-256 is
`e23266b7e12baac91dde0e56424b3713264d8c0352643525630c2444676ceaab`.
The audit applies each published patch to a copy with Git, compares
every file, regenerates the lock and reproduces both full test reports
with `oproject`. It checks and builds the original and edited sources
with `--must-use --strict-borrows`. The two images on each target must
be byte-identical, match the reported digest and print
`Remaining stock: 12` followed by a newline with exit zero.

For the last six cases below, the audit adds a private `test_saved` in
`vendor/stock/order.oil` and relocks. In disposable toolchains only,
it substitutes a candidate emitter for `rewrite.oil` and queries the
corresponding snapshot. This exercises the real downstream checks with
controlled candidate bytes. A normal rename never requests a visibility
change. The promotion replaces `private` with spaces and leaves the
selected files' rename intact.

| Case | Parent | With membership check |
|---|---|---|
| Ordinary rename | Publish | Publish |
| Rename to existing `order` | Refuse at rename | Same |
| Rename a shared test | Refuse at rename | Same |
| Changed source with old lock | Refuse at pack | Same |
| Old snapshot after relocking | Refuse at snapshot | Same |
| Inject just the intended rename | Publish | Publish |
| Promote private `test_saved` | Publish, four passing | Refuse at test, four passing |
| Hide `test_exact_stock` | Missing test | Same |
| Hide it and promote `test_saved` | Missing and added, count unchanged | Same |
| Break one assertion | One failed test | Same |
| Change application output | Refuse at build | Same |

On each target both revisions reported the same passing four-test result
for the promotion. The new refusal names the added test in
`detail.baseline.added`. All refusals must exit 2, preserve the project
and leave no patch. Matching membership cannot establish that assertions
remain equally strong.

Linux x64 ran natively. Linux ARM64 ran the seed, Oil helpers, tests and
applications under user-mode QEMU with native Bash and file utilities.
Guest launchers are confined to the correctness audit.

## Measurement and replay

The [collector](run.py) pins itself and its children to logical CPU 15
on Linux x64. Each wall time spans a complete `oagent rename` command
from process launch through report capture, cleanup and exit. Success
includes helper compilation, locking, both test runs, both application
builds, verification and patch publication. Context lookup for the
unchanged snapshot, fixture setup, page checks and independent output
checks are outside the timer. The conflict control stops before testing.

Each request gets fresh copies of all 32 inputs, including the compiler,
tool sources, scripts, manifest, lock and project sources. The collector
syncs and reads each copy. For cold runs it also requests eviction with
`POSIX_FADV_DONTNEED`. Immediately before launch, `fincore` must find
all 154 file pages resident for warm and zero for cold on this host.
These labels cover only the copied inputs. System utilities, filesystem
metadata, CPU caches and storage caches can stay warm. Neither revision
uses a project cache.

Each of four blocks starts with two unrecorded warmup rounds. The next
48 rounds shuffle all 24 orders of the four conditions twice. Each pair
runs consecutively and swaps its leader on the second copy of its
order. Each revision leads six times per condition per position in each
block. Every request, including warmups, must match the audited exit,
stderr, full stdout and exact patch bytes or absence. No outliers are
discarded.

The [recording](local.json) stores nanosecond pairs in parent, change
order for each condition, ordered by round. It includes the schedule
digest, input hashes, audit outcomes and summaries. The unit tests check
order balance and recalculate intervals offline. `--verify` reruns
the native and emulated correctness checks and recomputes the summaries
from the retained pairs. Collection needs CPU 15 and executable temporary
storage supporting page eviction. Use Linux x64, Python 3.11+, Git with
both revisions locally, Bash, GNU coreutils and diff, util-linux
`fincore` and an absolute `QEMU_AARCH64` path for the last two commands.
Run from the repository root.

```sh
python3 -B -m unittest bench.agent.rename-membership.test_run
python3 -B -m bench.agent.rename-membership.run --verify bench/agent/rename-membership/local.json
work=$(mktemp -d)
python3 -B -m bench.agent.rename-membership.run --collect "$work/fresh.json"
```
