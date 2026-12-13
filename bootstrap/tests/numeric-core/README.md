# Portable numeric operations

These tests cover **LANG-5** in the [0.3 proposal](../../../docs/oil-0.3.md)
and [backlog](../../../docs/oil-0.3.json). The three fixtures have identical
source and fixed output across the supported backends.

| Program | Contract |
| --- | --- |
| [signed.oil](signed.oil) | Signed widths, endpoint arithmetic, guarded division and remainder, and explicit errors for zero or overflow |
| [vectors.oil](vectors.oil) | Four binary32 operations, exact cancellation, both zeros, midpoint ties, gradual underflow, infinities, invalid operations and NaN payloads |
| [conversions.oil](conversions.oil) | Truncation, ties to even and exact conversions at the signed and unsigned limits |

## Run the checks

From the repository root on Linux x64 or ARM64 with Python 3.8+ and Bash,
run the first command for Linux. The second command adds the portable
backends. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the
absolute emulator path to run both Linux compilers and both sets of images.

```sh
bootstrap/tests/numeric-core/verify.sh
bootstrap/tests/numeric-core/verify.sh --portable
```

The script verifies the checkout's seed hashes and builds temporary
compilers from [oil.oil](../../oil.oil). A directory argument selects
staged `oil-linux-x64` and `oil-linux-arm64` compilers instead. Checks
and builds on Linux use `--strict-borrows --must-use`. Each compiler builds both
Linux targets and the verifier compares the images across compilers.
A mapped build exercises the four operations. Rejected builds must
leave both executable and map absent. The verifier prints the SHA-256 of
each Linux compiler it tests and identifies targets that were only built.

With `--portable`, the Wasm generators use the [portable Node host](../portable/run.mjs)
in standalone and runtime modes. The Windows x64 generator builds PE
images and runs them if `WINE` or `wine` is available. The Darwin cross
compiler produces Mach-O images. The [Linux ARM64 harness](../../targets/macos/verify_shared.py)
checks their signatures and runs their code with adapted system calls
when ARM64 execution is available. That check does not cover Apple
hardware or the macOS kernel. The same 18 invalid programs must fail
before output creation on every backend.

## Signed integers

The signed widths `i8`, `i16`, `i32` and `i64` admit values from
`-2^(w-1)` through `2^(w-1) - 1` for a width of `w` bits. Each arithmetic
intermediate must fit a signed 64-bit word. A narrower binding, argument or return adds its own bounds. For
example, negating the smallest `i8` gives 128, which fits an `i16`.
The checker rejects negation of the smallest `i64`.

Division truncates toward zero. A nonzero remainder has the dividend's
sign. Both operations exclude zero divisors and the pair (−2⁶³, −1),
even on a machine with a defined remainder for that pair. The example
checks those inputs before evaluating either operator. See the larger
[signed arithmetic](../signed-native/) and [width](../signed-narrow/)
matrices for the compiler's interval proofs.

## Binary32 evidence

[The library contract](../../lib/float32/) specifies the encoding,
rounding and error codes. The native and software operations take two
`u32` interchange words. The verifier checks the input loads, scalar
arithmetic and result move for all four operations in each native image.
It then edits the forwarding call, a callee, a transitive helper and a
constant separately. The edited programs exercise forward references,
left-to-right evaluation and `--reachable`. Each must honor the edited
source and omit the affected hardware instructions.

On Linux the [probe](probe.oil) compares every native answer with the
integer implementation and returns the bits for a second comparison
against an [independent integer oracle](../../lib/float32/tests/oracle.py).
The corpus includes every ordered exponent pair, both signs, midpoint
neighbors and deterministic random operands. The oracle also checks exact
conversions in both directions. This samples the binary32 input space.
It does not establish bitwise agreement for all 2⁶⁴ pairs or for a
process with a nondefault floating-point environment.
