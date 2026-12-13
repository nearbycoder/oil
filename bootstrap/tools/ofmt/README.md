# ofmt

Format one freestanding Oil module or fragment from stdin. The executable
is built entirely from Oil and uses Linux system calls. It never opens a
source file or changes one in place.

## Build and use

Run from the repository root in Bash on Linux x64. Use
`oil-linux-arm64` on Linux ARM64. Choose a fresh executable path on
every build, as the compiler refuses to replace an existing file.

```bash
mkdir -p out
bootstrap/seeds/oil-linux-x64 build --must-use --strict-borrows \
    bootstrap/tools/ofmt/{io,lex,groups,layout,main}.oil -o out/ofmt-cli
printf '%s' 'fn main()->unit needs{stdout}{print("Oil")}' | out/ofmt-cli
```

The output has a final newline.

```oil
fn main() -> unit needs { stdout } {
    print("Oil")
}
```

Use separate paths for input and output. Redirecting both to the same
file can truncate it before the formatter reads the first byte.

```bash
out/ofmt-cli < bootstrap/smoke.oil > out/example-formatted.oil
out/ofmt-cli --check < out/example-formatted.oil
bootstrap/seeds/oil-linux-x64 check out/example-formatted.oil
```

## Agent interface

| Invocation | Standard output | Exit status |
| --- | --- | --- |
| `ofmt` | Formatted source | 0 on success |
| `ofmt --check` | Empty | 0 for canonical input, 1 if formatting would change it |
| `ofmt --json` or `ofmt --check --json` | One `oil.fmt.v1` JSON object | Same as `--check` |
| `ofmt --edits` | A JSON report including whitespace edits on success | Same as `--check` |
| `ofmt --compact` | Compact Oil with line comments removed | 0 on success |
| `ofmt --compact --json` | One `oil.compact.v1` token map | 0 on success |

Add `--width N` to a formatting mode to wrap lists, function signatures and
conditions at a soft limit of N bytes per line. The default is 96.
Use a decimal integer from 40 through 240 without leading zeros. Flags
can appear in any order and each can appear once. For example, use
`ofmt --width 80` to format and `ofmt --check --width 80` to verify.

Use `--crlf` in a formatting mode to normalize line endings to CRLF, including
the final newline. Both bytes count toward the output limit. Line
width excludes the terminator. For example, `ofmt --crlf --json` checks
for CRLF and reports the first changed byte in the original input.

Formatting errors exit 2. Plain modes send diagnostics to stderr. JSON
mode reports errors on stdout. Invalid options print usage to stderr,
leave stdout empty and exit 2 even if the write returns an error.
A broken pipe can still terminate the process via `SIGPIPE`.
The formatter validates the entire input and output size before emitting
source. An OS write failure can leave partial output.

For the one-line function above, `--json` returns status 1 and prints

```json
{"schema":"oil.fmt.v1","ok":true,"changed":true,"inputBytes":43,"outputBytes":56,"byte":9,"line":1,"column":10}
```

A successful `oil.fmt.v1` report includes `inputBytes`, `outputBytes` and
`changed`. When changed, `byte` is the zero-based offset of the first
difference in the original input. It can equal the input length when
only the final newline is missing. Line and byte column start at 1.
Coordinates use LF boundaries.

Failed reports have `ok: false`, `code` and `message`. Source errors
(`input`, `lex` or `groups`) include coordinates. An output size error
(`output`) includes `limit`, and a system call error (`io`) includes
`errno`. Reports omit source text, even for non-UTF-8 comments or literals.

### Applying edits

`--edits` implies `--json`. It adds a sorted `edits` array to successful
reports. Each edit replaces the half-open byte range `[start, end)`
in the **original** input with `text`, which contains only spaces or
line endings. Work from the last edit to the first when patching in
place. An equal start and end indicates insertion. An empty string
deletes a gap. Canonical input has an empty array.

For example, the edits for `a+b` without a final newline are

```json
[{"start":1,"end":1,"text":" "},{"start":2,"end":2,"text":" "},{"start":3,"end":3,"text":"\n"}]
```

Edits cover whole changed gaps between tokens, including any leading
and trailing whitespace. Byte offsets work with non-UTF-8 inputs.
There is at most one edit per gap, so a report may be larger than the
formatted output limit. The formatter streams the array after validating
the full source and layout.

### Compact source for agent input

Use `--compact` on a disposable copy. **It deletes all line comments.**
Keep the original for editing and review. Feeding the compact bytes to plain
`ofmt` restores readable layout, but cannot recover comments or positions.
The [format-cost study](../../../bench/agent/format-cost/) measures the
effect of this projection on a fixed sample and explains how removing
comments affects the comparison.

