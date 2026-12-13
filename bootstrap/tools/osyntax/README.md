# Interpolate text and iterate over collections

`osyntax` translates one source file to native Oil on stdout. Use Python
3.8+ and the Linux compiler. The [manifest example](manifest.oil)
distinguishes a missing passenger count from a reported zero.

```oil
let counts: [option<u64>; 3] = [some(12), none, some(0)];
for i, count in counts {
    match count {
        some(n) { print(f"stop {i} has {n} riders") }
        none { print(f"stop {i} has no report") }
    }
}
```

From the repository root run
`bootstrap/tools/oextend/oextend run bootstrap/tools/osyntax/manifest.oil`
for the combined workflow. To inspect this translation separately,
use the commands below. For a pinned release,
[verify the compiler](../../../docs/releases/v0.3.0.md) first.

```bash
(
    set -eu
    case "$(uname -s)-$(uname -m)" in
        Linux-x86_64) target=linux-x64 ;;
        Linux-aarch64) target=linux-arm64 ;;
        *) exit 1 ;;
    esac
    oil=bootstrap/seeds/oil-$target
    dir=bootstrap/tools/osyntax
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
    "$dir/osyntax" "$dir/manifest.oil" > "$work/main.oil"
    "$oil" check --json --all --checked "$work/main.oil"
    "$oil" build --checked "$work/main.oil" -o "$work/app" --target "$target"
    "$work/app"
)
```

```text
West #0 has 12 riders
West #1 has no report
West #2 has 0 riders
[87][69]
offset 0 = 42
offset 1 = 0
```

## Print or keep an interpolated value

`print(f"{{{name}}} = {value}")` prints braces around the name and adds a
newline. `write(f"{value}")` omits the newline. Both need `stdout`. They
evaluate the fields once from left to right before writing any part of
the message. This also works inside an existing stdout capture.

Each field accepts an Oil expression that `write` accepts, including
`bytes`, `u64` and `i64`. Use a conditional for a boolean, such as
`print(f"open = {if open { "yes" } else { "no" }}")`. Double a literal
brace with `{{` or `}}`. The usual Oil string escapes still apply.
Comments and ordinary quoted strings never start interpolation. Format
specifiers such as `{n:02}` are unsupported.

To keep an immutable `bytes` value, pass the f-string as the last argument
of `format(start, capacity, f"...")`. This expression returns
`result<bytes,u64>` and requires `needs { native, stdout }`.

```oil
fn label(line: bytes, n: u64) -> result<bytes,u64> needs { native, stdout } {
    let name = try format(100, 64, f"{line} #{n}");
    ok(name)
}
```

Reserve `capacity` workspace **cells** starting at `start`, one cell per
output byte. Both arguments and then the fields run once, in order,
before [stdout capture](../../README.md#capturing-stdout) begins. In a
`format` field, `{try lookup(i)}` unwraps a result with a `u64` error.
An error skips the remaining fields and returns that error from
`format`. Bind a fallible value separately before using `print` or
`write`.

On success the capture commits to the workspace and
[`bytes_from_cells`](../../README.md#stable-strings-from-input) copies the
value. Each copy costs its length plus one byte of the process's 8 MiB
arena. Reusing the workspace leaves the copy intact.

| Error | Effect of formatting |
| --- | --- |
| 16 | A caller already has a capture. Its capture stays open. |
| 22 | The requested span is invalid. |
| 27 | The output exceeded capacity. No prefix was committed. |
| 28 | The capture committed but the arena lacks room for the copy. |

A bare f-string cannot reserve scratch space. Use it directly in
`print`, `write` or `format`.

## Iterate in index order

Use `for item in source { ... }` or `for index, item in source { ... }`.
The index starts at zero. The collection expression runs once before the
first iteration. Parenthesize an expression with a block, for example
`for n in (if ready { a } else { b }) { print(n) }`.

| Source | Item | Native operations |
| --- | --- | --- |
| `[10, 32]`, an array variable, field or call | `u64` or a scalar option, including `none` | [`array_get`](../../tests/array-get/) in a loop bounded by the native maximum of eight slots. A miss ends the loop. |
| `bytes(name)` or `"West"` | A byte as `u64` | `len` and `byte_or`. UTF-8 may take several visits per character. |
| `slice(view)` | A byte as `u64`, including zero | A borrow, `slice_len` and `slice_get`. Requires `native`. An invalid or empty view has zero visible bytes. |

The loop body follows Oil's scope and control-flow rules. Use
`break` and `continue` for the nearest loop. Keep writes disjoint from
the borrowed slice for the duration of the loop. The checked compiler
may reject a capture while a borrow is active if it cannot prove
disjointness. Formatting after the loop avoids that conflict.

## Integration and verification

The tool leaves ordinary Oil, including `for i in range(n)`, byte for
byte unchanged. Lower each file separately. Generated temporaries avoid
identifiers in the input. Keep the syntax names `format`, `bytes` and
`slice` and generated operation names such as `array_get` free of
conflicting declarations. The tool rejects a conflicting function or
callback in the same input when it lowers the corresponding form. It
does not load dependencies. Run the native checker on the generated
files for types, effects, binding conflicts, result use and borrows.
Compiler locations refer to those files.

Input and output are each limited to 4 MiB. Generated temporaries count
toward Oil's live slot limit. Lowering errors go to stderr with exit
status 2. Source positions use one-based lines and byte columns.

Run `bootstrap/tools/osyntax/verify.sh` or pass `--oil PATH` for a
specific compiler. The suite checks unchanged source, repeat lowering,
failure diagnostics, checked compilation and native execution on the
host CPU. It tests evaluation order, nested loops, signed and unsigned
limits, capture errors, arena exhaustion and rejection of writes through
a live slice borrow.
