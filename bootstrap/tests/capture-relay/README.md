# A helper closes its caller's stdout capture

In [finish.oil](finish.oil), `main` opens a one-byte capture at cell 2.
The helper borrows byte 16, writes `!` and calls `capture_end()`. Committing
one byte replaces all eight bytes of cell 2. The ordinary program prints
`65`, `33` and `1`. With `--strict-borrows`, the [Linux compiler](../../oil.oil)
reports `write overlaps borrowed slice` at the call to `finish` in `main`.
Moving the destination to cell 3 keeps both samples at 65.

A failed nested begin leaves the original capture active. This matters
in both directions. An attempted inner capture at cell 3 cannot protect
byte 16 from the outer commit at cell 2. An attempted inner capture at
cell 2 cannot cause a conflict when the outer capture writes cell 3.

## How the check works

Alongside the [local capture](../capture-loans/), the checker counts
stdout bytes under the assumption that a capture was open on entry.
It stops at the first unconditional end, including an end in a direct
helper. The caller adds its own prefix, checks the total against the
original capacity and compares the committed cells with live loans and
borrowed arguments. Empty output, invalid destinations and overflow
give no evidence of a write. A helper that might reopen a capture
leaves the subsequent state unknown.

The last word of the root operand row (cell 1942015) holds the pending
count plus three. Each strict header resets it, including on a retry.
An eager end freezes the count with bit 32 set. Only a successful body
can publish tag 129 with this count in the low 32 bits of the second
word. The remaining bits and third word can also describe the first
[helper-owned commit](../capture-helpers/) when called without an active
capture. Parameter pairs, fixed stores and copies have priority. No descriptor,
argument, frame or loan limit changes.

The check assumes a valid begin can succeed and earlier calls return
normally. Unknown lengths, conditional or deferred stdout, loops, a
preceding `try` and helpers without an exact commit summary can hide a
write. A loan created inside a helper from its own local slice can also
escape this check. The call site knows the caller's loans and the
callee's borrowed arguments.

## Reproduce

Run from the repository root with Bash and Python 3. On ARM64 set
`QEMU_X86_64` for the other host. An optional directory argument selects
staged compilers named `oil-linux-x64` and `oil-linux-arm64`.

```sh
bootstrap/tests/capture-relay/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/capture-relay/verify.sh --both
```

The [runner](verify.py) checks 69 ordinary executions and 45 accepted
strict executions per host. It compares images, maps, standard streams
and exit status using the [helper checks](../helper-loans/verify.py).
All 24 rejections require the exact message and byte with and without
`--must-use`. A rejected build must exit 2 and leave neither artifact.

Twelve output sequences pass through two helpers. The runner checks the
last committed byte, the first untouched byte and overflow against a
byte model of the destination. Further cases cover argument evaluation,
all 16 argument slots, summary precedence and diagnostic recovery.
The capacity cases use 16,384 descriptors, 64 live loans and 512 frames
while committing either 4,194,303 or 4,194,304 cells.
