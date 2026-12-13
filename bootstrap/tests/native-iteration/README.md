# Native collection loops on Linux

Use `for item in source` or `for index, item in source` with the development
Linux compiler. The [route example](visits.oil) iterates over a record
field, a literal, a function result and a borrowed slice.

```oil
fn main() -> unit needs { stdout } {
    let counts: [option<u64>; 3] = [some(12), none, some(0)];
    for i, count in counts {
        write(i);
        write(" ");
        match count {
            some(n) { print(n) }
            none { print("missing") }
        }
    }
}
```

The output distinguishes a missing value from zero.

```text
0 12
1 missing
2 0
```

The source expression runs once before either loop name is in scope.
Each visit binds the next item and optionally its zero-based `u64` index.
Both names expire with the body, which must return `unit`. The usual
[break and continue rules](../loop-control/) apply. A `continue` advances
once, including inside a `match` arm. A `break` exits the nearest loop.

| Source | Item | Visits |
| --- | --- | --- |
| `[u64; N]` | `u64` | All 1–8 elements |
| `[option<T>; N]` for `u64`, `bool` or `bytes` payloads | `option<T>` | All 1–4 elements, including `none` |
| `bytes` | `u64` in 0–255 | One per byte, so `"é"` yields 195 and 169 |
| Ordinary or borrowed `slice` | `u64` in 0–255 | Every visible byte, including zero. Invalid and empty views have no visits. |

A slice loop requires `native` and borrows the source for the body.
Keep all writes disjoint from the view. Use [`--checked`](../helper-lifetimes/)
to check tracked writes, including calls through helpers. Leaving the loop
ends its implicit borrow. An enclosing borrow keeps its original scope.

The compiler infers the source type. Immediately after `in`, the spellings
`bytes(expr)` and `slice(expr)` explicitly select that type. Use these
wrappers for nonliteral strings and slices shared with
[osyntax](../../tools/osyntax/). If you need [oarray](../../tools/oarray/)
for additional array types, run osyntax first to translate collection
loops before oarray replaces arrays with records.

The compiler checks a fixed array's exact index range. It saves two
slots for the index and limit plus the source and current item within
the 64-slot local limit. An optional element consumes two slots. A byte
string or slice loop uses four slots altogether. The compiler measures a
byte string once. Indexing the saved string or array takes constant time
per visit. Counted `for i in range(n)` and `fold` keep their existing syntax.

## Verify

From the checkout root on Linux, run `bootstrap/tests/native-iteration/verify.sh`.
An optional argument selects a directory containing rebuilt compilers named
`oil-linux-x64` and `oil-linux-arm64`. The runner builds both targets and
executes each available host's own programs. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to exercise both compilers and compare their images.

The suite runs ordinary, `--checked` and `--checked --reachable` builds.
It compares the native example and its osyntax translation with
[expected output](visits.out), covers every array width and option presence
pattern, and tests evaluation order, nested jumps, callback scope, result
use, loan lifetimes and the last local slot. Rejections must identify the
original source byte, line and column and leave no executable or map.

When Linux ARM64 execution and the Apple silicon seed are available, the
suite also runs the macOS compiler and its four checked programs through
the Linux ARM64 syscall adapter. This does not test macOS hardware.
