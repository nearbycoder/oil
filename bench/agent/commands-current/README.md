# Freestanding Linux x64 commands at 7dd04cad

Oil had lower median wall time than both peers on **11 of 11 workloads in
each run**. It finished sooner in **649 of 682** pairs against Blood and
**665 of 682** against native commands. All 44 individual paired 95%
intervals favored Oil. There were **no output mismatches, exclusions or
ties**. The [full tables](results.md) give both runs, all losses, paired
intervals and results by launch order.

| Run | Oil wins vs Blood | Oil wins vs native | One-minute system load at start and end |
|---|---:|---:|---:|
| [1](run-1.json) | 323 / 341 | 333 / 341 | 5.88 → 7.67 |
| [2](run-2.json) | 326 / 341 | 332 / 341 | 7.67 → 8.06 |

## Close calls and controls

- In run 2, apparent bytes had the smallest relative wall lead over Blood
  (12.0195 vs 12.4602 ms, 3.54%). Oil lost 6 of 31 rounds to GNU du on
  this task. The paired median against GNU du was −0.7815 ms with a 95%
  interval of [−1.1175, −0.5313]. The narrowest relative lead over a
  native tool was 6.28% for allocated KiB against GNU du in run 2.
- Both file listings lost 7 of 62 rounds to bfd. The closest interval to
  zero was for all files in run 1, [−0.8255, −0.1805] ms against bfd.
  The paired median favored Oil in both relative launch orders for every
  comparison. The orders were uneven. In run 2 sparse counting led rg by
  1.8396 ms when Oil launched earlier (9 rounds) and 3.0263 ms when
  it launched later (22 rounds).
- The [series audit](../../series.py) also found lower CPU time and peak
  RSS medians for Oil against both peers throughout. Four Oil executables
  were smaller than both peers. The exception was ojq at 365,356 bytes
  versus 30,800 for jq, excluding shared libraries.

**Absolute times moved substantially with identical binaries.** Below are
the three cases where the Oil median more than doubled, plus a steadier
JSON query. Values are wall medians in ms from run 1 → run 2.

| Task | Oil | Blood | Native |
|---|---:|---:|---:|
| Sparse count | 2.9113 → 6.9369 | 4.1476 → 8.5567 | 4.5108 → 10.0982 |
| List all files | 3.0952 → 6.2032 | 3.8225 → 6.8092 | 8.8251 → 12.1115 |
| Allocated KiB | 6.6110 → 14.2889 | 8.1873 → 16.1666 | 8.1147 → 15.2464 |
| JSON paths | 10.2176 → 10.2291 | 15.9211 → 15.8468 | 171.3617 → 172.8269 |

Both collections ran back to back on 12 December 2026 UTC on shared
logical CPU 9 of an AMD Ryzen AI Max+ 395 with 32 logical CPUs, the
powersave governor and executable tmpfs at `/tmp`. SMT sibling 25 remained
available to other work. Load readings cover the boundaries of the entire
benchmark including setup. They cannot establish contention on a particular
CPU. The two fresh builds used the same shuffle schedule and machine, so
cache state and scheduling may correlate the runs and rounds. These results
cover warm inputs on Linux x64 only. They cannot isolate a compiler change,
establish cold-cache costs or predict performance on ARM64.

## Identities and preflight

The [stock builder](../../freestanding.py) copied the seed and ordered
sources from `7dd04cad7318c5789fb9fa8763a666827aab6c29` separately for each
run. It verified the Linux x64 seed against [SHA256SUMS](../../../bootstrap/SHA256SUMS),
rebuilt it byte for byte from [oil.oil](../../../bootstrap/oil.oil),
built the five tools and checked all six Linux ELF images.

