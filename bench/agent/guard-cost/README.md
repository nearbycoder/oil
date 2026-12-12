# One callback and forward calls slowed a mixed Oil build

The Linux x64 compiler at `2e2fd1ef` took **8–9% longer** than `480db0b7`
to build the 18-file `mixed` project. It was slower on 254 of 256 matched
file pairs at first launch and all 256 at steady state across both runs
and output targets. Only this project cleared the [5% regression
threshold](../regression/). Both compilers reproduced both new Linux
seeds exactly from the same 349,225-byte compiler source.

Median paired increases for `mixed`, in percent with 95% intervals, follow.
The [full results](results.md) include every control, absolute costs,
both launch orders, both file creation orders and separate hardware counts.

| Output | Run | First launch | Steady state | Steady extra time |
|---|---:|---:|---:|---:|
| x64 | [29137](raw.json) | 8.24 [7.91, 8.81] | 8.16 [7.89, 8.24] | 464 µs |
| x64 | [29138](repeat.json) | 8.20 [7.86, 8.59] | 8.09 [7.84, 8.42] | 483 µs |
| ARM64 | 29137 | 8.78 [8.01, 9.08] | 8.45 [8.23, 8.64] | 472 µs |
| ARM64 | 29138 | 8.36 [8.00, 8.90] | 8.56 [8.23, 8.73] | 487 µs |

## Where the extra work appeared

The [generator](run.py) extends the [constant study](../const-cost/)'s
guarded enum routes with one callback. A shared file defines types and
helpers. Then `main` calls `apply(inc,41)` once and calls 768 later routes
in 16 files. Each route combines an option, a generic record update and
a guarded division. There are 162,477 source bytes. Two controls narrow
the problem to dependency ordering with callbacks.

- `direct` keeps the forward calls but replaces the callback parameter
  with a direct call to `inc`. Steady builds were 0.43–0.68% faster.
- `ordered` moves only the entry file to the end of the argument list.
  It retains the callback and emits exactly the `mixed` image. Steady
  builds were 0.44–1.03% faster.
- For `oil`, steady changes ranged from −0.41% to −0.01%. First-launch
  signs changed between collections for both targets.

An x64 `mixed` build retired about 7.31 million extra user instructions
in both runs, even as L1 instruction-cache read misses fell. A separate
[probe](step.py) built the compilers immediately before and after the
callback scope fix (`65061691` → `21636497`) with the old seed. Both
reproduced themselves. Across [eight pairs per x64 job](step.json),
that step added about 7,247,144 instructions on `mixed`, 4,609 on
`direct`, zero on `ordered` and 16,598 on `oil` (paired medians).
This isolates an instruction increase, without assigning elapsed time
to one function. In [oil.oil](../../../bootstrap/oil.oil),
`order_functions` calls `index_callbacks` if a callback header exists.
It runs `mark_callback_edges` over every remaining body, including all
768 routes here. A useful next test is skipping scope tracking in bodies
with no possible callback arguments while preserving shadowing checks.

## Tiny programs and order effects

The 41-byte `tiny` program prints 42. Its first-launch x64 change in
run 29137 was −8.82% with the baseline first and +8.44% with the new
compiler first. All four first-launch intervals included both zero and
+5%. All steady intervals included zero. The 742-byte `small` project
has one callback and two forward routes. Its steady increases of
1.16–1.47% (3.5–5.0 µs) also changed sign by launch order. For `mixed`
the steady increase exceeded 7.8% in either launch order in both runs.

## Collection and interpretation

Each run shuffled 12 jobs within each of 64 blocks on Linux x64, AMD
Ryzen AI Max+ 395, Btrfs, powersave governor. The parent and children
were pinned to CPU 8, sharing a core with CPU 24. No CPU was isolated
by the OS. One-minute load went from 3.99 to 4.76 to 10.26. Frequency
and other work varied. ARM64 rows time x64 cross-compilation only.

Each job in each block used two freshly written, byte-checked executable
files with distinct inodes, all kept until collection ended. This addresses
[copy variation](../placement/) without selecting fast or slow copies.
Per job, 16 pairs used each combination of write order and first launch
order. First means the first execution of each copy. Files had just been
written and read, inputs had passed preflight and caches were left alone.
There is no cold-disk measurement. Two further warmup pairs preceded six
steady pairs, three each way in shuffled order. No retries or exclusions.

The [timer](../../language/run.py) measures a fresh process with an empty
environment running `build FILES... -o image --target TARGET` through
exit. Both sides receive identical ordered paths and bytes. Outside the
timer, preflight checked ELF layout, seed identities and generated program
output (native x64 or QEMU AArch64 11.1.4). Every subsequent image had
to match byte for byte. After timing, [count.c](../placement/count.c)
measured another build per copy. Hardware event mappings vary by CPU.

Each raw row records block, job, first file written, first side of each
pair, first side for counters, A and B times in ns, then A and B counts
(cycles, instructions, L1I, L1D and instruction TLB read misses). A is
the old compiler. For each copy pair the [checker](check.py) takes
separate medians of B − A and 100 × (B − A) / A within the phase or
order split. The 64 copy estimates give the median and [sign-test
limits](../regression/compare.py) at ranks 24 and 41. The unrounded
lower percentage limit must exceed 5% to flag a regression. Intervals
assume independent copy pairs with a common median, apply per comparison
and have no multiplicity adjustment. The shared host and order effects
limit that assumption. These default builds cover shared accepted syntax.

## Reproduce offline

Use Python 3.11+ at the repository root with the pinned Git history.
These checks need no emulator, compiler execution or performance events.

```sh
b=bench/agent/guard-cost
(cd "$b" && sha256sum -c SHA256SUMS)
python3 -B -m unittest bench.agent.guard-cost.test_cost bench.agent.regression.test_compare
python3 -B -m bench.agent.guard-cost.check --markdown | diff -u "$b/results.md" -
```

For replay or new data use Linux x64 with `qemu-aarch64` on PATH or
set `QEMU_AARCH64` and any library path it needs. Choose an available
CPU and an executable scratch filesystem with about 400 MiB free.
The counter pass and step probe require `cc`, Linux performance headers
and access to the five user-mode events. Omit `--counters` and skip
the step probe on hosts without these events.

```sh
python3 -B -m bench.agent.guard-cost.check --replay --markdown | diff -u "$b/results.md" -
d=$(mktemp -d)
python3 -B -m bench.agent.guard-cost.run --core 8 --counters "$d/raw.json"
python3 -B -m bench.agent.guard-cost.run --core 8 --counters --shuffle 29138 "$d/repeat.json"
python3 -B -m bench.agent.guard-cost.check --markdown "$d/raw.json" "$d/repeat.json"
python3 -B -m bench.agent.guard-cost.step --core 8 "$d/step.json"
```
