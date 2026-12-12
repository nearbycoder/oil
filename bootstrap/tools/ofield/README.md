# Propose a record field edit

`ofield` proposes a replacement for one explicit boolean or unsigned integer
literal in a labeled record constructor or update. It uses
[oindex](../oindex/) to resolve the field inside a named function, then
prints a guarded byte edit. The freestanding Oil tool never writes a file
or runs the input program.
For several edits at once, [obatch](../obatch/) uses the same
[snapshot](snapshot.oil) and [field selection](select.oil) modules.

## Example

From the repository root on Linux x64, use a private copy of the
[record update example](../../tests/updates/pass/preserve.oil). On Linux
ARM64 choose `oil-linux-arm64`.

```sh
work=$(mktemp -d)
seed=bootstrap/seeds/oil-linux-x64
tool="$work/ofield"
bootstrap/tools/ofield/build.sh "$tool"
cp bootstrap/tests/updates/pass/preserve.oil "$work/app.oil"
snapshot=$("$tool" snapshot "$work/app.oil")
"$seed" check --json "$work/app.oil"
"$tool" propose "$snapshot" revise Sample elapsed 8 4 "$work/app.oil"
```

In `revise` the proposal changes `Sample(elapsed: 8, ..if keep { ... })`
to use `elapsed: 4`. Every byte of the base expression stays in place.
Other uses of `Sample.elapsed` in the file are outside the selected function.

## Selection and checks

```text
ofield snapshot FILE...
ofield propose SNAPSHOT FUNCTION RECORD FIELD OLD NEW FILE...
```

Supply the complete, ordered source list. Use stable copies and capture
the snapshot before checking the original program. As in
[orepair](../orepair/), the snapshot is the lowercase SHA-256 digest of
the concatenated `path NUL contents NUL` pairs. It includes the exact path
spellings. Each invocation reads each supplied path once. Use distinct
regular files. Repeating an input, even through a symlink or hard link,
gives `duplicate_file`.

Use a bare `FUNCTION` for a unique name, including a unique private helper.
If two inputs declare `private fn make`, a bare `make` gives
`ambiguous_declaration` even when only one body contains the requested
label or `OLD`. Use `FILE_INDEX:FUNCTION` to choose one declaration.
For example, with `types.oil left.oil right.oil` in that order, `1:make`
selects the definition in `left.oil` and `2:make` selects the one in
`right.oil`. The JSON `function` echoes the complete selector.

Indices start at zero and count empty inputs. Use decimal digits without
leading zeros. An index outside the supplied list gives `usage`. A missing
function in the selected file gives `function_not_found` with no fallback.
A qualified function must fit entirely in that file (`split_function`).
Shared functions spanning files still accept a unique bare name.
Record and field names stay unqualified.

* The function and record names must each select one declaration. The
  named field must have exactly one explicit label for that record in
  the function, including nested expressions. Two matches are ambiguous
  even when only one equals `OLD`.
* The tool checks that the selected call has distinct labels and either
  all fields or a final `..base`. It skips projections, inherited fields,
  positional arguments, comments, strings and labels on other records.
* `OLD` must match the entire operand token exactly. Calls, reads, grouped
  literals and larger expressions are ineligible. Both literals must match
  the declared field type. Use `true` or `false` for a boolean, or decimal
  digits with no redundant leading zeros for an unsigned integer.
  A proposal must change the literal.
* For `u8`, `u16`, `u32` and `u64`, both literals must fit the
  [declared width](../../tests/narrow/) and any inclusive range.
  For example, `u8[2..=10]` permits 2 and 10. Either literal outside
  this interval gives `out_of_range`. A declaration such as
  `u8[2..=256]` gives `invalid_range` even when both literals fit in a byte.
  Each endpoint must be one decimal literal. A named constant, arithmetic
  expression or parenthesized value at either endpoint gives
  `unsupported_bound` and no edit. The compiler evaluates these expressions.
  Other fields with literal bounds remain eligible.

## Applying a proposal

A successful `propose` exits zero with one `oil.field.v1` JSON object.
It contains `status: "proposed"`, the supplied `snapshot`, `function`,
`record`, `field` and exactly one element in `edits`.

1. Confirm the selection and both literal spellings against your request.
   Recompute the snapshot over the complete ordered source list and
   require an exact match. Resolve `file` only within that list.
2. Compare the file's raw SHA-256 digest with `sha256`. Require
   `0 <= byte < endByte <= file length` and an exact match between
   `source[byte:endByte]` and the UTF-8 bytes of `expected`.
3. In a private copy replace that half-open byte range with the UTF-8
   bytes of `replacement`. Check, build and test the complete candidate
   before accepting it. [verify.py](verify.py) demonstrates these checks.

A refusal exits 2 with `status: "rejected"`, a `reason` and an empty
`edits` array. Scanner and parser failures return the original
`oil.index.v1` error object and exit 2. Neither response authorizes an edit.

## Limits

Field checks are local. Only the compiler can check the full program,
including the base type, other operands and effects. The tool assumes an
explicit file list and does not follow imports, update a lock file, or
lock paths against concurrent changes. Keep paths and contents stable
through verification and application.

The limits are 2,048 files, UTF-8 paths up to 4,096 bytes each,
2 MiB of source including a synthetic LF between files, 2,700,000 bytes
including snapshot framing, and the [indexer's limits](../oindex/),
including 524,288 tokens. Synthetic separators are excluded from digests.

Run [verify.sh](verify.sh) with Python 3. On Linux set `QEMU_AARCH64`
or `QEMU_X86_64` to the other target's user-mode emulator to verify both
seeds. The tests independently compute digests, apply edits to temporary
copies, recheck, build and execute the candidates, and exercise refusals
for ambiguous owners, malformed indices and aliased inputs.
