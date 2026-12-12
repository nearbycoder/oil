# Generic record updates with slices, options and ranges

Run `bootstrap/tests/composed/verify.sh` from the repository root on Linux
with Python 3. It uses the native seed to build a temporary compiler from
[Oil source](../../oil.oil). To exercise existing compilers, pass a directory
such as `bootstrap/seeds` as the sole argument.

Each compiler builds for Linux x64 and ARM64. By default only the native
compiler and its native output run. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to the other architecture's emulator executable to
run both compilers, compare images byte for byte per target and execute
both targets. Generated files stay in a temporary directory.

## What the verifier checks

* The [row generator](verify.py) combines all 256 subsets of eight field
  overrides with all eight presence patterns of three options. One type
  argument is always `slice`. Each of the 64 ordered triples of remaining
  scalar types sees four different subsets. The [routing function](rows.oil)
  uses 16 argument words plus three tags. An option's presence selects
  a replacement independently of its payload, including `some(0)`,
  `some(false)` and `some("")`. Python predicts 13 lines per call, including
  every returned field. Slice reads distinguish different start offsets,
  empty views and invalid views.
* In [alias.oil](alias.oil) a fold swaps overlapping slice descriptors.
  A loan sees writes through an ordinary alias. Matching the read result
  distinguishes an absent byte from a present zero.
* For each unsigned width, the generator enumerates a four-value interval,
  projects a bounded field through `some` and tests all six comparisons in
  both operand orders. The two arms update generic records whose field
  bounds come from the reachable values. Negative variants exclude a
  reachable endpoint and call the function with that value.
* The 107 invalid programs include 64 endpoint exclusions, direct loans,
  typed aliases, borrowed subslices, incompatible overrides, unsafe
  arithmetic and a 17-word call signature. Each must fail `check --json`
  with the expected code, message and byte position. Both builds must fail
  with the expected message and leave the destination absent.