```bash
out/ofmt-cli --compact < bootstrap/smoke.oil
out/ofmt-cli --compact --json < bootstrap/smoke.oil
```

The first command writes Oil. It keeps token order, names, decimal spellings
and entire quoted literals, including spaces and `//` inside strings. One
space separates adjacent words or numbers and keeps operators distinct.
For example, `let n: option<u64> = none;` becomes `let n:option<u64> =none;`.
Joining `> =` into `>=` would lose a token. An existing `>=` stays intact.
This matters during an edit. In `u64>==ok(none)` the lexer sees `>=` then
`=`. In `u64> ==ok(none)` it sees `>` then `==`. The two mistakes have
different compiler diagnostics. Likewise, `/ /`, `: :` and `f "text"` stay
separate. In `print(f"  // { a + b } ")`, compact mode produces
`print(f"  // {a+b} ")`. Both spaces before the slashes and the space
after the closing brace are part of the output string.
Output ends with exactly one LF, even for empty or comment-only input.
Repeating `--compact` gives identical bytes.

The second command writes only an `oil.compact.v1` JSON map. Run both
commands on the same input bytes. For example, `printf 'x //why\n + y'`
compacts to `x+y` followed by LF and produces this map.

```json
{"schema":"oil.compact.v1","ok":true,"inputBytes":12,"outputBytes":4,"tokens":[[0,0,1,0,1],[1,9,10,1,2],[2,11,12,2,3]]}
```

Each row is `[ordinal, inputStart, inputEnd, compactStart, compactEnd]`.
Ordinals start at zero per file and follow the native compiler's lexer.
For example, `..=` has three rows. Byte offsets start at zero and ends
are exclusive. Comments, whitespace between tokens and EOF have no rows.
An [interpolated string](../../tests/native-interpolation/) has rows for
`f"`, each literal run, each field brace, every token in the field and the
final quote. Doubled braces end a literal run. For `f""` the opening marker,
empty text and closing quote each get one byte so the rows never overlap.
Both colons in `Choice::Left` have their own rows. To translate
a diagnostic within a token, find the row containing its compact file
offset and add `offset - compactStart` to `inputStart`. In the example,
the `y` at byte 2 maps to input byte 11. For imports, use each file's
own map. Regenerate the map after changing the source.

For a nonempty diagnostic span, translate the exclusive `endByte` by
mapping the last included byte and adding one. For an empty span, use
the translated start for both ends. For a parameter span in
`check --json --detail`, use the declaration's file. Format and compact
each file separately so file-local functions keep their visibility.

Compact mode accepts only `--json` as a companion, in either order.
It exits 0 on success or 2 on failure. The same input, output, token and
nesting limits apply. The formatter validates the entire source and
compact size before streaming the map in 64 KiB chunks. The map can be
larger than the source. Failures use the error fields described above
with schema `oil.compact.v1` and omit `tokens`.

## Layout and limits

- Keep the spelling of identifiers, numbers, literals and operators.
  In formatting mode, preserve comments and placement. Normalize line endings
  to LF by default, removing terminal CR bytes from line comments.
- Preserve spaces, escapes, doubled braces and literal `//` text in
  `print(f"…")`, `write(f"…")` and `format(start, capacity, f"…")`.
  Format expressions inside braces as Oil, including nested strings,
  blocks, comments and `{try expression}`. Keep [cleanup registrations](../../tests/native-cleanup/)
  such as `on_exit done(n);` in place and keep ordinary `on_exit(n)` calls intact.
- Put each sibling import such as `use math;` on its own line. Keep the
  input order and duplicates. Formatting stdin never resolves imports.
- Give `private fn pick<T>(a: T, b: T) -> T` the same separation as
  other functions. Keep comments between `private` and `fn` in place.
  A function, parameter or local can still be named `private`, as in
  `let private = private(20);`.
- Keep constants in declaration order, including those mixed with records
  and enums. Write `const HEADER: u64 = 2 * WORD;` and preserve grouping
  in expressions such as `CAPACITY - (HEADER + WORD)`. If the initializer
  would exceed the width, wrap after `=` and then after binary operators
  as needed. Long bounds such as `u64[HEADER..=CAPACITY - WORD]` can
  expand onto indented lines.
- Keep the type and length together in a short [native array](../../tests/native-arrays/)
  such as `[u64; WIDTH]`. The semicolon separates the type from the length.
  Semicolons inside element blocks still end statements. Keep index reads
  tight after names, calls, blocks and literals, including nested reads
  such as `[a[0], flip(a)[1]][WIDTH - 1]`. A comment before an index moves
  the index to an indented continuation. Lengths and indexes use constant
  expression wrapping. Literal elements use ordinary expression layout.
