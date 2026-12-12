# Typed results on Linux and Apple silicon

The self-hosted compiler checks both arguments of `result<Success, Error>`.
[decoder.oil](pass/decoder.oil) parses one-digit coordinates such as
`"7,2"`. It returns a `Point` on success or a named error carrying the
byte offset. For example, `"9,"` produces `ParseError.ExpectedDigit(2)`.

```oil
record Point(x: u64, y: u64);
enum ParseError { ExpectedDigit(u64), ExpectedComma(u64), TrailingInput(u64) }

fn decode(input: bytes) -> result<Point, ParseError> {
    let x = try digit(input, 0);
    if byte_or(input, 1, 0) != 44 { err(ParseError.ExpectedComma(1)) } else {
        let y = try digit(input, 2);
        if len(input) > 3 { err(ParseError.TrailingInput(3)) } else { ok(Point(x, y)) }
    }
}
```

Here `digit` returns `result<u64, ParseError>`. Either `try` can forward
the same error even though `decode` has a different success type.

## Checking

- A return type, function parameter or annotated local supplies the expected
  pair for `ok(value)` and `err(problem)`. This context flows through
  parentheses, `if` branches, `match` arms and fold initializers. A fold
  body gets its accumulator's type. Forward calls work too.
- Without a result context, constructors keep their original numeric
  meaning. Write `let s: result<bool, bytes> = ok(true);` when the error
  type would otherwise be unknown. An ordinary `let s = decode(input);`
  retains the full type of the call.
- `result` is exactly `result<u64, u64>`. Other pairs are distinct even
  when their active payloads or storage layouts coincide. The compiler checks
  both types at calls, returns, bindings, branch joins and fold updates.
- Match both `ok(value)` and `err(problem)` exactly once, in either order.
  Each binding has its own payload type and lives only inside that arm.
- `let value = try operation();` evaluates the operand once. On success
  it binds the success payload. On error it skips the rest of the
  **innermost block**. Every propagated error must have exactly the error
  type of that block's final result. This also applies when the block's
  type is inferred. As with numeric results, omit a type annotation on
  the `try` binding itself. [blocks.oil](pass/blocks.oil) shows propagation
  inside a fold.

A borrowed slice cannot escape inside either payload. The
[mixed example](pass/borrow.oil) places a borrowed parameter between
two differently typed results and propagates either error without
copying the borrowed descriptor into the return value.

## Representation and limits

Each payload may be `u64`, `bool`, `bytes`, `slice`, a declared enum of at most
seven words, or a nongeneric record of up to seven words. An [enum carrying a
record](../variants/pass/typed.oil) uses one of those words for its own tag.
Records retain their field range checks. A [fixed array](../array-set/)
of one through seven unsigned words can be the success payload when
the error type is `u64`, as in `result<[u64; 3], u64>`.
With a plain `u64` error the success can also be
[`option<u64>`, `option<bool>` or `option<bytes>`](../result-options/).
After `try`, match both arms of the remaining option. An option cannot
be the error payload.
Nested results, direct range arguments such as `result<u64[1..=9], bool>`,
`unit` and eight-field record payloads are rejected. Only the built-in
result type takes parameters here. [Generic functions](../parametric/) infer
type variables from either payload. Exports and syscall adapters retain
their existing numeric result interface.

The first payload word stays in rax on x64 or x0 on ARM64. The result tag
always has its own register (rcx or x1), so every payload word keeps all
64 bits. Additional fields, including an enum's own tag, follow the result
tag. A result occupies one tag slot plus the wider payload's word count,
up to eight live slots. The 16-word parameter budget excludes the outer
result tag. Specialized results and nominal types share the compiler's
8,192-entry parameter type table. Plain numeric results use no table entry.

## Run

On Apple silicon, use `bootstrap/tests/typed/run.sh bootstrap/seeds/oil-macos-arm64`
from the repository root. The native compiler verification also runs these tests.

From `bootstrap/` on Linux x64, rebuild into a fresh temporary directory.
The runner executes every [positive example](pass/), compares stdout and
checks the [rejection messages](fail/expected.tsv) for both `check` and
`build`. A rejected build must leave no image.

```sh
tmp=$(mktemp -d)
./seeds/oil-linux-x64 build oil.oil -o "$tmp/oil"
./tests/typed/run.sh "$tmp/oil"
```

With `QEMU_AARCH64` set to the emulator path, also cross-compile, rebuild
on ARM64 and compare the two ARM64 compilers byte for byte.

```sh
"$tmp/oil" build oil.oil -o "$tmp/arm" --target linux-arm64
"$QEMU_AARCH64" "$tmp/arm" build oil.oil -o "$tmp/again"
cmp "$tmp/arm" "$tmp/again"
./tests/typed/run.sh "$tmp/oil" linux-arm64
./tests/typed/run.sh "$tmp/again" linux-arm64 "$QEMU_AARCH64"
```
