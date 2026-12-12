# Forward function ordering

This local experiment compares `d511d75` with `98526a7`. The temporary
index recognizes a plain `fn` and identifier from packed tokens, falling
back to the parser for exports and malformed headers. It skips empty
buckets and reuses the old head when linking each name. DFS checks call
context only for identifiers whose first byte occurs among pending names.
Parentheses still update the same stack across descents. Keyword tests
first check the initial byte. Descriptor layout, traversal order, workspace
limits and the direct compilation path are unchanged. Provisional compilers
grew by 436 bytes on x64 and 444 bytes on ARM64.

## Measurements

The [confirmation run](compiler.json) used the [paired runner](../sprint01/run.py)
on CPU 12, an AMD Ryzen AI Max+ 395 running Linux x64. Each workload has
two source orders and two Linux output targets. All timed processes ran
on x64. The runner randomized adjacent compiler pairs using seed 73547.
Each of 2 warmup and 61 recorded rounds included 32 builds. It compared
each image to the first for that exact program, order and target, then
checked execution of the first image per case outside the timer. ARM64
images ran under QEMU.

Each arrow shows baseline → candidate medians in ms. The penalty is
the ratio of callers-first to callees-first medians minus one. Within
each round, subtract the direct time from the forward time for each
compiler, then subtract the baseline gap from the candidate gap.
The final column shows the median of these changes in ms with the
[95% sign-test interval](../gaps.py). Negative values favor the change.

| Workload | Output | Callees first | Callers first | Penalty | Paired change in gap (ms) |
|---|---|---:|---:|---:|---:|
| Many functions | x64 | 7.963 → 7.988 | 8.649 → 8.501 | 8.62% → 6.42% | -0.153 [-0.161, -0.139] |
| Many functions | ARM64 | 7.853 → 7.875 | 8.552 → 8.408 | 8.90% → 6.78% | -0.177 [-0.193, -0.160] |
| Fanout | x64 | 7.472 → 7.507 | 7.913 → 7.851 | 5.89% → 4.57% | -0.103 [-0.121, -0.085] |
| Fanout | ARM64 | 7.344 → 7.380 | 7.795 → 7.729 | 6.13% → 4.74% | -0.103 [-0.115, -0.079] |
| Deep chain | x64 | 6.436 → 6.434 | 6.841 → 6.724 | 6.30% → 4.50% | -0.118 [-0.133, -0.099] |
| Deep chain | ARM64 | 6.376 → 6.359 | 6.788 → 6.655 | 6.46% → 4.65% | -0.110 [-0.123, -0.085] |
| Repeated files | x64 | 6.503 → 6.534 | 6.808 → 6.756 | 4.69% → 3.40% | -0.073 [-0.099, -0.045] |
| Repeated files | ARM64 | 6.355 → 6.383 | 6.643 → 6.603 | 4.54% → 3.44% | -0.067 [-0.085, -0.045] |

Callers-first medians fell **0.61% to 1.96%** in the confirmation run and
**0.64% to 1.91%** in the [repeat](repeat.json). In each run all eight
paired forward-time intervals and all eight gap intervals were below zero.
The repeat's paired gap changes ranged from −0.147 to −0.060 ms.

**Direct-order costs matter.** Many functions, fanout and repeated files
had higher direct medians on both targets in both runs, by up to 0.94%.
Their paired increases ranged from 0.016 to 0.037 ms in the confirmation.
Five of those six increases also had positive intervals in the repeat.
Many functions on ARM64 was inconclusive there. Deep chain on ARM64
was faster in both runs, while x64 was inconclusive in the first and
faster in the repeat. Direct builds skip the graph. Compiler layout and
host load may affect these results. A smaller gap alone would overstate
the forward speedup when direct builds slow down.

The machine was shared, with large load swings. The intervals describe
individual comparisons, with no correction for multiple tests. Rounds
can be correlated. These measurements apply to the four generated
workloads under warm caches. Neither the speedup nor the direct cost is
established for an integrated compiler or a native ARM64 host.

## Exploratory trials

