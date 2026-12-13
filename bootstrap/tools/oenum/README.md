# Generic enum payloads

`oenum` specializes generic enums into [native Oil enums](../../tests/variants/README.md).
Use Python 3.8+ in a checkout. Each distinct ordered argument list gets one
nominal type. Constructors and matches keep their source evaluation order.
The Linux seed checks and builds the generated Oil.

In [example.oil](example.oil), the same declaration carries a numeric
measurement and a boolean status.

```oil
enum Reading<T> { Value(T), Fault(bytes), Missing }

fn sample(enabled: bool) -> Reading<u64> {
    if enabled { Reading.Value(42) } else { Reading.Missing }
}
```

The function result supplies `u64` even on the missing path. A local
`let status = Reading.Value(true);` infers `Reading<bool>`. Both specializations
can use the same pattern spelling. In `match status`, the binding in
`Reading.Value(flag) if flag { ... }` has type `bool`.

## Run on Linux x64

From the repository root, use a fresh directory and verify the
[v0.3.0 release hash](../../../docs/releases/v0.3.0.md). The commands
below extract the tagged seed independently of any local compiler changes.

```bash
set -euo pipefail
dir=bootstrap/tools/oenum
work=$(mktemp -d)
oil="$work/oil"
git show v0.3.0:bootstrap/seeds/oil-linux-x64 > "$oil"
echo "9d170bb3cf6ca7c0ce54491c93477d49f28b9bd3886fb7f5c93c371fd31a3362  $oil" | sha256sum -c -
chmod +x "$oil"
"$dir/oenum" "$dir/example.oil" > "$work/main.oil"
"$oil" check --json --all --checked "$work/main.oil"
"$oil" build --checked "$work/main.oil" -o "$work/example" --target linux-x64
"$work/example"
"$dir/verify.sh" "$oil"
```

The program prints

```text
42
offline
no data
ready
```

For multiple files, supply all inputs explicitly. For example,
`oenum --out-dir NEW types.oil service.oil main.oil` resolves the files
together and preserves their distinct basenames. Pass the outputs to
the seed in the same order. The tool leaves imports in place and keeps
private helpers local to each file. It does not follow imports or update
project locks. `NEW` must be a new directory.

## Type selection

- Declare one to four distinct uppercase type parameters, each used as a
  complete payload. An enum has one to eight uppercase variants. A variant
  has one parameter, a fixed payload type, or no payload. Write `Missing`,
  `Reading.Missing`, and `Reading.Missing { ... }` without parentheses.
  The native representation uses a boolean payload for a payload-free tag.
- Supply `u64`, `bool`, `bytes`, `slice` or an earlier nongeneric record.
  Normal native limits apply, including seven words per variant payload,
  six when the enum is inside a result. A record can carry multiple fields.
  Nested enums, generic records as payloads, and type variables in place
  of concrete enum arguments are unsupported.
- Spell out every argument in a parameter, local annotation or return type.
  The expected type can also come from a call argument, a typed result
  arm, or an earlier branch. Matching uses the subject type. Guards and
  wildcards use native Oil syntax.
- For a one-parameter enum, a constructor carrying that parameter can
  infer it from a literal, local, record constructor or direct call with
  a known return type. Inference proceeds in source order within a block.
  When the payload leaves a parameter unknown, annotate the binding or
  qualify the variant with every argument, e.g. `Reading<bytes>.Missing`.
  The tool also accepts `::` in place of `.` on generic enum variants.
- The tool reserves identifiers beginning with `Oenum_` in a program
  with generic enums. For example, `Reading<u64>` becomes
  `Oenum_7_Reading_3_u64`. The lengths keep names distinct when identifiers
  have underscores. The tool emits instances sorted by argument list at
  the template's location. An unused template emits no declaration. Input
  with no generic enum declarations passes through byte for byte.

For two parameters a constructor can receive its full type from a
function return, even when only one side has a value.

```oil
enum Either<A, B> { Left(A), Right(B) }

fn flip(x: Either<u64, bytes>) -> Either<bytes, u64> {
    match x {
        Either.Left(n) { Either.Right(n) }
        Either.Right(text) { Either.Left(text) }
    }
}
```

To construct the input without context, write
`let input = Either<u64, bytes>.Left(42);`.

## Diagnostics and verification

A lowering error exits 2 with empty stdout. A source diagnostic gives
the original path and zero-based UTF-8 byte offset on stderr.
For example, `let x = Reading.Missing;` gives
`cannot infer enum type arguments for Reading`. A duplicate variant,
unused type parameter, wrong argument count or incompatible explicit
pattern also fails during lowering.

Always check the emitted files. Native diagnostics use positions in those
files. On Linux x64 with the v0.3.0 seed and `check --json --all --checked`,
omitting a required fallback gives `missing match arm` and an eight-word
record payload gives `invalid variant payload type`.

[verify.sh](verify.sh) accepts an optional compiler path and defaults to
the checkout's Linux host seed. [The tests](verify.py) exercise deterministic
output, private helpers across files, result arms and `try`, folds, guards,
records and slices. They check rejected source offsets, missing arms,
incompatible nominal types and a borrowed slice escaping through a variant.
