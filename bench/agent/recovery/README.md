# Comparing an integrated Oil compiler with two baselines

The [runner](run.py) compares one trusted local compiler revision with
`1462112ec78cf6fb10185046fe16157f439fb0ae` and
`15cafea740fef3fc42b397a493d69f8c0f9204c0`. Each comparison gets its own
adjacent pair of builds in the same shuffled round. No samples carry over
from the [integrated](../integrated-cost/) or [signed](../signed-cost/)
study.

## Combined compiler at `1e15b7d9`

The [full results](results.md) come from [201 shuffled pairs](raw.json)
per job against each baseline, with two warmups per pair schedule.
The 17 inputs are fixed at the original compiler study's revisions.
The compiler ran on logical CPU 6 of a shared Ryzen AI Max+ 395 Linux
x64 machine, targeting both x64 and ARM64. All 34 executable images
matched their original bytes. The separate instrumented runs help
locate costs and do not enter the unmodified compiler timings.

* Against `15cafea7`, all 34 jobs were faster. The caller-first chain
  targeting x64 improved 9.13% [8.94%, 9.36%].
* Against `1462112e`, 30 jobs were faster. The same chain improved
  4.86% [4.64%, 5.10%]. Both ARM64 cross-builds of ofd and ojq were
  inconclusive. Records were slower by 0.27% [0.05%, 0.64%] on x64
  and 0.26% [0.02%, 0.54%] targeting ARM64. The latter changed sign
  with the order in which the two compilers ran.
* No comparison crossed the 5% regression allowance. The intervals
  describe individual jobs on this host. Dedicated ARM64 hardware and
  fresh input sets remain untested here.

Rebuild the table and repeat the untimed checks from a trusted checkout.

```sh
candidate=1e15b7d97d62c6eced45703ae68a90f9b86b57bf
d=bench/agent/recovery
python3 -B -m bench.agent.recovery.check --candidate "$candidate" --replay --markdown "$d/raw.json" | diff -u "$d/results.md" -
```

## Optional record fields at `90b6e9ec`

The [next run](record-options.md) used [61 new adjacent pairs](record-options.json)
per build and baseline on the same shared x64 CPU. All 34 jobs were faster
than `15cafea7`. Against `1462112e`, 25 were faster and seven were inconclusive.
Both records builds were slower. The paired cost increased **2.28%**
[1.35%, 3.17%] targeting x64 and **2.05%** [1.10%, 2.67%] targeting
ARM64. Both orders showed a slowdown. The inputs are the original fixed
programs, so these measurements include the cost paid by existing code
that does not use the new fields. All outputs matched the pinned images.
This study did not time `90b6e9ec` directly against `1e15b7d9`.

```sh
candidate=90b6e9ec7edc34bef886fd11d4800dc83a3d68ea
d=bench/agent/recovery
python3 -B -m bench.agent.recovery.check --candidate "$candidate" --replay --markdown "$d/record-options.json" | diff -u "$d/record-options.md" -
```

## Record checking at `b1a49514`

The merged compiler retains optional fields and reuses record layout and
bound checks. Both runs used the same 17 inputs, two targets and shared
Linux x64 host on CPU 6. All 34 images matched their pinned bytes.
ARM64 is a cross-build. These are compiler timings.

| Pairs per job | Baseline | Faster | Uncertain | Slower | Records x64 | Records ARM64 |
|---|---|---:|---:|---:|---:|---:|
| [61](record-checks-first.md) | `1462112e` | 19 | 6 | 9 | −4.46% | −5.00% |
| [201](record-checks.md) | `1462112e` | 34 | 0 | 0 | −8.30% | −7.60% |
| [61](record-checks-first.md) | `15cafea7` | 34 | 0 | 0 | −8.72% | −9.25% |
| [201](record-checks.md) | `15cafea7` | 34 | 0 | 0 | −12.10% | −11.37% |

We repeated the study after seeing nine slowdowns against `1462112e`.
Two examples illustrate how much the runs varied. Compiling ofd and ojq
for x64 took 3.78% and 3.60% longer on the first run, then 2.66% and
3.14% less time on the repeat. Each interval describes pairs within
one run. Neither sample establishes a stable improvement for those tools.
Keep the [first samples](record-checks-first.json) and
[repeat samples](record-checks.json) separate.

```sh
candidate=b1a4951444b296f18ebd6a9e76b06e5aaf37b568
for file in bench/agent/recovery/record-checks{,-first}; do
    python3 -B -m bench.agent.recovery.check --candidate "$candidate" --replay --markdown "$file.json" | diff -u "$file.md" -
done
```

## Requirements

