# Batching function rows in Oil source maps

The Linux x64 compiler wrote the 8,193-function map in **15 total writes
instead of 32,786**, counting the executable too. The median paired
reduction in mapped build time was **46.59%** on this input. Across all
five inputs the batched version finished sooner in 297 of 305 mapped
pairs. Every executable and map matched byte for byte.

Both compilers built the same sources from the [original study](README.md).
The change in `bootstrap/oil.oil` between `0f1aafc` and `2c5b6ac` is confined
to `write_map`. After writing the executable, the compiler now packs the
function addresses, source offsets, name lengths and names into the image
workspace and writes this table once. The other sections keep their own
writes.

## Mapped builds

The times are medians in milliseconds per complete build with
`--map image.map`. The percentage is the median of the within-pair
changes, followed by its 95% interval. Negative changes favor batching.
The write counts come from separate untimed builds.

| Source | Functions | Writes before → after | Build ms before → after | Paired change in % [95% interval] | Faster pairs |
|---|---:|---:|---:|---:|---:|
| `oil` | 290 | 1,174 → 15 | 6.516 → 6.423 | −2.94 [−3.52, −2.58] | 56/61 |
| `ojq` | 632 | 2,584 → 57 | 14.661 → 14.367 | −2.77 [−3.16, −2.38] | 59/61 |
| `many_functions` | 8,193 | 32,786 → 15 | 9.536 → 5.077 | −46.59 [−47.12, −45.99] | 61/61 |
| `fanout` | 2,049 | 8,210 → 15 | 6.360 → 5.209 | −17.87 [−18.27, −17.58] | 61/61 |
| `records` | 1,025 | 4,114 → 15 | 4.891 → 4.357 | −11.29 [−11.79, −10.62] | 60/61 |

For these explicit source lists, the original count was
`11 + 3 × files + 4 × functions`. The new count was `12 + 3 × files`.
`ojq` has 15 input files. Each other case has one. The 8,193-function
case produced a 165,381-byte executable and a 338,718-byte map in both
versions. The [counter method](writes.py) reads `syscw` and `wchar` from
`/proc/PID/io` after each child exits and before reaping it. The observed
byte counts had to equal the combined output sizes in every case.

## Plain builds

Both versions performed one write per build without `--map`. These
controls used the same inputs and shuffled rounds as the mapped builds.

| Source | Build ms before → after | Paired change in % [95% interval] |
|---|---:|---:|
| `oil` | 6.202 → 6.146 | −0.72 [−1.10, −0.19] |
| `ojq` | 13.528 → 13.445 | −0.63 [−0.94, −0.08] |
| `many_functions` | 4.784 → 4.711 | −1.77 [−2.42, −1.17] |
| `fanout` | 5.084 → 4.998 | −0.86 [−1.39, −0.43] |
| `records` | 4.186 → 4.167 | −0.23 [−0.69, +0.11] |

The plain control shifts show why the mapped timing change cannot be
attributed entirely to time in write syscalls. Code layout, copying and
host activity can affect the result. Even the sign of the plain `ojq`
median depended on which compiler ran first. The mapped medians favored
batching for both orders on all five inputs.

## Evidence and limits

- The [runner](batch.py) extracts Linux x64 compilers
  `0f1aafc06eec89a3790acc3c2d45fcbd580544be` and
  `2c5b6ac4e50ed1cd76e813bc1e1a4658f5ed70d0` from local Git history.
  Each must match its manifest and rebuild itself byte for byte. The
  [shared fixture setup](run.py) uses application sources from
  `1e0e2619b1093ef319f6d583dfc8a45e1d6bacad` and regenerates the three
  synthetic inputs. The original [input and output digests](raw.json)
  must match.
- All 20 combinations of compiler, input and mode passed before timing.
  The first executable per input ran a smoke test or matched the pinned
  `1e0e261` seed. The first map per input passed header and image
  fingerprint checks. All remaining outputs, including timed builds,
  were compared with those bytes.
- The [raw report](batch.json) retains two warmups and 61 measured rounds,
  with ten pairs per round and 1,220 measured builds. Seed 73547 shuffled
  the pairs and the order within each pair. The [timer](../../language/run.py)
  covers a fresh compiler process, input and output I/O, and exit. Reading,
  comparing and removing outputs happen outside the timer. There were no
  failed builds, retries or discarded measured samples.
- The [paired analysis](../regression/compare.py) computes
  `100 × (after − before) / before` within each round. The two-sided
  sign-test interval uses the 23rd and 39th ordered changes. Coverage
  assumes independent rounds with a common median, per comparison.
- This run used logical CPU 18 on a shared AMD Ryzen AI Max+ 395 with
  CPU 2 as its sibling. The one-minute system load average was about
  19 at the start. Scratch files were on tmpfs. The earlier study used
  Btrfs and a different compiler. Compare times within this run only.
  This measures Linux x64 compilation, with no inference about application
  runtime or other targets.

## Reproduce

Use Python 3.11+ at the repository root with local Git history containing
the pinned revisions in `run.py` and `batch.py`. The following commands
check the saved evidence and recompute the statistics without executing
the compilers.

```sh
python3 -B -m bench.agent.compiler-cost.batch
python3 -B -m unittest bench.agent.compiler-cost.test_batch
```

Replay and measurement require Linux x64, GNU `stat`, readable child
procfs I/O counters and an executable temporary filesystem. Use a tmpfs
directory and an available CPU. The example assumes `/tmp` is tmpfs.
Replay verifies all 20 outputs and write counts without timing another
study. Measurement creates a new report and refuses to overwrite one.

```sh
export TMPDIR=/tmp
python3 -B -m bench.agent.compiler-cost.batch --replay
d=$(mktemp -d)
python3 -B -m bench.agent.compiler-cost.batch --measure --core 18 "$d/measure.json"
python3 -B -m bench.agent.compiler-cost.batch --replay "$d/measure.json"
```
