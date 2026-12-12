# Checking packed_copy through helpers

With `--strict-borrows`, the [Linux compiler](../../oil.oil) checks the
destination of a straight-line `packed_copy(dest, source, count)` when
a direct helper call makes both ranges known. A nonempty copy must fit
in the 33,554,432-byte workspace at **both** addresses. An invalid copy
exits before writing. Reading from the loan is allowed.

The [helper chain](../helper-chains/) passes the arguments in two different
orders. The caller samples the same loan over bytes `[14, 18)` twice.

| Call | Destination | Ordinary samples | Strict result |
| --- | --- | --- | --- |
| `relay(4, 10, 32)` | `[10, 14)` | `OPQR` → `OPQR` | Pass |
| `relay(5, 10, 32)` | `[10, 15)` | `OPQR` → `ePQR` | Reject at `relay` |
| `relay(1, 17, 32)` | `[17, 18)` | `OPQR` → `OPQa` | Reject at `relay` |
| `relay(4, 18, 14)` | `[18, 22)` | `OPQR` → `OPQR` | Pass |

Both rejections say `write overlaps borrowed slice` at byte 779 of
the corresponding standalone program. The compiler at `86f9d878`
accepted both mutations.

## Reproduce

Run from the repository root with Bash and Python 3. The [runner](verify.py)
builds fresh compilers from source with the native seed. An optional
directory argument selects staged compilers named `oil-linux-x64` and
`oil-linux-arm64`. On ARM64 use `QEMU_X86_64` for the other host.

```sh
suite=bootstrap/tests/helper-copies/verify.sh
"$suite"
QEMU_AARCH64=/path/to/qemu-aarch64 "$suite" --both
"$suite" /path/to/staged-compilers --both
bootstrap/tests/helper-chains/verify.sh --emit copy.10-from-32-5
```

Native Linux x64 and QEMU ARM64 each ran their own compiler and target
programs. On each host the suite checks the following.

* All 675 [copy intervals](../loan-intervals/) pass through two helpers.
  Strict checking rejects the 210 observed mutations at the outer call
  and accepts the 465 stable cases, including empty loans and copies.
* The [48-byte oracle](../loan-records/programs.py) checks 16 changed
  loans and 12 stable controls. These include overlapping moves in both
  directions, composed offsets, zero counts inside a borrowed parameter,
  the original chain programs, and fixed-store and alias precedence.
* Eleven invalid transfers compile in both modes, print the loan length
  and exit 2. The suite also checks diagnostic recovery after a bad
  return type, wrong arity and missing effect.
* Two near-workspace-sized copies exercise all 16,384 function descriptors,
  64 live loans and 512 frames together. One ends just before the final
  byte. The other changes that byte from `A` to `B`.

The [shared checks](../helper-loans/verify.py) require exact diagnostics
with and without `--must-use`. A rejected build must exit 2 and leave
neither an image nor a map. Passing builds must agree byte for byte on
the image, map and runtime trace within each target.

## Storage and limits

The root frame never evaluates arguments. Its existing operand row holds
a pending copy until the body finishes. Each header clears the candidate,
including after errors or ordering restarts. The published three-word
row stores kind 5 with the count above the low byte, then the destination
and source. Each scalar can hold an exact address or length, or a one-based
parameter index with a small `wrap_add` offset. Substitution checks remaining
space before addition so an unknown or oversized operand cannot wrap
into a proof.

Only one summary is published. Parameter pairs take priority, followed by
the first eligible fixed-width store and then the first eligible copy.
Further writes, conditional paths, unknown operands and arithmetic beyond
the supported forms can escape this check. The existing direct builtin
check still treats an unknown source conservatively.
