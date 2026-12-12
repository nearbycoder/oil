# Compiler file copies and build timing

**The same compiler bytes can give opposite timing results against the
same baseline file.** In this experiment, the candidate copy with the most
L1 instruction-cache read misses went from slower to faster on both ofd
and ojq after we asked Linux to discard its cached file pages and warmed
the same path again. The executable bytes stayed fixed.

The [earlier recovery study](../recovery/#record-checking-at-b1a49514)
reported opposite signs on those jobs across two runs. Comparing just
the first 61 pairs of each run already shows the reversal. Their compiler
hashes, inputs, outputs and corresponding schedules match. The original
temporary files are gone. These experiments show one plausible explanation
of comparable magnitude. They cannot identify the cause of either earlier
run.

## What changed

The table follows the **highest-miss candidate in each screen**. Changes
are medians of 61 adjacent pairs against that collection's fixed baseline
file. Positive means longer build time. Only Linux x64 builds were measured.

| Collection and files | ofd initial → reload | ojq initial → reload | records initial → reload | ofd L1I read misses |
|---|---:|---:|---:|---:|
| [Original](results.md), bs-065 and cs-298 | +4.23% → −2.71% | +3.07% → −3.71% | −3.91% → −8.82% | 433,640 → 190,800 |
| [Repeat](repeat.md), bs-006 and cs-245 | +3.30% → −2.07% | +3.07% → −2.59% | −3.09% → −9.32% | 418,812 → 191,473 |

Both orders of execution showed the reversal in each row. Other files
behaved differently. For example, the original lowest-cycle candidate
stayed faster on ofd (−2.77% then −2.79%). The [original tables](results.md)
and [repeat tables](repeat.md) include every selected file, split by job,
pass and invocation order. The two collections are separate. The repeat
was the first full run of the packaged collector.

### Separate identical-file controls

For each collection, we took 112 byte-identical candidate copies and
ranked them by median user cycles on ofd. We applied the reload procedure
to ranks 1, 3, …, 111. The other 56 files remained untouched. The following
Pearson correlations compare each file's initial and subsequent medians
from nine and eleven builds. The assignment alternated by rank and was
deterministic.

| Collection | Group | User cycles | L1I read misses |
|---|---|---:|---:|
| Original | Untouched | 0.9541 | 0.9893 |
| Original | Reloaded | 0.0835 | 0.1060 |
| Repeat | Untouched | 0.9676 | 0.9998 |
| Repeat | Reloaded | 0.0933 | −0.0598 |

The untouched copies largely retained their individual differences.
Among the reloaded files the earlier counts had little predictive value.
Each collection also timed three pairs of identical files, matching the
lowest cycles to the highest, second lowest to second highest and third
lowest to third highest. Each pair contains one reloaded file. Two of
the three original pairs still had clear timing differences after reload.

## Replay and verification

From the repository root with Python 3.11 or later, the first two commands
run offline without compiler execution or performance counters.

```sh
python3 -B -m bench.agent.placement.check
python3 -B -m unittest bench.agent.placement.test_placement
```

The checker verifies both raw checksum manifests, all sample counts and
types, the selections from the full screens, both groups of 56 controls,
every retained pair's first side, and the generated Markdown tables.
It also checks the two recovery report hashes and matching schedule
prefixes. To print a table from the raw measurements, run

```sh
d=bench/agent/placement
python3 -B -m bench.agent.placement.check --data "$d/raw" | diff -u "$d/results.md" -
python3 -B -m bench.agent.placement.check --data "$d/repeat" | diff -u "$d/repeat.md" -
```

For a **build replay**, use a trusted Linux x64 checkout with Git, an
executable temporary filesystem and the following three commits available
locally. This executes only the two pinned compiler seeds. It checks their
manifest entries and hashes, reconstructs all inputs and verifies the six
output images. It takes no new performance samples for the report.

```sh
python3 -B -m bench.agent.placement.check --replay
```

| Role | Git commit | SHA-256 of `bootstrap/seeds/oil-linux-x64` |
|---|---|---|
| Baseline | `1462112ec78cf6fb10185046fe16157f439fb0ae` | `eca1b8a0edfebc0f0807bd2f4fc8ec1d98c2df4dd3fb122452b3475138698fd9` |
| Candidate | `b1a4951444b296f18ebd6a9e76b06e5aaf37b568` | `47003162a954d0f4b08f3f20f49f3d023d294c90ec19f3733bc5b23fc9586fdb` |

The ofd and ojq inputs come from
`1e0e2619b1093ef319f6d583dfc8a45e1d6bacad`. The [original compiler
runner](../compiler-cost/run.py) defines file order and generates records.
Input hashes cover source files joined in order with a newline.

| Job | Input SHA-256 | Linux x64 image SHA-256 |
|---|---|---|
| ofd | `a96092d9b1913b377c9ec455bb2c859390773e6842ecf3e012c332cf94cafffb` | `242a6e98f0e37d2f5630904305adcc9a73ca9dcdc3cd41530ef2a95c63f63636` |
| ojq | `98b898b6630fb736fc5e3054e77d883fdde16aadd4a30184628a7bc114bdf15f` | `db0fdcee7b9a2e61aa3298d6a27c239aa97e0a95a3d0517880557b6f25a40da9` |
| records | `66bc07a9c19b80af13de74170fb0ecd9985b9e52ba336a2906e8d56417399bd1` | `5f8fa9b3ec47d7e8d6c16636e7a7db6b23687fbef71372d8e1de0aa6e577e166` |

### Fresh collection

Only a fresh collection needs `cc`, Linux performance-event headers,
an available logical CPU and permission to count the five events in
[count.c](count.c) for the calling process's child. The helper rejects
unavailable or multiplexed counters. No system-wide cache or permission
changes are needed. If the machine lacks these events, use the replay
above. Set `CORE` to an allowed CPU and use a new output directory.

```sh
work=$(mktemp -d)
python3 -B -m bench.agent.placement.run --core "$CORE" "$work/samples"
python3 -B -m bench.agent.placement.check --data "$work/samples" > "$work/tables.md"
```

## Method and raw data

The [original data](raw/) and [repeat data](repeat/) use the same format.
The collector uses a single logical CPU. It checks every produced image
against its pinned hash, including counter builds. Separate builds supply
hardware counts and elapsed time.

1. For the controls described above, shuffle the 112 copies for 12
   preliminary ofd builds each using seed 29531. Measure nine rounds
   (`ca.json`), time the three selected pairs (`holdout2.json`), reload
   alternating ranks, measure eleven rounds (`cb.json`), then retime those
   same pairs (`retested.json`). Counter-round shuffles use seed 74132.
   The original controls had additional exploratory timing and counter
   runs before the nine rounds. The packaged repeat omits those.
2. Screen 672 new candidate files (`cs-measure.json`) and 168 baseline
   files (`bs-measure.json`). Make independent file copies in groups of
   24 and perform three shuffled ofd counter rounds per group. Start each
   compiler's random sequence at seed 164954.
3. Rank by median user cycles. Choose the baseline at rank 85 and
   candidates at ranks 1, 337 and 672. Also take the candidate with the
   largest median L1I read-miss count. Sort ties by ascending file number,
   then take the indicated position. Time every distinct selected
   candidate against the same baseline (`crossover.json`).
4. On each selected candidate file, call `fsync` and request
   `POSIX_FADV_DONTNEED` over the file. Warm each path with one ofd
   build. Repeat the timing schedule (`crossoverreload.json`) and collect
   21 separate ofd counter rounds on all selected files including the
   baseline (`reload_counters.json`).

Counter rows contain user cycles, retired instructions, L1 instruction-cache
read misses, L1 data-cache read misses and instruction TLB read misses, in
that order. Counter names refer to generic Linux events. Their hardware
mapping can vary by processor.

Timing files map `left right job/target` to rows of left nanoseconds, right
nanoseconds and which ran first (`before` for left, `after` for right).
Two discarded warmup rounds precede 61 retained rounds, shuffled using
seed 834211 for job and pair order. The [timer](../../language/run.py)
measures a fresh compiler process in an empty environment through exit.
Image validation follows. The [analysis](../regression/compare.py) takes
the median of 100 × (right − left) / left. Individual 95% sign intervals
use ranks 23 and 39. They assume independent pairs with a common median
and have no adjustment for multiple comparisons.

## Interpretation limits

We deliberately selected extremes after noticing between-run differences.
The screens used separate builds from the timing pairs. Selection bias
and regression toward the mean remain possible. These cases cannot
estimate how often a reversal occurs or establish a general compiler
speedup. All reload passes came second. The shared machine's workload
varied, and a brief emulation check overlapped the original initial pass.
CPU affinity does not isolate the core.

Cache advice is a request. Neither eviction nor physical page addresses
were directly observed. A replay checks compiler and report integrity.
It cannot recreate a particular page placement or verify historical
machine state. For a broader comparison, repeat with independent copies
of both compilers, randomize file creation and invocation orders separately,
and retain measurements by copy as well as by invocation.