Run from the repository root with Python 3.11+ and Git. Local Git history
must include both baselines, the candidate and the six revisions in the
[original runner](../compiler-cost/run.py). Archive reads disable lazy
fetching and object replacement. The candidate must be a distinct trusted
commit identified by its full Git ID. It must contain `bootstrap/oil.oil`,
`bootstrap/SHA256SUMS`, and the Linux x64 and ARM64 seeds built from that
source. The original five [instrumentation edits](../integrated-cost/run.py)
must each match exactly once. The runner reads these inputs from commits
even if the checkout has changed.

Collection and replay require Linux x64, an executable temporary directory
and QEMU AArch64 on PATH as `qemu-aarch64` or via `QEMU_AARCH64`.
Collection requires GNU stat and an available logical CPU. Select that CPU
and a scratch filesystem before starting. CPU 6 and Btrfs match the
signed study. CPU affinity alone does not isolate the core or fix its
frequency.

## Rehearse

The tests use synthetic clocks and read pinned inputs without running Oil.
The rehearsal below exercises every preflight check and both warmup rounds.
Its candidate has the same Linux compiler source and seeds as `15cafea7`.
Smoke reports have zero measured rounds. The checker refuses to print
timing tables for them.

```sh
python3 -B -m unittest bench.agent.recovery.test_cost
d=$(mktemp -d)
smoke=3f0246f0223bcce8ee809bfb0126473e4d7097ea
python3 -B -m bench.agent.recovery.run --candidate "$smoke" --core 6 --smoke "$d/smoke.json"
python3 -B -m bench.agent.recovery.check --candidate "$smoke" --replay "$d/smoke.json"
```

## Collect and verify a pinned revision

Set `CANDIDATE` to the full trusted commit ID and `CORE` to an available CPU.
Choose the number of measured rounds before collecting. Use 201 (default)
to match the signed study or 61 to match the integrated study. Output
files are created exclusively.

```sh
d=$(mktemp -d)
python3 -B -m bench.agent.recovery.run --candidate "$CANDIDATE" --core "$CORE" --runs 201 "$d/raw.json"
python3 -B -m bench.agent.recovery.check --candidate "$CANDIDATE" "$d/raw.json" > "$d/stats.json"
python3 -B -m bench.agent.recovery.check --candidate "$CANDIDATE" --replay --markdown "$d/raw.json" > "$d/results.md"
```

The [checker](check.py) recomputes unrounded statistics from the raw
durations. Without `--replay` it verifies Git inputs, metadata, schedule
and samples without executing Oil. The content checksum covers compact
key-sorted JSON excluding `content_sha256` itself and detects accidental
edits. Replay requires an explicit trusted candidate matching the report.
It rebuilds all seeds, probes and images and repeats the smoke checks.
It does not repeat timing rounds.

## What gets measured

1. Verify the [original report](../compiler-cost/raw.json) digest and
   ordered inputs. The same 17 inputs target Linux x64 and ARM64. Oil
   and seven tools come from `1e0e261`. Four generated cases in both
   declaration orders and the records case complete the set.
2. Verify manifest digests and ELF layout. Each x64 seed must reproduce
   both of its own Linux seeds byte for byte. Each also builds a probe
   compiler from a temporary instrumented copy of its source.
3. Before warmups, run all 204 combinations of compiler, job and mode.
   Check each reference ELF against the original size, hash and layout.
   The Oil images must equal the original seeds. Execute one smoke check
   per remaining image, natively or under QEMU. Every subsequent build
   must produce the same bytes. A failure stops collection.
4. Seed 73547 shuffles 68 comparisons per round and the order within each
   pair. Two warmups precede measured rounds. The [timer](../../language/run.py)
   covers a fresh x64 process running `build FILES... -o image --target TARGET`
   in an empty environment through exit. Validation and cleanup follow
   the timer. ARM64 timings measure cross-compilation.
5. A separate pass repeats the schedule on the probes. The five phases
   span process start to main, driver and input, setup and lexing,
   declarations through linking, and finish including timestamp output.
   The probe total sums phases per invocation. Only unmodified seeds
   determine the default build verdict.

The [paired analysis](../regression/compare.py) takes the median of
`100 × (candidate − baseline) / baseline` and the median of
`candidate − baseline` separately. It reports both build medians, wins, ties, losses
and changes split by which compiler ran first. Individual 95% sign-test
intervals use ranks 87 and 115 of 201 or 23 and 39 of 61. A regression
requires an unrounded lower percentage bound strictly above +5%. An
interval containing +5% leaves that allowance unresolved. Coverage assumes
independent rounds with a common median, without adjustment for multiple
comparisons. These jobs measure common accepted inputs and default build
latency. They cannot establish application runtime or the cost of new
language features on inputs that older compilers reject.