- Format nominal records as `record Point(x: u64, y: u64[0..=10], on: bool);`.
  Keep field access tight after any expression, as in `p.x`, `shift(p).y`
  or `Point(1, 2, true).on`. When wrapping a declaration, count its final
  semicolon. When wrapping call arguments, count the projected field.
- Label each explicit field in a labeled constructor, as in
  `Point(y: 2, on: result < limit, x: 1,)`. Record updates end with
  a base expression, as in `Point(y: 2, ..old)` or `Point(..old,)`.
  Close gaps between the dots and the base while preserving comments.
  Keep the optional trailing comma and the written evaluation order.
  The base runs last even when every field has an override.
- Keep enum payloads attached to their variants, as in `Move(Point)`,
  `Data(bytes)` and `Region(slice)`. Put each variant on its own line
  when the indented list exceeds the target width or contains comments.
  Attach [generic enum](../../tests/native-enums/) parameters and arguments,
  as in `enum Choice<L, R>` and `Choice<u64, bytes>::Right(text)`.
  Preserve the written qualifier in constructors and patterns.
- Start each match arm on a new line. Keep an enum guard with its
  binding, as in `Value.Number(n) if n != 0 {`. Long predicates can wrap
  after `if`, `&&` or `||`. Keep guarded arms and fallbacks in source order.
  Align a final `_ { ... }` with the named arms, even with a comment
  between `_` and the opening brace. The wildcard binds no payload.
  In `Value.Number(_)` the underscore remains a payload name.
- Preserve `u8`, `u16`, `u32`, `u64`, `i8`, `i16`, `i32` and `i64` as written.
  Attach explicit bounds to the type in fields, parameters, bindings and
  return values, as in `u8[1..=127]` or `u64[0..=255]`. Treat `..=` as a
  single operator.
  Keep a leading minus attached in `i8[-128..=-1]` and `delta: -2`.
  Keep spaces around subtraction, as in `row.delta - 1`.
  A comment inside the brackets moves the bounds onto indented lines.
  The same words can also be ordinary identifiers, as in `u16(packet.u8)`.
- Attach type parameters to the function or record name, as in
  `fn first<T, U>(a: T, b: U) -> T` or `record Pair<T>(x: T, y: T);`.
  Preserve an optional trailing comma and wrap the two lists independently.
  Keep type arguments together in annotations such as `let p: Pair<u64> = Pair(1, 2);`.
  Calls and constructors infer their type arguments. Comparisons in
  expressions such as `Pair(x: a < b, ..flags)` keep their spaces.
- Keep typed results together as `result<Header, DecodeError>` or
  `result<T, E>` in signatures and annotations. The comma separates payloads
  inside the type, so it never splits a surrounding parameter list. A comparison
  such as `result < limit` keeps its spaces. For an assignment, prefer
  `let r: result<bool, bytes> = ok(true);`. If the input joins the
  closing angle and equals sign as `>=`, the formatter preserves that
  single token. A checked update can bind `result<[u64; N], u64>`.
  When the line cannot fit through `array_set(`, the call moves to
  an indented line after the assignment. Its arguments wrap independently.
  Use `borrow data: slice` and `borrow view = data;` for
  a read-only parameter and local binding.
- In `let r: result<option<bytes>, u64>= ok(some("sample"));` the inner
  `>` ends the option and the outer `>=` also starts the initializer.
  At width 40, `ok(some("sample"));` moves to the next line as a unit.
  The formatter counts the closing parentheses and semicolon when a
  call has no comma or comment where it can wrap. A nested call with
  several arguments can still break at its own opening parenthesis.
- Format option annotations as `option<bytes>`, including concrete fields
  such as `record Row<T>(data: T, caption: option<bytes>);`. Keep an explicit
  reset such as `Row(caption: none, ..old)` in place. Put `some(value)` and
  `none` match arms on separate lines in either order. Locals and field
  labels named `some` or `none` keep their usual spacing.
- Write a callback parameter as `f: fn(u64, bool) -> bytes`. Its argument
  types wrap independently of the enclosing parameters. The width budget
  includes the callback's return type and any following comma.
- Format propagation as `let x = try run(plan, first, second);`. Leave
  a space before a parenthesized operand, as in `let x = try (read());`.
  A function named `try` keeps ordinary call spacing in other contexts.
- Indent blocks by four spaces. Put `break;` and `continue;` on their own
  lines inside loops. Keep empty blocks compact. Wrap comma
  lists and boolean conditions around a soft 96-byte target. Long strings,
  comments and indivisible expressions can exceed that width.
- A nonempty block or comment inside a nested argument puts each argument
  of an enclosing comma list on its own line. A single-argument wrapper
  around that list can stay attached to it.
- Function headers budget for the return type including any bounds, the
  `needs` list and the opening brace when deciding whether to wrap parameters.
  A single parameter can break onto a new line. Empty parameter lists stay
  compact.
