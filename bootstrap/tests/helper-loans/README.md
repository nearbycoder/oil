# Checking writes through direct helpers

With `--strict-borrows`, the [native compiler](../../oil.oil) reports
`write overlaps borrowed slice` at a direct call when it can place a
fixed-width store inside a live loan. In [relay.oil](relay.oil), `edit`
borrows bytes `[14,18)` and calls `poke` with a destination of `15 + 1`.
The ordinary program prints `65` then `66` through the same view. Strict
checking points to `edit` in `main`, where both ranges become known.
Changing 15 to 17 writes byte 18, just past the loan. Both modes then
print `65` twice.

## What the compiler can prove

* The checker records [up to two eligible stores](../helper-stores/) in a checked
  function. It understands one byte for `packed_set`, eight bytes for
  `packed_put_word`, eight bytes at eight times the cell index for
  `put_cell`, and the selected in-bounds byte for `slice_put`. A byte
  value must fit in 0 through 255 before a helper overlap is reported.
* A destination or index can be an exact unsigned value, a bare parameter
  or `wrap_add(parameter, small_constant)`. The checker follows
  [immutable copies](../helper-alias/) of these parameters. A slice can be a known span or
  an ordinary slice parameter. Direct calls substitute these operands,
  including through reordered arguments and further helpers. Large or
  unknown operands cannot wrap back into the workspace as evidence.
* The store must be in the function body or an eager call argument there.
  A branch, loop, match, short circuit, preceding `try` or earlier direct
  exit can prevent a summary. Checking assumes preceding operations return
  normally. It does not prove termination or reason about arbitrary exits
  in other functions.
* A lexical loan starts after its initializer. A borrowed parameter starts
  at invocation, after **all** argument expressions. An enclosing loan can
  already be live while those arguments execute. The [origin and alias
  checks](../borrow-conflicts/) still run first.

An accepted program can still change borrowed bytes. A function with
parameter-pair constraints can also track a [selected byte](../pair-spans/).
For other helpers the checker can use a [bounded copy](../helper-copies/)
when there is no fixed store. A [deferred plan](../deferred-loans/)
can expose its first unconditional handler at `run`. Later stores and
conditional handlers can escape this analysis. End the loan before
reusing the buffer. For wider coverage
run [oloan](../../tools/oloan/) and review unknown destinations.

## Bounded storage

The checker reuses the existing [strict workspace](../layout/). Root frame
slots 13 through 15 stage a candidate and are discarded on rejection or
restart. The first word holds a store kind and an optional one-based byte
value parameter. The second holds the destination or slice index. The
third holds a slice span or parameter. A symbolic operand keeps a
one-based parameter number in its high word and a small addend in its low
word. A symbolic slice has zero length, distinct from an exact nonempty
span.

Each of the 16,384 descriptors already has three words in the loan table.
The low byte of the first word is always empty for parameter pairs because
parameter zero has no earlier neighbor. A nonzero low byte identifies
one or two stores, a copy, a [pure enum wrapper](../wrapped-loans/) or
[stdout and capture facts](../capture-helpers/). Each of 512 continuations still has 16 operand words. A call saves
either origins for pair checks or exact and symbolic store operands.
Nested arguments use separate rows.

## Verification

Run in the repository root with Bash and Python 3. A directory argument
selects staged compilers named `oil-linux-x64` and `oil-linux-arm64`.
Otherwise the runner builds from source with the native seed. Set
`QEMU_X86_64` on ARM64 for the other host.

```sh
bootstrap/tests/helper-loans/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/helper-loans/verify.sh --both
```

On native Linux x64 and emulated Linux ARM64, the [runner](verify.py)
checks all 16 parameter positions, 49 controls, 33 exact diagnostics and
15 previously accepted [ownership probes](../ownership-probes/). On the
same hosts the complete ownership suite went from 22 accepted mutations
at `3225f800` to seven at `f6a59d38`, with all 37 stable controls accepted.
The [ownership suite](../ownership-probes/) records how the compiler
at `ee4b705d` rejects those last seven mutations.

The [interval generator](../loan-intervals/programs.py) supplies 5,120
cases for the four stores. The runner sends each through two helpers,
checks ordinary execution against independently predicted bytes and
requires strict rejection at the outer call for all 2,108 observed
mutations. For all 3,012 stable cases it runs both modes and compares
images and maps byte for byte. Each compiler executes its own target.
Strict diagnostics must agree with and without `--must-use`. Rejected
builds must exit 2 and leave neither an image nor a map.
