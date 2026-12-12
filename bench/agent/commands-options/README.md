# Same commands, different filters on Linux x64

The compiler rebuilt from `6166a08f` produced **the same five Oil executables**
as [both earlier runs](../commands-current/). The ten Blood and system
executables also matched by size and SHA-256. These measurements cannot
attribute any runtime difference to the compiler refresh.

**Sparse counting favored Oil in all 72 rounds against each peer.**
Directory walks were less consistent. On two additional inputs, changing
an expression while keeping the expected output fixed changed which
command finished first. The [full tables](results.md) give every wall
median, paired interval, loss and launch-order split.

## Repeating five workloads

The [original suite](../../run.py) generated 500,000 lines with matches
every 17th line and a tree of 128 directories with 128 files each.
We repeated the sparse count, both listings and both disk usage totals.
All ten paired intervals favored Oil in [run 1](run-1.json). Six did
in [run 2](run-2.json). The other four included zero.

| Run 2 comparison | Oil wins / 36 | Oil minus peer in ms, paired median [95% interval] |
|---|---:|---:|
| Rust files vs bfd | 21 | −0.8366 [−1.6536, +0.2617] |
| Allocated KiB vs GNU du | 22 | −0.2293 [−1.6746, +1.1039] |
| Apparent bytes vs bdu | 22 | −1.1957 [−2.1725, +1.2524] |
| Apparent bytes vs GNU du | 20 | −0.7811 [−1.6662, +0.8430] |

The apparent-byte comparison illustrates why pairing matters. In run 2,
odu's separate median exceeded both peers' medians, yet it won more
than half the rounds against each. When launched before GNU du its
median gap was +1.2696 ms. When launched later it was −1.7876 ms.
Both file listings showed this reversal against bfd in **both** runs.
Oil's median for listing all files moved from 4.9729 to 2.9025 ms.
Neither absolute timing nor a single order is a stable guide here.

## Two pairs of expressions

These four cases extend the comparison to every tool family. The table
shows separate wall medians in ms, run 1 then run 2.

| Case | Oil | Blood | Native |
|---|---:|---:|---:|
| Read JSON `.ok` | 1.286 / 1.233 | 2.247 / 2.094 | 19.581 / 18.616 |
| Compare JSON `.status == 200` | 29.580 / 27.924 | 7.550 / 7.039 | 21.336 / 20.029 |
| Filter CSV on `$3 >= 95` | 2.360 / 2.205 | 1.851 / 1.756 | 6.896 / 6.440 |
| Filter CSV on `$3+0 >= 95` | 36.248 / 34.329 | 3.388 / 3.119 | 7.137 / 6.762 |

* On the first 16,384 JSON events, `ok` is true exactly when `status`
  is 200. Both `-r` queries print the same 87,381 bytes. Reading the
  flag favored ojq against both peers. Computing it lost 72 of 72
  rounds to bjq and 71 to jq. This extends the earlier
  [JSON comparisons](../../updates/ojq-compare/).
* On the first 65,536 CSV records, column 3 contains integers from 0
  through 99. Both [AWK filters](../awk-field-followup/) use `-F,`
  and `{ print $2, $1 }`. Both print the same 3,278 rows. The simple
  filter beat GNU awk in all 72 rounds and bawk in three. Adding zero
  takes oawk through general expression evaluation. It lost every
  round to both peers. The paired median cost over bawk was 32.89 ms
  and 31.20 ms in the two runs.

The equivalences hold on these inputs only. The cases deliberately
probe reported weak spots. They do not estimate a general win rate.

## Builds and checks

The [collector](collect.py) reads local Git objects at
`6166a08fd23994547b13de7877473336bab8afb8` with lazy fetching disabled.
Each run uses new private copies of the compiler, ordered sources,
executables and fixtures. The manifest-checked seed predates the source.

