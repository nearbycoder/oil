# Local stdout captures and live loans

With `--strict-borrows`, the [native compiler](../../oil.oil) reports
`write overlaps borrowed slice` at `capture_end()` when a successful
straight-line capture commits to a known live loan. For example, the
[ownership probes](../ownership-probes/) borrow bytes `[14,18)` and
capture one byte. Cell 1 replaces bytes `[8,16)`, including bytes 14
and 15. Cell 2 replaces bytes `[16,24)`. Both overlap. Cell 3 is clear.

Only the committed prefix matters. The checker counts decoded literals
and local copies, exact signed and unsigned decimal output, newlines,
`emit_byte`, `write_cells` and valid `packed_write` ranges. One output
byte replaces all eight bytes of one destination cell. The capture can
begin before the loan. Empty, invalid and overflowing captures supply
no write. A failed nested begin leaves the first destination in place.

## Limits

The check follows eager calls, grouping and match inputs in the function
body. It assumes a locally valid begin can succeed and preceding calls
return normally. It does not track a caller's incoming capture or prove
that allocation succeeds. A loan in the caller and a commit in a callee
can still escape detection. A possible earlier open in a helper, unknown
length or destination, conditional output, a loop, a prior `try` or a
deferred stdout operation can prevent a proof. An unconditional end
clears the local capture even when the length is unknown.

The root continuation's unused call-loan row stores the state, destination
and capacity. Each header clears the state, including on retries. Bit 14
of packed arity indicates a direct or transitive dependency on
`capture_begin`. This distinguishes a sampler that uses stdout from a
helper that could leave a capture open. Six bits remain for extra argument
words. Even with 16 result tags a call uses at most 32 words total.
The [helper loan rows](../helper-loans/) are unchanged.

## Verification

Run from the repository root using Bash and Python 3. An optional directory
argument selects staged compilers named `oil-linux-x64` and `oil-linux-arm64`.
On ARM64, set `QEMU_X86_64` to run the other host.

```sh
bootstrap/tests/capture-loans/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/capture-loans/verify.sh --both
```

The [runner](verify.py) checks the three ownership captures and probes
the last committed byte, the first untouched byte and overflow for twelve
output sequences. Each host runs 66 ordinary programs and 49 strict
programs, verifying stdout, stderr and exit status. Accepted builds must
have identical images and maps. The other 17 strict builds must fail
at the marked end with exit 2 and leave neither artifact. Checks agree
with and without `--must-use`. Separate checks exercise recovery after a
rejected body, all 64 loans, all 16,384 descriptors and one extra function.