| File | SHA-256 |
|---|---|
| oil-linux-x64, seed and rebuild (277,601 bytes) | `3b4fd45c4412cdeadc54c8695063f0b3d3ccc6ab52deddc7697a516ae3cb88bd` |
| oil.oil | `4ec9110103c8249566a40b2f14c1ea1ba134551013723219bad8af8d53b6cfe8` |
| ogrep | `c0c6e21f16438ab7fbafd2d96118adaf31b9c91d5693a0c5277508de8b1e4e6b` |
| ofd | `69824fdebbaf0bc0f7b2072b9b28006996b139fdaa1f8fdc65c1785ddd21cb25` |
| odu | `388490eeff726b9ebdc14c609d69ff4b722a5ec7105e1b45529aad584cedaa91` |
| ojq | `b6b97fbf95c7392c7187476aa9281630ecc220a6d51650e9c689b526dbb8260f` |
| oawk | `1e7e6cba721cf7d7cbcf6541e836013fd9b49802215ca9faa5fde8264cca6d47` |
| bgrep 0.1.7 | `e1aa45f3da3e555dc3f527d966c91f3a3d182172fea065641beec6cd7240e8a7` |
| bfd 0.1.2 | `0ee3bdedaef794642d69afd244cf4ba4f55e15acea6372eda062b005024899ac` |
| bdu 0.1.1 | `f5383541aa159d9108b5f64696f900368fd0b46a7a820a63020d325e7bfcce5d` |
| bjq 0.1.1 | `c279b1f2eb2fafff4c01835baa740ce9acfe88e539b4b8082105b6d6f5ad70a2` |
| bawk 0.1.1 | `35e31cca4edb795b48c98275f274681673013db97c426f2593e52c6bea98beeb` |

The [local wrapper](collect.py) replaces only the download step. Before
use it checks both archived report hashes, checks that their identities
agree and verifies all five local executable sizes, hashes and version
pins. It stages those same bytes. The [release manifest](../../blood-linux-x86_64.json)
hashes compressed archives. The executable hashes above come from
[archive 1](../../results/history/freestanding-arrays-1.json) and
[archive 2](../../results/history/freestanding-arrays-2.json).

Both new records retain full hashes of all inputs on stdin, compiler and
program sources, outputs, timer and executables including rg 16.0.0,
fd 10.5.0, GNU du 9.12, jq 1.8.2 and GNU awk 5.4.1. Input and output
identities, arguments and all ten peer executables match both archives.
Of the five Oil tools, only ofd changed from the archived images. Those
runs used CPU 6 and a different compiler. Their timings are outside the
paired comparison.

The [suite](../../run.py) generated five regular input files and a tree of
128 × 128 files per run. Inside a read-only Bubblewrap sandbox, each
workload required zero exit and exact stdout from all three programs
before timing. Only file listings were sorted, retaining duplicates and
line endings. Independent metadata walks checked the allocated size before
and after that workload. All 66 preflights passed.

Each task discarded two warmups per tool and retained 31 shuffled rounds
of all three fresh processes. The [meter](../../meter.c) times fork through
exit with stdout redirected to `/dev/null` and requires successful exit.
Each record includes all 1,023 measured wall, CPU and peak RSS triples.
The [verifier](verify.py) reconstructs relative order from the suite's
fixed seed 42, including warmup shuffles. It uses the [sign-test interval](../../gaps.py)
for the median of within-round Oil minus peer differences, sorted ranks
10 and 22 of 31. The separate timing medians can give a different gap.
Intervals assume independent rounds with a common median. They have no
multiple-comparison adjustment. The order splits are descriptive.

## Verify and reproduce offline

Run from the repository root with Python 3.11+. The data audit and tests
need no benchmark executables. The two standard `--check` calls require
Linux x64, executable scratch space and the measured bootstrap tree. They
rebuild the Oil images offline. Saved samples cannot authenticate elapsed
times or replay the original scheduling.

```sh
set -eu
d=bench/agent/commands-current
(cd "$d" && sha256sum -c SHA256SUMS)
python3 -B -m unittest bench.agent.commands-current.test_verify
python3 -B -m bench.agent.commands-current.verify | diff -u "$d/results.md" -
python3 -B bench/series.py "$d/run-1.json" "$d/run-2.json"
python3 -B bench/freestanding.py --check "$d/run-1.json"
python3 -B bench/freestanding.py --check "$d/run-2.json"
```

For a fresh pair, set `BLOOD_DIR` to the directory of five local binaries.
Use the same host setup, CPU 9, Clang, Bubblewrap, GNU stat and the native
executables above on PATH. The audit checks this host profile and the exact
peer images. A different build of the same tool version can fail that check.
Use a fresh output directory and run sequentially.

```sh
set -eu
export TMPDIR=/tmp
out=$(mktemp -d)
for n in 1 2; do
  python3 -B -m bench.agent.commands-current.collect --blood-dir "$BLOOD_DIR" "$out/run-$n.json"
done
python3 -B -m bench.agent.commands-current.verify --directory "$out"
```
