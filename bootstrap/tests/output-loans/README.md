# Borrow checks for delayed stdout commits

Run from the repository root with Bash and Python 3. Supply a directory
of staged Linux compilers as an optional argument. By default the runner
builds fresh compilers from [oil.oil](../../oil.oil) with the native seed.

```sh
bootstrap/tests/output-loans/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/output-loans/verify.sh --both
```

On ARM64 set `QEMU_X86_64` for the second host. Each compiler checks,
builds and executes programs for its own host. The [runner](verify.py)
uses the [ownership model](../ownership-model/) for the six capture
witnesses and replays both standalone capture repros. Additional cases
cover reordered parameters, interleaved stores, a busy caller, a helper
leaving a capture open, deferred execution, conditional commits, loans
passed as arguments, output bounds and summary exhaustion.

The runner compares checks with and without `--must-use`. A rejection
must identify the closing call, helper invocation or `run` by file and
byte. The corresponding build must fail with exit 2, the same message
and byte, and no executable or map. Every accepted image and map must
match the ordinary build. Each image must produce the expected bytes.

## What the checker records

One captured byte overwrites one eight-byte cell at `capture_end()`.
For example, a capture at cell 1 with capacity 6 writes a one-byte
prefix followed by two bytes per loop visit. Zero, one and two visits
can commit 1, 3 and 5 cells. Three visits overflow and commit nothing.
A loan at byte 48 is disjoint for every count, including when the
iteration count is selected at runtime.

The checker follows a local buffer and the prefix that would be written
if the caller already had a buffer open. A busy begin leaves the caller's
destination intact. The first end closes that buffer, and later begins
can acquire new destinations. A pending buffer can also cross a return.
Only loans live at the commit conflict with these writes.

* A single event uses tag 10 in the three-word helper row. Bits 8–33
  and 34–59 hold the local and incoming output counts. Bits 60–61
  distinguish a close, an open buffer at return and a possible close.
  The other two words hold the destination and capacity. Cell 1718812
  stages the first header and cells 1942013–1942014 hold its operands.
  Tag 130 carries the encoded output count of an append-only helper.
* Multiple events and mixed writes share the ordered
  [helper transcript](../helper-lifetimes/). Bit 9 on tag 6 marks
  capture events. Bit 8 marks incomplete information. Up to 199 entries
  fit when no other summaries or window bounds use the pool. The suite
  exercises entries 199 and 200.
* A linear count can carry one of 16 formal parameters, a constant
  prefix and a per-visit width up to 1,023 each. The checker substitutes
  actual arguments at the call and clips the count to whole visits
  that fit. Exact counts saturate above 4,194,304 cells.

## Limits

`--strict-borrows` can reject a bounded overlap even when a particular
input selects a shorter prefix or a different destination. It can miss
unresolved output or a truncated transcript. `--checked` also refuses
a possible collision when bounds, control flow or the remaining
transcript cannot establish disjointness. A known disjoint allocation
can still rule out a write with an unknown output count.

The approximation can lose correlations between branches, the trip
count and the allocation. Nonlinear counts and interrupted loops can
fall back to the allocation bound. The suite covers the first
unconditional deferred handler. It does not establish general safety
for later plan steps, indirect callbacks or a caller-owned capture
closed over a loan created only inside a helper.
