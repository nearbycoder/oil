# Direct Linux array reads

For `array_get(a, i)` with a bare array binding, the compiler checks the
binding as usual, then removes its product load. The binding stays live
while the index runs. A hit loads one frame word. A miss skips the address
calculation and returns the full unsigned index. Other receivers use the
[expression stack](../array-get/).

Element zero occupies the highest slot number in a product. Successive
elements have increasing addresses for locals and decreasing addresses
for parameters. The stride is 8 bytes on x64 and 16 on ARM64.

Run from the repository root on Linux. To also execute ARM64 on x64, use

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 python3 -IB bootstrap/tests/array-local/verify.py
```

On ARM64 set `QEMU_X86_64` instead. Without an emulator both targets
build and only the native target runs.

The verifier builds temporary compilers and compares bare and parenthesized
receivers at every width, across short and long displacements, through
the last local and argument slots. It checks 1,088 results and the number
of index calls. The [control flow fixture](flow.oil) covers nested reads,
callbacks, early errors, pending arguments and a changing fold accumulator.

For each of 64 direct reads, [oaddr](../../tools/oaddr/) checks the saved
return from the index call and the instruction containing the last byte
of the load. The verifier checks the unsigned branch destination and
compares the sizes of matching statements. With eight elements in the
first available slots, the direct read saves 63 bytes for a local and
60 for a parameter on x64, and 124 bytes for either on ARM64.