[All pilot timings](pilots.json) include two leading warmups, then 15,
31 or 61 rounds per array. Each trial used the matching prefix of the
confirmation schedule, with identical input and output hashes. None are
pooled with the two runs above. The variants below were compared with
the baseline individually, so differences between pilots cannot isolate
the contribution of each change.

- `index` used packed header checks, empty-bucket bypass, inlined
  descriptor arithmetic and a length guard for `needs`. Both direct
  many-functions controls slowed. `dfs` alone split off the parenthesis
  checks and gated keyword comparisons. Five of its eight gap intervals
  included zero.
- `both` combined them. `short` added word comparisons for short names,
  `scan` introduced an inner scan with a shared cursor, and `scan_short`
  combined those two experiments. Their extra machinery showed no clear
  advantage over the simpler combined version.
- `lean` restored several parser helpers and had two inconclusive gap
  changes. `simple` shared one helper for names and parentheses. Each
  slowed both direct many-functions controls.
- `inside` gated dependency lookup and handled parentheses separately
  in DFS. Its longer trial `inside_61` slowed both direct many-functions
  controls. `polish` passed the bucket head to lookup, `fast` also
  filtered chain heads by length and `clean` tried a word load for
  `fn` instead. All three had direct losses. During a load spike every
  `fast` gap interval included zero.
- `reuse` kept the original descriptor and token helpers. The retained
  `narrow` version also kept the original brace scan and cached the
  bucket head for linking. Its 31-round repeated-files x64 gap was
  inconclusive. `narrow_61` had eight smaller gaps and no clear direct
  losses. The direct losses in the subsequent runs above limit that
  finding.

## Reproduction

Run from the repository root on Linux x64 with Python 3.11+, Bash, GNU
coreutils, Git history for both revisions, an executable temporary
filesystem and `qemu-aarch64` on PATH or in `QEMU_AARCH64`. Change
`--core` if CPU 12 is unavailable.

```sh
d=$(mktemp -d)
bench/order-followup/rebuild.sh "$d/images" 98526a75b5c84aa8043f805358b283e151efd7dd
for run in compiler repeat; do
    python3 -B -m bench.sprint01.run compiler \
        "$d/images/"{before,after}/seeds/oil-linux-x64 --core 12 --runs 61 > "$d/$run.json"
done
```

Omit the revision for the working source. The [rebuild script](rebuild.sh)
checks the baseline manifest and rebuilds both Linux compilers using
the baseline x64 seed. Both candidate hosts must reproduce each target
byte-for-byte, with the ARM64 compiler running under QEMU. It runs the
existing forward, descriptor and capacity suites plus [differential
checks](check.py) of images, JSON and text diagnostics, including malformed
headers, nested handlers, a model boundary and the token limit. All
compiler images stay under the new output directory.

## Integrated compiler

The [integrated run](integrated.json) compares the Linux x64 seed from
`d511d75` to [`e305475`](https://github.com/nearbycoder/oil/tree/e3054759d8b0ba52b401adb38fde8b24b86e8359),
including generic results, record variants, loop exits, recovery and the
forward index. The before and after images for every workload matched.
Across 41 recorded pairs per case, median build time fell by 1.80% to
3.22% with callers first and by 0.47% to 1.18% with callees first. The
paired 95% interval included zero on the direct many-functions build
targeting ARM64. All other intervals were below zero.

This is a separate run on CPU 8 of the same shared Linux machine. The
integrated compiler includes changes beyond the indexing patch. The
earlier direct-order regressions remain relevant when evaluating that
patch alone. The measurements describe building code on x64, including
the builds that emit ARM64 binaries.

To repeat from the repository root with QEMU available, run

```sh
d=$(mktemp -d)
for rev in d511d75 e305475; do
    git show "$rev:bootstrap/seeds/oil-linux-x64" > "$d/$rev"
    chmod +x "$d/$rev"
done
python3 -B -m bench.sprint01.run compiler "$d/d511d75" "$d/e305475" --core 8 --runs 41 > "$d/integrated.json"
```
