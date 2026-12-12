# Oil build cost from 1462112 to 15cafea7

**All 34 default builds slowed down. All 34 ELF images stayed byte-identical.**
The newer compiler lost 6,581 of 6,834 adjacent pairs, won 253 and tied none.
The paired median increases ranged from 2.82% to 6.65%. Only x64
`deep_chain-forward` exceeded the [5% allowance](../regression/) in the
full run. Two other x64 jobs had intervals spanning 5%. All 31 remaining
intervals ended below 5%.

Compiling the original Oil source took 3.00% longer for x64 and 3.46%
longer for ARM64. The largest absolute increase was ARM64 `ojq`, up
504.9 µs [484.2, 528.1]. The [full tables](results.md) show both medians,
paired changes, losses, order effects and instrumented timings.

## The three x64 jobs near or above 5%

After the full run we repeated these three jobs with a new shuffle and
included every intervening change to the Linux x64 seed. Each cell is
a median paired percentage increase and its 95% interval. The two runs
are separate, with 201 measured pairs per comparison in each.

| Job | Full run | Focused repeat |
|---|---:|---:|
| `deep_chain-forward` | +6.65 [6.42, 6.88] | +7.21 [6.80, 7.51] |
| `deep_chain` | +4.82 [4.55, 5.15] | +4.83 [4.52, 5.11] |
| `fanout-forward` | +4.99 [4.87, 5.17] | +5.64 [5.21, 5.85] |

The 2,048-function chain with callers first lost 197 pairs in the full
run and 192 in the repeat. Its full-run median increase was 6.65% with
the older compiler first and 6.66% with the newer one first. With
callees first, the interval spanned 5% twice. Forward fanout cleared
5% only in the repeat. These jobs were selected after seeing their
full-run results. Host conditions and the mix of commands also differed.

In the [consecutive seed comparisons](steps.md), forward chain changed by
+0.23% [−0.02, 0.41] at `ae9e60ee` (reachability), +3.55% [3.24, 3.91]
at `8d822e80` (signed integers), +4.48% [4.19, 4.68] at `7347f6fd`
(result obligations and cycle diagnostics), then −1.35% [−1.52, −1.16]
at `15cafea7` (last seed change in `1e62d99e`). All three jobs got slower
at both middle steps and faster at the last. None uses signed syntax or
optional flags. The steps compare whole binaries, including code layout.
Their medians need not add to the endpoint estimate.

## Where the extra time showed up

We reran the original schedule with the [same probes](../integrated-cost/)
in scratch copies. Driver and input intervals included zero on all 34 jobs.
**Declarations took longer on all 34**, with 17 lower bounds above +5%.
For x64 forward chain, this phase rose 254.0 µs [245.1, 264.1], or 8.79%,
while setup and lexing fell 12.1 µs. This points to dependency ordering,
checking, code generation and linking as a group. The probes cannot isolate
one function. Their timing can also differ from the unmodified seeds.
For instance, x64 `records` rose 3.13% with probes and 4.53% without.
Only unmodified seed pairs count toward the default verdict.

## Separate signed workloads

`1462112` rejected both [native test programs](../../../bootstrap/tests/signed-native/verify.py)
on each target with `unknown type` at the first `i64`, leaving no image.
We compared `15cafea7` to the first signed-capable seed, `8d822e80`,
in a separate pass. This measures subsequent changes on signed inputs.
All four images matched between those compilers. Arithmetic printed the
expected 5,596 lines per target and guards printed 1,764.

Arithmetic builds rose 0.50% [0.25, 0.76] for x64 and fell 0.40%
[−0.67, −0.08] for ARM64. Both guard intervals included zero and the
direction changed with pair order on both targets. The newer seed won
397 pairs and lost 407, with no ties.

## Evidence and limits

- The [runner](run.py) reads local Git objects, checks the original
  [compiler-cost](../compiler-cost/) report digest and matches its ordered
  inputs. Oil and seven tool bundles come from `1e0e261`. Four generated
  programs in both declaration orders plus `records` complete the 17 inputs.
  Every x64 compiler reproduced its own x64 and ARM64 seeds exactly.
  Preflight checks ELF layout, compares Oil to the pinned reference seeds
  and smoke-tests the other programs natively or under QEMU AArch64 11.1.4.
  Every subsequent output must match the reference bytes.
- [Main data](raw.json) and [repeat data](steps.json) retain revisions,
  hashes, schedules, two warmups and all samples. No failed or discarded
  timings. Seeds 73547, 73548 and 73549 shuffle jobs and side order for
  the default, signed and focused passes. The separate probes reuse 73547.
  The [timer](../../language/run.py) covers a fresh x64 process running
  `build FILES... -o image --target TARGET` in an empty environment through
  exit. Validation, emulation and cleanup are outside it. ARM64 measures
  cross-compilation. These figures say nothing about program runtime.
- Shared Linux x64 AMD Ryzen AI Max+ 395, logical CPU 6 (sibling 22),
  Btrfs, warm caches, no CPU isolation or fixed frequency. One-minute
  load averages went from 5.11 to 4.15 for default builds and 4.85 to
  4.95 for the repeat. The [checker](check.py) uses the median of
  `100 × (after − before) / before` and separately the median difference.
  Sign-test limits use ranks 87 and 115 of 201. A regression requires the
  unrounded lower percentage bound to exceed 5%. Coverage assumes
  independent rounds with a common median and applies per comparison,
  without correction for multiple tests.

## Reproduce offline

Run from the repository root with Python 3.11+ and local history for the
pinned commits, including the original runner's revisions. Tests regenerate
both tables without running Oil. The checker prints unrounded statistics.

```sh
b=bench/agent/signed-cost
python3 -B -m unittest bench.agent.signed-cost.test_cost
python3 -B -m bench.agent.signed-cost.check
python3 -B -m bench.agent.signed-cost.check "$b/steps.json"
```

Replay and collection require Linux x64 with logical CPU 6 available, an
executable temporary directory and `qemu-aarch64` on PATH or set via
`QEMU_AARCH64`. Collection also uses GNU stat and creates new files only.

```sh
python3 -B -m bench.agent.signed-cost.check --replay --markdown | diff -u "$b/results.md" -
python3 -B -m bench.agent.signed-cost.check --replay --markdown "$b/steps.json" | diff -u "$b/steps.md" -
d=$(mktemp -d)
python3 -B -m bench.agent.signed-cost.run "$d/raw.json"
python3 -B -m bench.agent.signed-cost.run --steps "$d/steps.json"
```