| Input or output | Bytes | SHA-256 |
|---|---:|---|
| Linux x64 seed | 299,273 | `4672fc1eb433c8072e0254b39e35a83672d85213aa9772fa1fe4e40d3177dd1e` |
| Compiler source | 426,040 | `bb66cf4da127764b0457499be367103b5c4317c1236b171beeeef01e6fc54a3e` |
| First stage and self-rebuild | 304,277 | `8254599664471157373f5c582e0e263932205b7bc03b91d4e0abd83e3f99e65a` |

The first stage rebuilt itself byte for byte. The rebuild compiled
the commands. Each build required a successful `check --json --all`,
the expected image size and a valid Linux x64 ELF layout. Builds used
the archive's default flags. A separate check with `--must-use` and
`--strict-borrows` reported discarded results in ogrep and odu.

Both archived reports are pinned by digest. The collector checks every
staged image and the compiled [meter](../../meter.c) against both before
timing. Blood versions come from the pinned releases, with executable
digests from the archives. The only extra arguments are bdu's `-j 1`.
The records include exact argument arrays, source order, file and tree
identities, versions and output hashes. Independent walks checked block
allocation before and after timing.

The [driver](inside.py) ran in a read-only Bubblewrap namespace.
Every command had to exit zero with empty stderr and exact expected
stdout before and after each run. Only listings were sorted, preserving
duplicates and LF terminators. All 108 checks passed. As in the archive,
timed stdout went to `/dev/null`. The meter requires successful exit and
the driver rejects extra stderr. Elapsed time covers fork through wait.

## Order and uncertainty

[Run 1](run-1.json) used seed 73547 and [run 2](run-2.json) used 868660.
Each trial records the task, launch order (`O` Oil, `B` Blood, `N` native)
and three measurements in that order. Each measurement holds wall and
CPU nanoseconds and peak RSS in KiB. After two warmup rounds, each
six-round block used every permutation once per task. Task order was
shuffled within each round. All 1,944 measured launches are included.

The [verifier](verify.py) takes sorted ranks 12 and 25 of 36 within-round
wall differences for individual 95% sign intervals. These assume
independent rounds with a common median and have no adjustment across
comparisons. Each block estimate averages the two relative-order medians
within that block. The range of six estimates shows sensitivity to when
and in which order the commands ran.

Both runs used warm tmpfs on shared CPU 9 of a 32-thread AMD Ryzen AI
Max+ 395 with the powersave governor. Other work could use CPU 9 and
its SMT sibling 25. One-minute system load ranged from 13.07 to 13.90
in run 1 and 11.70 to 12.74 in run 2. System load cannot identify
contention on a particular core. Scheduling, frequency and cache state
can correlate rounds and runs. The results cover this host and these
warm inputs only.

## Verify offline

From the repository root with Python 3.11+ and Bash, regenerate the
tables without executing any benchmark binaries.

```bash
set -euo pipefail
d=bench/agent/commands-options
m=bench.agent.commands-options
(cd "$d" && sha256sum -c SHA256SUMS)
python3 -B -m unittest "$m.test_verify"
python3 -B -m "$m.verify" | diff -u "$d/results.md" -
```

To replay the builds and output checks, set `BLOOD_DIR` to the directory
with the five local executables. Use the pinned local Git history, CPU 9,
executable tmpfs, Clang, Bubblewrap, GNU stat and the archived versions
of rg, fd, du, jq and awk on PATH. The exact rg image matters, even among
builds of the same version. Replay cannot authenticate past timings.

```bash
export TMPDIR=/tmp
python3 -B -m "$m.verify" --replay "$BLOOD_DIR" | diff -u "$d/results.md" -
```

To collect a fresh pair on the same host profile, run sequentially.

```bash
out=$(mktemp -d)
for n in 1 2; do
  python3 -B -m "$m.collect" --run "$n" --blood-dir "$BLOOD_DIR" "$out/run-$n.json"
done
python3 -B -m "$m.verify" --directory "$out"
```
