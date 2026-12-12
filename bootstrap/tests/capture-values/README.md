# Branch-selected capture values

A capture at cell 8 can hold four bytes. A loan of byte 80 starts at
cell 10, so a two-byte commit stops just before the loan. A three-byte
commit overwrites it. If the capacity is two, writing three bytes
overflows and `capture_end()` commits nothing.

The [Linux compiler](../../oil.oil) can distinguish these outcomes under
`--strict-borrows` when a previous store establishes the byte used in
the condition. For example, the loop below stores 46 at byte 45.

```oil
for k in range(22) {
    let stored = packed_set(wrap_add(k, 37), wrap_add(wrap_add(13, k) % 9, 43));
};
borrow view = packed_slice(80, 1);
let _discard_begin = capture_begin(8, 4);
write(if packed_get(45) == 46 { "é!" } else { "é" });
let _discard_end = capture_end();
```

The checker diagnoses the last line because `"é!"` occupies three UTF-8
bytes. Reversing the arms leaves the loan untouched. The same branch
selection applies to unsigned decimal output, `packed_write` counts,
capture destinations and capacities. A saved byte, condition or string
length can outlive the workspace data used to compute it. These facts
do not narrow ordinary arithmetic bounds.

## What the checker remembers

The strict checker uses seven words in the root operand row
(1942006 through 1942012). It tracks three recent direct `packed_set`
stores and one contiguous fill. A top-level `for` with a known positive
count can establish a fill through a single unconditional `packed_set`
binding. The destination advances by one byte per iteration. Values may
be constant or an index plus an offset, optionally reduced modulo a
constant from 1 through 256 and shifted by a byte bias. The checker
bounds the entire address and value range before using a fill. It can
answer a later read at any known position in that range without unrolling
the loop.

A new loop discards prior workspace facts. Breaks, continues, nested
loops, multiple writes and conditional stores can prevent a fill proof.
An exact point store inside the fill replaces the range with a point
fact. Unknown writes, capture commits and native deferred execution clear
the tracked bytes. Descriptor bit 13 propagates possible writes through
helpers, independently of the first-store summary. A small set of
read-only primitives preserves the facts. Unrecognized native operations
can therefore lose precision. A missing fact can leave an overlap
undetected.

## Reproduce

Run from the repository root. The [runner](verify.py) builds temporary
compilers unless given a directory containing `oil-linux-x64` and
`oil-linux-arm64`. On ARM64 set `QEMU_X86_64` for the other host.

```sh
bootstrap/tests/capture-values/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/capture-values/verify.sh --both
```

Each host executes 48 ordinary programs. The tests sample the live loan
before and after the commit and compare all 40 bytes of the destination
window with an independent model. The [shared checks](../helper-loans/verify.py)
require 23 exact `capture_end` diagnostics with and without `--must-use`
and identical ordinary and strict images and maps for 25 controls.
Rejected builds must exit 2 and leave neither artifact.
