# Levenshtein in freestanding Oil

[main.oil](main.oil) builds a standalone Linux executable from the self-hosted
seed. Input, distance computation, result collection and timing all run in Oil.
The [comparison harness](../study.py) uses two workloads from
[bddicken/languages at 48fce55](https://github.com/bddicken/languages/tree/48fce55eef1aab3d88cbc969ae0824d6fca31fcc/levenshtein).

From the Oil repository root on Linux x64, point `corpus` at that revision's
`levenshtein` directory. On ARM64, use the `oil-linux-arm64` seed instead.

```bash
work=$(mktemp -d)
bootstrap/seeds/oil-linux-x64 build bench/levenshtein/oil/main.oil -o "$work/oilbench"
"$work/oilbench" kitten sitting
read -ra words < "$corpus/input.txt"
"$work/oilbench" "${words[@]}"
"$work/oilbench" "$corpus/levenshtein-words.txt"
```

| Invocation | Input | Pairs | Matrix cells | Expected result | Timing |
| --- | ---: | ---: | ---: | --- | --- |
| Two or more word arguments | 88 words | 7,656 ordered | 455,965,030 | Minimum 7 | Whole process, measured externally |
| One file argument | 72 words | 2,556 unique | 44,238,515 | Sum 554,324 | In-process list creation, nanoseconds |

The legacy invocation prints `times: 7656` and `min_distance: 7` on separate
lines for the pinned input. It evaluates both directions independently for
every pair of different indices, including duplicate words. The process
time includes a linear copy of each argument into the workspace using
`bytes_to_cells` from the seed at `0423b76` or later. With a file, the
program reads the words first, times computing and storing every `i < j`
distance using `monotonic_ns()`, then sums the completed list and prints
`<sum> <elapsed_ns>`. These measurements answer different questions. Keep
them in separate comparisons.

## How the kernel works

Both paths use the Wagner–Fischer recurrence with the shorter word as the
columns. If `D` is the diagonal predecessor, the two neighboring costs are
each within one of `D`. The next cost is `D + 1` exactly when the two bytes
differ and neither neighbor is smaller than `D`. Otherwise it is `D`.

The packed path evaluates 32 independent cells of an anti-diagonal in one
64-bit word. It stores **differences between neighboring costs**. Since each
difference is −1, 0 or +1, adding 2 lets it fit in a two-bit lane as 1, 2
or 3. The high bit indicates a nonnegative change. Four planes of two-bit
digits compare all eight bits of the input bytes across the 32 lanes.

For an upper neighbor of cost `U` and a left neighbor of cost `L`, let
`h = 2 + U − D` and `v = 2 + L − D`. The increment `e` is one exactly
when the bytes differ and the high bits of `h` and `v` are set. The two
outgoing changes are then

```text
horizontal = 2 + (D + e) − L = 4 + e − v
vertical   = 2 + (D + e) − U = 4 + e − h
```

Both results stay between 1 and 3. This property lets the program apply
the arithmetic across a whole word without a carry between lanes. Full
distances can exceed the range of an individual lane. To recover the final
distance, start from the first cost of the last row, `m`, and sum the
decoded horizontal changes across that row.

Two buffers of horizontal changes swap after each 32-row band. A single
word carries the vertical changes between successive anti-diagonals. A
partial final band selects the real endpoint. Matrix cell counts above
exclude padding. For fewer than eight columns, a scalar fallback uses two
plain rows. Every call sizes and initializes its own scratch area inside
Oil's bounded workspace. No distances or input masks are reused between
pairs. The algorithm keeps linear auxiliary space in the shorter length.

Distances use bytes. The file reader skips empty LF-separated lines like
the pinned C reader, preserves other bytes including CR and accepts a
missing final LF. It rejects embedded NUL. Limits are 2,048 words, 65,535
bytes per word and 1 MiB of file input or combined word arguments. Input
errors exit with status 2. Linux may impose a lower argument limit.

## Correctness checks

```bash
bench/levenshtein/oil/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bench/levenshtein/oil/verify.sh "$corpus"
```

The script builds x64 and ARM64 binaries and runs the native checks. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to execute the other target
and compare each target's executable byte for byte across both seeds.
The tests use Python 3 and the standard library. The default run checks
157 pairs against a full distance matrix, covering all 32 final lanes,
single-bit changes, long scalar inputs and all nonzero byte values. It
also checks both CLI contracts, mixed-length lists with repeated words,
malformed input and workspace limits.

Supplying the corpus directory verifies both file hashes and both published
aggregates. A separate [test entry point](pairs.oil) exposes each distance
from the same Oil functions. [The oracle](oracle.py) checks all 10,212 values
against an independent Myers bit-vector implementation, itself checked
against the full matrix. Only the Wagner–Fischer executable is timed.
