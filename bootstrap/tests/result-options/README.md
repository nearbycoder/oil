# Optional successes in native results

Use `result<option<T>, u64>` to distinguish a missing value from a failed
operation. In [lookup.oil](lookup.oil), a valid row can be empty, hold an
empty string, or hold text. An invalid index returns the entire index in
`err`. An empty string has length `some(0)`, while an empty row gives
`none`.

```oil
fn length(row: result<option<bytes>, u64>) -> result<option<u64>, u64> {
    let item = try row;
    ok(match item {
        some(text) { some(len(text)) }
        none { none }
    })
}
```

The [native compiler](../../oil.oil) accepts these successes for `u64`,
`bool` and `bytes`. The error must be plain `u64`. An option cannot be
an error payload, contain another option or result, or use a function
type variable here. These results can cross internal calls. Exports,
callbacks and deferred handlers keep their existing restrictions.

## Construction and control flow

A return type, a parameter or a local annotation supplies the result
type. Inside `ok`, its option type reaches bare `none`, including through
parentheses, conditionals, match arms and fold initializers. Write
`let r: result<option<bool>, u64> = ok(none);` when a local needs this
context. Without it, `ok` and `err` still expect numeric payloads.
[contexts.oil](contexts.oil) exercises a fold and locals named `some`
and `none`.

Matching `ok(item)` binds the whole option. Match `some(x)` and `none`
to inspect it. A [try binding](../try/) also yields the whole option.
Only an outer `err` exits the innermost block. [order.oil](order.oil)
traces argument evaluation and both early exits. The second argument
that holds a result is deliberately discarded if the first fails.

`--must-use` tracks the outer result. Treat both arms of the extracted
option as reachable when consuming other pending results. The checker
can lose the inner tag even for a local initialized with `ok(none)`.
The independent `--strict-borrows` check can retain a known inner tag
when selecting a borrowed byte range.

## Layout and tests

The three words in register order are the scalar, the result tag and
the option tag. Each parameter counts as two of the 16 payload words
and three of the 64 live slots. The generated tests fill both limits
and the 8,192-entry indexed parameter table, then exceed each by one.
They compare all three types against results holding a single-field
record with the same option. The emitted images must be identical.

Run from the repository root. The default Linux run rebuilds the compiler
and checks self-rebuilds. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on
ARM64 to execute both Linux targets. Use `--both` to require both hosts.

```sh
bootstrap/tests/result-options/verify.sh
bootstrap/tests/result-options/verify.sh --both /path/to/staged-compilers
```

The staged directory holds `oil-linux-x64` and `oil-linux-arm64`.
Linux tests compare ordinary and strict images, run strict reachable
builds and check that failed builds leave no image or map. All targets
check diagnostic locations, detailed call types and error collection.

On Apple silicon, run the first command to rebuild and execute locally,
or supply `--darwin /path/to/oil-macos`. On Linux the following checks
diagnostics and Mach-O builds without running the Mac executables.

```sh
work=$(mktemp -d)
bootstrap/targets/macos/rebuild.sh "$work/mac"
bootstrap/tests/result-options/verify.sh --darwin "$work/mac/oil-cross"
```