- A comment after an operator indents the next operand by one level.
  A parenthesized continuation keeps that indent through nested
  blocks and releases it at the matching parenthesis. An `if` or `match`
  continued after `=`, `>=` or `try` keeps the indent through the last
  branch, including across comments and wrapped conditions.
- Accept at most 2 MiB each of source and formatted output, 1,048,576
  tokens including comments and 2,048 nested delimiter pairs. Each checked
  bound is independent. Inputs fitting these budgets can still exceed
  [compiler limits](../../README.md#implementation-boundaries).
- Check lexical boundaries, supported escapes and paired delimiters.
  The formatter handles partial source fragments. Run `oil check` on the
  complete program for grammar, name, type and effect errors. Syntax
  exclusive to the hosted compiler is outside this formatter's scope.

## Verification

Run `bootstrap/tools/ofmt/verify.sh`. The script uses Bash, Python 3 and
`readelf` for testing. It builds the formatter for both targets with
`--must-use` and `--strict-borrows`. For emulated execution
set `QEMU_AARCH64` on Linux x64 or `QEMU_X86_64` on Linux ARM64 to a
user-mode emulator path.

The suite compares tokens with an independent lexer, checks idempotence
across the bootstrap source tree in both modes and tests input, output
and nesting limits. Compact tests compare token maps to an independent
lexer and check that inserting comments leaves the projection unchanged.
It compiles a sibling import before and after formatting, checking the
success and error paths of a two-service plan with `try` and bounded integers.
The [protocol example](../../tests/const/protocol/) checks a four-module
build with shared constants in arithmetic, field ranges and return bounds.
The [private functions example](../../tests/private-functions/) checks
that two modules keep their own callbacks and generic helpers. Error
cases map compact diagnostics back to the original and formatted files,
including array length and index errors and the argument and parameter
spans of private generic calls, mismatched arrays and nested `array_set`
calls passed to another module.
It also checks generated programs, multi-file model replays and byte-identical
rebuilds of the compiler and formatter in both modes. Copies stay in memory
or a temporary directory.

The record tests check typed bindings, constructors, field access and a
record-valued fold. With an emulator, both freshly rebuilt Linux compilers
build six source variants of the [checked updates](tests/array-set.oil),
the [evaluation trace](../../tests/array-set/update.oil) and the
[optional success examples](../../tests/result-options/) for each Linux target.
The suite checks identical images per target and runs the compact builds.
It also checks six layouts of the [cleanup and interpolation example](tests/native.oil),
the [ticket formatter](../../tests/native-interpolation/tickets.oil) and
[imported enum matches](../../tests/native-enums/pass/imports/) with
`--checked`. The tests compare compiler token counts and verify the order
of field evaluation and registered calls in stdout.
The [nested array reads](tests/arrays.oil),
[array window](../../tests/native-arrays/window.oil),
[unsigned integer example](tests/unsigned.oil),
[signed widths](../../tests/signed-narrow/samples.oil),
[typed examples](../../tests/typed/pass/),
[record updates](../../tests/updates/pass/),
[generic records](../../tests/generic-records/pass/),
[options](../../tests/option/pass/),
[option fields](../../tests/record-options/pass/),
[guarded matches](../../tests/match-guards/pass/),
[enum wildcards](../../tests/wildcards/pass/) and
[packet decoder](../../tests/portable/packet.oil) also check identical
executables and expected stdout after formatting with inserted comments,
narrow widths and CRLF. Set `OIL_REFERENCE` to the absolute path of the reference
compiler to run the record program's test before and after formatting.
Set `OIL_SEED` to a record-capable native compiler's absolute path to
compare the executable bytes produced from both versions.

For an optional comparison, pass two formatter binaries to
`python3 bootstrap/tools/ofmt/tests/benchmark.py old-ofmt new-ofmt`.
The script checks output equality before timing, shuffles the two commands
in every round and reports wall-time medians in argument order. The default
is 13 rounds with process startup and pipe I/O included.

### Typed syntax performance check

Adding result delimiters and match-arm detection initially increased the
median for formatting the compiler from 8.63 to 8.80 ms in a 31-round
Linux x64 run. The layout pass now reuses each token's kind and closing
state across indentation and line-break decisions.

A fresh 51-round run pinned both processes to the same CPU. The formatter
from `0519a7a` took 9.059 ms on the 215,623-byte compiler and the one from
`a9cc6f9` took 8.521 ms. Generated functions took 24.239 and 22.779 ms,
respectively. A single large literal took 2.423 and 2.438 ms. The UTF-8
sample took 2.413 ms in both builds. These are local medians with
identical output checked on each run. The timings include process startup
and pipe I/O. They do not measure the compiler's own execution speed.
