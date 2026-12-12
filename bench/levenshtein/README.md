# Levenshtein in Oil

The two reports answer different questions. Each participant processes the
same input as Oil within its own report. Times are medians in milliseconds.
Lower is faster.

| Local run | Input | Work per observation | Required result | Timed region |
| --- | --- | --- | --- | --- |
| [Process](results.json) | 88 words | 7,656 ordered pairs | 7,656 comparisons and minimum distance 7 | Start the executable, process arguments, compute, print and exit |
| [Kernel](modern.json) | 72 words | 2,556 unique pairs | Sum of distances 554,324 | Build the list of distances in memory |

The process run had Oil at 478.28 ms and Zig at 577.89 ms. In the kernel run
Rust measured 48.96 ms and Oil 49.23 ms. Their individual samples overlap.
Neither order establishes a general language ranking. These timings describe
specific programs, algorithms, options and runtime versions on a shared
Linux x64 host. Other activity and CPU clock changes can affect small gaps.

## Choosing the workload

Both inputs come from [bddicken/languages at 48fce55](https://github.com/bddicken/languages/tree/48fce55eef1aab3d88cbc969ae0824d6fca31fcc/levenshtein).
The legacy workflow covers the Go, Node, Deno, Bun, compiled Bun and Python
programs that appear together in the reference graphic. The graphic supplies
no verifiable input hash, source revision, build flags, machine or samples.
We cannot establish which exact test produced it. No timing from it enters
these files.

Blood's [release feed](https://blood-lang.org/changelog.json) and
[public index](https://blood-lang.org/llms.txt) listed five application tools
when checked. We found no verifiable Blood compiler or runnable Levenshtein
artifact there. Blood is listed under `excluded` and has no measurement.
The legacy report also identifies missing runtimes and the macOS Foundation
dependency of the Objective-C build.

### Process run

The [legacy runner](https://github.com/bddicken/languages/blob/48fce55eef1aab3d88cbc969ae0824d6fca31fcc/run-legacy.sh)
passes the whitespace-separated words of
[input.txt](https://github.com/bddicken/languages/blob/48fce55eef1aab3d88cbc969ae0824d6fca31fcc/levenshtein/input.txt)
as individual arguments. Each implementation evaluates both directions for
every pair of distinct indices, or 455,965,030 logical matrix cells in all.
The [upstream check](https://github.com/bddicken/languages/blob/48fce55eef1aab3d88cbc969ae0824d6fca31fcc/levenshtein/check.sh)
checks a count and a minimum. A matching minimum alone cannot prove that
each pair was evaluated correctly.

We used the upstream legacy programs and compile options. A Python parent
launches them directly and measures process wall time with
`perf_counter_ns`, including piped output. The upstream launcher uses
Hyperfine. Our harness also tests three unrelated words before timing.
It requires the exact two output lines and a successful exit for both
warmups and three recorded processes per participant.

### Kernel run

The [current specification](https://github.com/bddicken/languages/blob/48fce55eef1aab3d88cbc969ae0824d6fca31fcc/levenshtein/README.md)
uses [levenshtein-words.txt](https://github.com/bddicken/languages/blob/48fce55eef1aab3d88cbc969ae0824d6fca31fcc/levenshtein/levenshtein-words.txt)
and [checks the sum](https://github.com/bddicken/languages/blob/48fce55eef1aab3d88cbc969ae0824d6fca31fcc/levenshtein/check-output.sh).
Each pair with `i < j` contributes once, or 44,238,515 logical matrix
cells. All drivers read the file before timing and sum the returned list
afterwards.

* C, C++, Rust and Zig run the upstream in-process programs. A 1 ms duration
  and 0 ms internal warmup force one complete operation on this machine.
  The harness rejects a CSV row with any other sample count.
* The upstream Go and JavaScript entries only have legacy drivers. During
  preparation [study.py](study.py) retains the distance functions and swaps
  in the list drivers [kernel.go.inc](kernel.go.inc) and
  [kernel.js.inc](kernel.js.inc) in a temporary directory. Node, Deno and
  Bun run the same JavaScript. All report a sum and elapsed nanoseconds.
* Oil's [freestanding program](oil/main.oil) measures its own list construction
  with a monotonic clock. It reports the same two fields as the adapters.

The harness starts a fresh process per observation, discards one complete
warmup and retains seven kernel samples. A fresh JavaScript runtime can
include compilation work during the measured loop. This is a short
single-operation protocol. The [upstream default](https://github.com/bddicken/languages/blob/48fce55eef1aab3d88cbc969ae0824d6fca31fcc/run.sh)
uses longer in-process warmup and measurement periods.

## What differs in Oil

All programs use the Wagner–Fischer recurrence. The supplied programs use
scalar row buffers. Oil packs six 10-bit values into a 64-bit integer and
computes along anti-diagonals in two alternating bands. It uses scalar rows
for short columns and lengths outside the packed range. Each call sizes and
initializes its temporary data in Oil's reserved workspace. This avoids
per-pair heap allocation and differs from the upstream preference against
preallocated storage. Both the packed arithmetic and the storage strategy
affect these measurements. The results do not isolate compiler performance.

For stronger correctness evidence, [the independent Oil test](oil/oracle.py)
can check all 10,212 individual distances against a separate bit-vector
implementation outside the timer.

## Reproduce

Use Linux x64, Python 3.12 or newer, Git, the checked-in Oil seed, and the
runtimes you want to measure. The JSON rows record the executable or script
hash, versions, build commands, all samples and aggregate values. The Oil
row also records the source and seed hashes. The source and compiler used
for these reports are available at Oil commit `8449fe7`. Use `fd0df15` for
the complete study as initially published.

A separate one-observation replay from a new build directory passed every
output check. Oil produced the same executable hash in both studies. Go and
Zig artifacts differed between builds, as did the Rust kernel executable.
The recorded hashes identify the artifacts actually timed. Matching source
and options do not guarantee byte-identical artifacts for every toolchain.

We used GCC and G++ 16, Rust 1.96.1 with the included Cargo lockfile,
Zig 0.13.0, Go 1.27.1, Node 26.11.1, Deno 2.9.9, Bun 1.4.2, LuaJIT 2.1 and
CPython 3.12.16. Zig 0.14.1 rejected the upstream argument types. The
working 0.13.0 toolchain came from the `ziglang==0.13.0` wheel and Deno
from `@deno/linux-x64-glibc@2.9.9`. Put their binary directories on PATH.
The first build needs GitHub and Cargo registry access unless the source and
crates are already cached. Rust dependencies belong to the comparison program.
The Oil binary uses the checked seed and Oil source alone.

Run from the Oil repository root. Replace 19 with an available CPU when
necessary. The harness pins each process to one logical CPU and runs
participants sequentially. The recorded runs used core 19 on an AMD Ryzen
AI Max+ 395 and `GOMAXPROCS=2`. This was CPU affinity, without exclusive CPU
reservation or a fixed clock.

```sh
export GOMAXPROCS=2
python3 bench/levenshtein/study.py --core 19 > legacy-local.json
python3 bench/levenshtein/study.py --core 19 --suite modern > kernel-local.json
python3 bench/levenshtein/study.py --check legacy-local.json
python3 bench/levenshtein/study.py --check kernel-local.json
python3 -m unittest bench.levenshtein.test_study
```

Pass `--source /path/to/languages` for a local Git repository containing
the pinned commit. Only its committed objects are read. The runner verifies
each input SHA-256 before invoking participants. Unavailable tools appear
in the exclusions. Build failures, invalid outputs and timeouts stop
publication. A full CPython process run takes several minutes.

The offline check verifies the recorded scope, compiler and source hashes,
participant list, recipes, sample counts and recomputed statistics. It
cannot authenticate timings. For the independent per-pair test, check out
the upstream commit above and run

```sh
bash bench/levenshtein/oil/verify.sh /path/to/languages/levenshtein
```
