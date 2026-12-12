# Levenshtein in Oil

The two reports answer different questions. Each participant processes the
same input as Oil within its own report. Times are medians in milliseconds.
Lower is faster.

| Local run | Input | Work per observation | Required result | Timed region |
| --- | --- | --- | --- | --- |
| [Process](results.json) | 88 words | 7,656 ordered pairs | 7,656 comparisons and minimum distance 7 | Start the executable, process arguments, compute, print and exit |
| [Kernel](modern.json) | 72 words | 2,556 unique pairs | Sum of distances 554,324 | Build the list of distances in memory |

Oil had the lowest median among the 12 process entries and nine kernel
entries tested. Every participant was timed again, including Python.

| Median time | Oil with 32 lanes | Next lowest in the same run | Archived Oil with six lanes |
| --- | ---: | ---: | ---: |
| Process | 73.76 ms | Zig 456.06 ms | [478.28 ms](history/results.json) |
| Kernel | 8.14 ms | Rust 42.59 ms | [49.23 ms](history/modern.json) |

The archived Oil medians were 6.48 times the new process median and 6.05
times the new kernel median. These are measurements of specific programs
on a shared Linux x64 host. The compiler seed also changed, and the other
programs ran faster in the new study despite unchanged versions and build
options. CPU clocks and other activity can affect the comparison. We
cannot attribute the entire difference to the new algorithm.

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

The supplied programs use scalar Wagner–Fischer row buffers. Oil computes
the same unit-cost distance using differences between neighboring cells.
A horizontal or vertical step changes the distance by −1, 0 or 1. Adding
two to each change lets Oil store each one in two bits. A 64-bit word thus
holds 32 lanes, each working on a different row of the same anti-diagonal.

For a cell with diagonal predecessor cost `d`, let `h` and `v` be the
differences from `d` to the upper and left neighbors, respectively.
The new distance is `d + delta`. The increment is one exactly when the
bytes differ and both changes are nonnegative. Otherwise it is zero.
The new horizontal difference is `delta - v` and the vertical difference
is `delta - h`. Summing the last row's horizontal changes from its known
first cost recovers the exact distance.

[Oil's implementation](oil/main.oil) alternates two buffers of horizontal
changes and packs the characters into four two-bit planes. It uses scalar
rows when the shorter word has fewer than eight bytes. Each call sizes and
initializes its temporary data in Oil's reserved workspace. This avoids
per-pair heap allocation and differs from the upstream preference against
preallocated storage. The process run also includes a linear-time argument
copy. These comparisons include algorithm, storage and compiler differences.

[The independent Oil test](oil/oracle.py) checked all 10,212 distances
against a bit-vector implementation outside the timer. It passed on native
Linux x64 and emulated Linux ARM64, along with 157 additional pairs, mixed
lists and input boundaries on each target. Only native x64 was timed.

## Reproduce

Use Linux x64, Python 3.12 or newer, Git, the checked-in Oil seed, and the
runtimes you want to measure. The JSON rows record the executable or script
hash, versions, build commands, all samples and aggregate values. The Oil
row also records the source and seed hashes. The measured Oil files come
from commit `30683d2`, including the program at `b1c4809`. The archived
reports below use an earlier seed and a six-lane version of Oil. Executable
hashes identify the artifacts actually timed. Matching source and options
do not guarantee byte-identical artifacts for every toolchain.

We used GCC and G++ 16, Rust 1.96.1 with the included Cargo lockfile,
Zig 0.13.0, Go 1.27.1, Node 26.11.1, Deno 2.9.9, Bun 1.4.2, LuaJIT 2.1 and
CPython 3.12.16. Zig 0.14.1 rejected the upstream argument types. The
working 0.13.0 toolchain came from the `ziglang==0.13.0` wheel and Deno
from `@deno/linux-x64-glibc@2.9.9`. Put their binary directories on PATH.
The first build needs GitHub and Cargo registry access unless the source and
crates are already cached. Rust dependencies belong to the comparison program.
The Oil binary uses the checked seed and Oil source alone.

Run from the Oil repository root. The harness pins each process to one logical
CPU and runs participants sequentially. The recorded runs used core 19 on an
AMD Ryzen AI Max+ 395 and `GOMAXPROCS=2`. This was CPU affinity, without
exclusive CPU reservation or a fixed clock. Replace 19 with an available CPU
when necessary.

To check both saved reports offline, use the recorded Oil revision. The
command reads the seed, its checksum manifest, the Oil program, the adapter
fragments and the Rust lockfile from local Git objects. It requires the
commit to be available locally and keeps the working tree untouched.

```sh
python3 bench/levenshtein/study.py --revision 30683d2 --check bench/levenshtein/results.json
python3 bench/levenshtein/study.py --revision 30683d2 --check bench/levenshtein/modern.json
```

To repeat the timed runs with the same Oil inputs, use the following
commands. Omit `--revision` from both the run and check commands to test
your own checkout. A mismatched source or seed fails validation in either
mode.

```sh
export GOMAXPROCS=2
python3 bench/levenshtein/study.py --revision 30683d2 --core 19 > legacy-local.json
python3 bench/levenshtein/study.py --revision 30683d2 --core 19 --suite modern > kernel-local.json
python3 bench/levenshtein/study.py --revision 30683d2 --check legacy-local.json
python3 bench/levenshtein/study.py --revision 30683d2 --check kernel-local.json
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

## Verify the archived six-lane runs

The [original process report](history/results.json) and
[original kernel report](history/modern.json) are byte-for-byte copies
from `fd0df15`. Their Oil program and compiler were at `8449fe7`.
The current checker rejects their different algorithm, source and seed.
Use the original checker and inputs in a temporary directory. The following
commands run from the repository root and leave the working tree unchanged.

```sh
(
  set -eu
  snapshot=$(mktemp -d)
  trap 'rm -rf -- "$snapshot"' EXIT
  git archive fd0df15 -- bench/levenshtein bootstrap/seeds | tar -xf - -C "$snapshot"
  for report in results.json modern.json
  do
    saved="bench/levenshtein/history/$report"
    cmp "$saved" "$snapshot/bench/levenshtein/$report"
    python3 "$snapshot/bench/levenshtein/study.py" --check "$saved"
  done
)
```
