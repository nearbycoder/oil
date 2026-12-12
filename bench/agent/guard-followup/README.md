# Callback ordering after the scope fix

The updated compiler cut steady build time for the [original 18-file
project](../guard-cost/) by **13.48–13.87%** against the provisional
compiler. It won all 256 steady copy pairs and 255 of 256 first launches
across two runs and two output targets. The separate counter pass found
13.47 million fewer user instructions per build. Every image matched.

## Did this recover the regression?

These are separate, direct comparisons of temporary compilers built from
Oil source. Each cell gives the median paired change in steady build time
and an individual 95% sign interval, in percent. Negative means faster.

| Comparison on `mixed` | x64 output | ARM64 output |
|---|---:|---:|
| [Prior → base](reproduce.json) | +8.92 [+8.78, +9.01] | +8.73 [+8.49, +8.87] |
| [Base → fixed](raw.json) | −13.62 [−13.74, −13.52] | −13.82 [−14.05, −13.74] |
| [Base → fixed, repeat](repeat.json) | −13.48 [−13.65, −13.36] | −13.87 [−13.97, −13.66] |
| [Prior → fixed](net.json) | −5.82 [−5.97, −5.64] | −6.42 [−6.64, −6.17] |

`prior` is the last source before lexical callback tracking (`65061691`).
`base` is the provisional compiler (`f282dda1`), ahead of the seeds.
`fixed` is the updated [compiler](../../../bootstrap/oil.oil), Git blob
`f1a3a1ddfae6c0df6485b132bb3b3c6148f2983a`. The first comparison
includes intervening changes. Only base → fixed isolates this graph edit.
The [full tables](results.md) include absolute times, both launch and file
creation orders, all controls and separate counts.

## Work avoided

The header scan already recognizes `:fn`. It now marks the pending
descriptor in the unused DFS parent slot. Before traversal the compiler
restores that slot and builds masks only for those headers and the
compiled prefix. A table records the initial bytes of receiver names.

A short body needs scope tracking only if a possible receiver precedes
`(`. On the first hit the compiler scans from the beginning of the body.
Matching initials can cause extra scans. Full name lookup, file visibility,
argument positions and lexical bindings still decide the edges. A receiver's
own mask still hides calls through callback parameters during DFS. Bodies
longer than 512 tokens always take the full walk because it can report a
nesting error before a cycle. The [callback tests](../../../bootstrap/tests/callbacks/verify.py)
exercise that precedence on either side of the limit.

The 768 short routes in `mixed` have no possible receiver calls. The
long entry function still takes the full walk. The `dense` control wraps
each route's division in `apply(identity, ...)`, keeping the output
unchanged. Its steady builds improved 2.30–2.50%. The two-route `small`
case improved 1.34–1.87%. The steady intervals for `tiny` included zero,
and its first-launch estimates changed sign by launch order.

There were small slowdowns. Across the two runs and targets, steady
`direct` builds took 0.71–0.86% longer, `ordered` 0.40–0.45% longer
and `oil` 0.68–0.75% longer. Their median instruction changes were at
most one instruction in magnitude. Whole executable layout can affect
timing. No control met the [regression criterion](../regression/) of a
lower percentage limit above +5%.

## Collection and checks

The [runner](run.py) reads local Git blobs, validates the two Linux seeds
from `2e2fd1ef` and builds all three compiler versions. For each source
both seeds and both resulting compiler stages reproduced identical x64
and ARM64 images per target. x64 ran natively. ARM64 ran under QEMU
AArch64 11.1.4. The timed host was always Linux x64, so ARM64 times
measure cross-compilation. The `oil` control always builds the same
354,026-byte base source. Preflight checks ELF layout, runs the generated
programs against expected stdout and checks the compiler image against
the base stage. Every timed and counted build must reproduce its image.

Each collection uses the [original schedule and measurement loop](../guard-cost/run.py).
For each job, 64 different pairs of byte-checked executables balance
creation and first launch order. The timer covers a fresh process with
an empty environment through exit. Each first pair precedes two warmup
pairs and six steady pairs, three launches per side first. Counters use
one further build per copy after timing. No retries or exclusions.
The [checker](check.py) uses the [original estimators](../guard-cost/check.py).
It takes the median of paired percentages within each copy pair, then
the median and ranks 24 and 41 across copies. Intervals assume independent
pairs with a common median and apply per comparison.

CPU 8 on an AMD Ryzen AI Max+ 395 shared a core with CPU 24. The host
used Btrfs and the powersave governor, with no CPU isolation. One-minute
load rose from 3.74 to 10.81 across the collections. Absolute times
shifted between runs. These results cover default builds on this machine.

## Reproduce offline

Run from the repository root with Python 3.11+ and the pinned Git objects.
The offline checks need no compiler execution, emulator or performance events.

```sh
b=bench/agent/guard-followup
(cd "$b" && sha256sum -c SHA256SUMS)
python3 -B -m unittest bench.agent.guard-followup.test_followup bench.agent.guard-cost.test_cost
python3 -B -m bench.agent.guard-followup.check | diff -u "$b/results.md" -
```

Replay or collect on Linux x64 with `qemu-aarch64` on PATH or set
`QEMU_AARCH64` and any library path it needs. Choose an available CPU
and an executable scratch filesystem with at least 500 MiB free.
Omit `--counters` if `cc`, Linux performance headers or the five
user-mode events are unavailable.

```sh
python3 -B -m bench.agent.guard-followup.check --replay | diff -u "$b/results.md" -
d=$(mktemp -d)
python3 -B -m bench.agent.guard-followup.run reproduce --core 8 --counters "$d/reproduce.json"
python3 -B -m bench.agent.guard-followup.run fix --core 8 --counters "$d/raw.json"
python3 -B -m bench.agent.guard-followup.run net --core 8 --counters --shuffle 29138 "$d/net.json"
python3 -B -m bench.agent.guard-followup.run fix --core 8 --counters --shuffle 29138 "$d/repeat.json"
python3 -B -m bench.agent.guard-followup.check "$d/reproduce.json" "$d/raw.json" "$d/repeat.json" "$d/net.json"
```
