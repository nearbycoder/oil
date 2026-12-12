# A helper opens and commits its own capture

In [edit.oil](edit.oil), `edit` borrows byte 16 through a subslice and
captures one byte of stdout. Its caller supplies a base of 1. The helper
adds 1, so the commit replaces all eight bytes of cell 2, starting at
byte 16. Ordinary execution prints `65`, `33` and `1`. The
[Linux compiler](../../oil.oil) with `--strict-borrows` reports
`write overlaps borrowed slice` at the call to `edit` in `main`.
Changing the base to 0 or 2 keeps both samples at 65.

The checker substitutes actual arguments for the destination and
capacity, following immutable aliases, small `wrap_add` offsets and
reordered parameters in direct calls. It checks the entire allocation
against the workspace and the output length against capacity. Only
the cells actually committed can overlap a live loan. A borrowed
parameter becomes live after every argument finishes evaluating.

## Two possible entry states

With no active capture, a helper can open its own. With a capture
already active, the same begin fails with error 16. In that case the
[caller-owned capture check](../capture-relay/) uses the original
destination and counts all output through the first eager end,
including output before the failed begin. An unknown entry state
cannot establish a helper-owned write.

The strict checker stages the first possible nonempty commit on idle
entry in root operand cells 1942013 and 1942014. Each header clears
the pending length. Each bound fits in half a word using a 23-bit
offset and an optional one-based parameter number. A successful body
can publish these facts in the existing three-word loan row after
parameter pairs, fixed stores and copies have had priority.

* Tag 129 keeps the incoming prefix length in the low 32 bits of the
  second word. Tag 131 means only the idle case has a known commit.
* For either tag, the high 32 bits of the second word hold the idle
  case's output length. Zero means no such fact. The third word holds
  the destination in its low half and capacity in its high half.

Unknown bounds or output lengths, conditional execution, previous
`try` expressions and calls that might leave a capture open can hide
writes. A later commit in the same helper can also escape the check.
The checker assumes a valid allocation can succeed and earlier calls
return normally.

## Reproduce

Run from the repository root with Bash and Python 3. An optional
directory selects staged compilers named `oil-linux-x64` and
`oil-linux-arm64`. On ARM64 set `QEMU_X86_64` for the other host.

```sh
bootstrap/tests/capture-helpers/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/capture-helpers/verify.sh --both
```

The [runner](verify.py) requires both [capture-edge](../capture-edge/)
helper probes to fail strict checking at the caller. It also checks the
last written byte, the first untouched byte and overflow for twelve
output sequences. Cases include argument evaluation, all three operand
roles in parameter slot 16, busy and invalid captures, a full 4,194,304
cell commit and diagnostic recovery.

Each host runs 70 ordinary programs and 45 accepted strict programs.
Accepted images and maps must match byte for byte. The 25 rejected
strict builds must fail at the marked call with status 2 and leave
neither artifact. Strict checks agree with and without `--must-use`.
