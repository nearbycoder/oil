# Borrowing an enum payload returned by a helper

With `--strict-borrows`, the [native compiler](../../oil.oil) can follow
a known slice variant across a pure call and through a match.

```oil
enum Piece { View(slice), End(u64) }
fn wrap(s: slice) -> Piece { Piece.View(subslice(s, 2, 4)) }

fn main() -> unit needs { native } {
    let part = match wrap(packed_slice(12, 8)) {
        Piece.View(v) { v }
        Piece.End(n) { packed_slice(0, 0) }
    };
    borrow view = part;
    let written = packed_set(15, 33);
}
```

The parent covers bytes `[12,20)`. The match returns `[14,18)`, so strict
checking reports `write overlaps borrowed slice` at `packed_set`. Writes
to 13 and 18 are clear of this loan. In the
[ownership probe](../ownership-probes/) `payload.enum-15`, the write
runs through `poke(15)`. Ordinary execution reads `OPQR` and then `O!QR`.
Strict checking points to the call at byte 754. The adjacent control
`payload.enum-18` reads `OPQR` twice in both modes.

## Scope and storage

The checker keeps an exact span, a whole slice parameter or one constant
subslice of a parameter. For a relative span, bits 26 through 30 of the
length word hold the one-based parameter position. Zero length there
denotes the whole parameter. Concrete lengths use at most 26 bits.
The enum tag stays in its usual high bits. A relative span cannot enter
the stack of live byte ranges.

A checked pure wrapper can publish the tagged fact in the existing
three-word [loan table](../helper-loans/). Word zero holds 128, word one
holds the fact and word two stays zero. Parameter-pair constraints take
priority. The caller uses the saved argument at that position, checks
the full requested extent against the parent and then adds the offset.
The original descriptor checks still apply independently.

An unknown parent, an empty or invalid view, disagreeing branches or a
second narrowing before the parent length is known can leave the span
unknown. In the last case, even a small final slice could come from an
invalid intermediate view. Acceptance alone cannot prove disjointness.

## Verification

Run from the repository root on Linux with Bash and Python 3.

```sh
bootstrap/tests/wrapped-loans/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/wrapped-loans/verify.sh --both
```

On ARM64 set `QEMU_X86_64` for the second host. An optional directory
argument selects staged compilers named `oil-linux-x64` and
`oil-linux-arm64`. Otherwise the native seed builds fresh compilers.

The [runner](verify.py) exercises both ownership examples, all 16
parameter positions, forwarded and reordered arguments, the last
workspace byte, ambiguous matches, invalid views and an alias conflict.
Each host runs 35 ordinary programs and 11 strict controls. Accepted
controls must produce identical images, maps and output in both modes.
The 24 strict rejections must match the marked byte offsets with and
without `--must-use`. Failed builds must exit 2 and leave no image or map.
