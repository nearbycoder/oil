# Forwarding a workspace destination through an immutable binding

In [`local-alias.14`](../helper-chains/), the caller borrows bytes
`[14, 18)` and calls `relay(14, 33)`. The [Linux compiler](../../oil.oil)
can follow the destination through `dst` and the reordered call to `store`.

```oil
fn store(x: u64, p: u64) -> u64 needs { native } { packed_set(p, x) }
fn relay(p: u64, x: u64) -> u64 needs { native } {
    let dst = p;
    store(x, dst)
}
```

| Call | Ordinary samples | With `--strict-borrows` |
| --- | --- | --- |
| `relay(14, 33)` | `OPQR` → `!PQR` | `write overlaps borrowed slice` at byte 749 of the standalone program |
| `relay(18, 33)` | `OPQR` → `OPQR` | Pass |

Both Linux compilers accepted both programs at `609d1db4`. The diagnostic
points to the outer call where the destination becomes known.

## Reproduce

Run from the repository root with Bash and Python 3. By default the
[runner](verify.py) builds from source using the native seed. A directory
argument selects staged compilers named `oil-linux-x64` and
`oil-linux-arm64`. On ARM64 set `QEMU_X86_64` for the other host.

```sh
suite=bootstrap/tests/helper-alias/verify.sh
"$suite"
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both
"$suite" /path/to/staged-compilers --both
bootstrap/tests/helper-chains/verify.sh --emit local-alias.14
```

On native Linux x64 and emulated ARM64 each compiler executes its own
target programs. The suite covers 28 examples and all 16 parameter
positions, each forwarded through 48 immutable bindings to local slot 63.
It also routes 5,795 [interval cases](../loan-intervals/) through
aliases of the operands to `packed_set`, `packed_put_word`, `put_cell`,
`slice_put` and `packed_copy`. Strict checking rejects the 2,318 observed
mutations and accepts the 3,477 stable intervals.

The [shared checks](../helper-loans/verify.py) compare strict diagnostics
and byte offsets with and without `--must-use`. Rejected builds must exit
2 and leave neither image nor map. Passing images, maps and runtime output
must agree between ordinary and strict builds on the same target.

## What the checker retains

A plain or annotated `let` can copy a scalar or writable slice parameter,
including through another such binding. A scalar can also add a small
constant with `wrap_add` at each step. The checker verifies the entire
expression and the builtin name, and checks the remaining workspace
before adding each offset. A callback named `wrap_add` supplies no proof.

The original one-based parameter number and cumulative offset fit in
word 6 of the existing local descriptor. Binding a new scalar or slice
clears this word. A changing slice accumulator uses it for fold constraints.
Only straight-line uses can consume a symbolic alias, including when a
[parameter pair](../pair-spans/) needs a write index. The sizes of local
descriptors, operand rows and published summaries stay unchanged.

The checker keeps exact spans and record fields separate. A branch
result, fold, field projection, narrowed slice or opaque call cannot
create a symbolic alias from its last parameter read. Unknown destinations,
other arithmetic and additional writes can still escape the
[helper checks](../helper-loans/).
