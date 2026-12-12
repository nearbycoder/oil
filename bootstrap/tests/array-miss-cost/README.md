# Linux code size for checked array hits and misses

From the repository root on Linux x64, run

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 python3 -IB bootstrap/tests/array-miss-cost/verify.py --require-both
```

On Linux ARM64 set `QEMU_X86_64` instead. Without `--require-both`, both
targets build and the verifier lists the CPUs that executed the programs.
The host seed builds a temporary compiler from [source](../../oil.oil).
Program builds use `--must-use --strict-borrows --reachable` and a fresh map.

## Reading the table

Each cell gives **whole body bytes / bytes on a miss**. The verifier uses
[oaddr](../../tools/oaddr/) to validate the image and locate each function,
removes the common prologue and epilogue, then decodes the unsigned branch
to subtract the skipped bytes. The measures include operand loads and tag
construction. They exclude caller work and say nothing about elapsed time.

Each row compares three leaf functions with the same parameters and result.
The index is a runtime `u64`. The caller supplies the replacement even on a miss.

* **bare** uses `array_get(a, i)` or `array_set(a, i, x)`.
* **copy** groups the receiver as `(a)` to select the expression stack path.
* **bound** checks `i < N`, selects a constant bracket read or `array_with`
  by equality tests, and returns `err(i)` on a miss. Its body includes
  all alternatives. A hit executes only one of them.

For a named binding, the compiler evaluates the index and replacement
before copying any words. A miss skips the entire copy and keeps the
original unsigned index. A computed receiver still saves all its words
before evaluating the index. Its miss skips the store and pops the copy.

| Linux body / miss bytes | bare | copy | bound |
| --- | ---: | ---: | ---: |
| x64 read 8 | 23/15 | 83/79 | 575/23 |
| ARM64 read 8 | 24/16 | 148/140 | 904/24 |
| x64 update 7 | 59/24 | 91/87 | 609/23 |
| ARM64 update 7 | 124/32 | 172/164 | 1096/24 |

The bounded code grows with each alternative. At width one on ARM64,
the bounded update has a shorter miss path but a larger body (40/24
versus 36/32).

To compare against the earlier lowering, save the output of
`git show 4dc90aff:bootstrap/oil.oil` and append
`--compare /path/to/previous.oil` to the command above. This builds a
second compiler from that source and runs the same checks. All seven bare
updates must shrink on hits and misses, with a constant miss size across
widths. The other 38 measured bodies must stay byte-identical.

## Behavior

[The matrix](verify.py) checks 1,540 tagged results against Python,
including every payload word at all 36 read and 28 update positions.
Misses include the length, 2³², 2⁶⁰, 2⁶¹, 2⁶³ plus the last valid index
and 2⁶⁴ − 1. Scaling before checking can turn these high indexes into hits.
Seven additional placements per operation cross the short displacement
limits and reach argument word 16 and live slot 64. Counters check
1,078 index calls and 490 replacement calls.

[The nested program](nested.oil) traces calls in both later arguments,
checks aliases, a discarded miss and `try`, and keeps one wide result
live across another in a call with 16 payload words plus two tags.
A fold takes each edge 1,200,000 times with a changing receiver.
For diagnostics and self-rebuilds also run [array-get](../array-get/),
[array-local](../array-local/) and [array-set](../array-set/).
