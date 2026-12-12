# Option fields in native records

An option field holds a tag and a payload. In the
[update example](pass/updates.oil), three optional fields and two ordinary
fields fill all eight words of a record. The declaration supplies the
payload type for `none` in positional constructors, labeled constructors
and updates, including branches and folds.

```oil
record Row(label: option<bytes>, id: u64, active: option<bool>,
           offset: i64[-10..=10], count: option<u64>);

fn reset(row: Row) -> Row {
    Row(count: none, active: some(false), ..row)
}
```

The payload can be `u64`, `bool` or `bytes`. On Linux a [generic record](../generic-options/)
can use `option<T>` when the constructor or annotation resolves `T` to
one of those types. A nested option or result cannot fill that slot.

| Limit | What the suite checks |
| --- | --- |
| 8 record words | Each embedded option consumes two words, including when absent. |
| 7 payload words | An enum or typed result reserves a word for its own tag. A record inside both can use six words. |
| 16 parameter words | A record contributes its full width. Only top-level result and option tags are excluded from the count. |
| 64 live slots | Two eight-word parameters and six eight-word locals fit. One more scalar fails. |

## Run on Linux

Run from the repository root with Python 3 and Bash. The default runner uses
the checked-in seeds. A directory argument selects staged compilers named
`oil-linux-x64` and `oil-linux-arm64`.

```sh
bootstrap/tests/record-options/verify.sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 bootstrap/tests/record-options/verify.sh path/to/stages
```

Set `QEMU_X86_64` on ARM64 to exercise the x64 compiler. Each compiler
builds both Linux targets, runs its host executable and checks exact stdout.
Successful builds must produce identical bytes with and without
`--must-use --strict-borrows`. When both compilers run, the script compares
their images per target. Rejections must leave no executable or source map.

For a compiler from **before** option fields, run
`bootstrap/tests/record-options/verify.sh --baseline path/to/old-seeds`.
This mode runs all scalar controls and requires every feature case to stop at
the old `expected integer or bool field` diagnostic. The regular suite
requires the complete feature and checks each later diagnostic separately.

## Coverage

* [Generated layouts](layouts.py) cover all 79 ordered combinations of
  one-word and two-word fields with at least one option and up to eight
  words. They compare positional construction, reversed labels, partial
  updates, argument passing and the original value after each update.
  The control replaces every two-word field with two ordinary scalars.
* [Evaluation order](pass/effects.oil) traces overrides before their base,
  including projections and complete replacements. [Updates](pass/updates.oil)
  distinguish absence from zero, false and empty bytes, and retain the
  largest unsigned integer and a signed neighbor.
* [Guards](pass/guards.oil) and [nested tags](pass/nested.oil) exercise
  enum arms, `try`, success and error payloads and forwarding at the width
  limits. [Generic aliases](pass/aliases.oil) preserve a slice across an
  update and allow writes after its loan ends. A separate replacement test
  borrows the original and writes through the new field. A disjoint write
  leaves the original byte at 7 and sets the new byte to 1. A replacement
  covering the same byte fails strict checking in both record layouts.
* [Rejection cases](cases.py) cover wrong field and projected types, stale
  range proofs, invalid payloads, over-capacity layouts and escaping loans.
  The optional checks also cover borrowed aliases through updates and
  unread results after an option changes tag or a guard falls through.
