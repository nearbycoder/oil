# oloan

Run this optional pass after `oil check` to find writes through other
descriptors while a [slice borrow](../../tests/borrows/) is in scope.
The freestanding Linux executable uses the [oindex](../oindex/) reader
and resolver. It never executes or edits the input. Running it has no
effect on the compiler, linter or generated program.

## Try it

Run from the repository root with Bash on Linux x64. Use
`bootstrap/seeds/oil-linux-arm64` on Linux ARM64.

```bash
d=$(mktemp -d)
compiler=bootstrap/seeds/oil-linux-x64
"$compiler" build bootstrap/tools/oindex/{scan,declarations,links,buffer}.oil \
    bootstrap/tools/oloan/{scopes,views,report,analysis,main}.oil -o "$d/oloan"
example=bootstrap/tools/oloan/examples/alias.oil
"$compiler" check "$example"
"$d/oloan" --json "$example"
```

The [example](examples/alias.oil) passes the default compiler check. `oloan` exits 1
and reports one `write-during-borrow` at `slice_put`. Both the write
and the first byte of the loan refer to byte 2 of `frame`.

```oil
let tail = subslice(frame, 1, 3);
let alias: slice = tail;
borrow payload = subslice(frame, 2, 2);
let before = try slice_get(payload, 0);
let saved = try slice_put(alias, 1, 42);
let after = try slice_get(payload, 0);
```

The example prints `42` when compiled and run. If the read needs a stable
view, finish the borrowing block before writing, separate the regions
or keep an [immutable snapshot](../../lib/snapshot/). Moving the write
past the final read within the same block still leaves the loan live.

## Comparing with strict borrowing

The compiler's [`--strict-borrows`](../../tests/exclusive/) option rejects
the example too. It checks descriptor origins. `oloan` also compares byte
ranges. For example, these independently created views pass strict
checking, but `oloan` finds an overlap at byte 19.

```oil
enum Item { Data(slice), Count(u64) }

fn main() -> unit needs { native } {
    let s = packed_slice(16, 4);
    borrow view = s;
    match Item.Data(packed_slice(19, 2)) {
        Item.Data(d) if slice_valid(d) { let w = slice_put(d, 0, 1); }
        Item.Data(d) { let w = slice_put(d, 1, 2); }
        Item.Count(n) {}
    }
}
```

Change 19 to 20 and both writes are clear. Conversely, strict checking
can reject sibling subslices with a shared source even when their byte
ranges are disjoint. Neither check proves that memory is stable.

## Check a bundle

```bash
"$d/oloan" --deny-unknown bootstrap/tests/borrows/packet.oil
"$d/oloan" bootstrap/lib/snapshot/{snapshot,reuse}.oil
printf '%s\n' 'fn f(s:slice)->unit{borrow view=s; external(s)}' | "$d/oloan"
```

Pass files in compiler order, including dependencies. The reader inserts
one LF between files. It skips `use` directives without opening any
additional paths. Omit all files to read stdin. JSON is the default.
The full invocation is `oloan [--json] [--deny-unknown] [--] [FILE ...]`.
Use `--` before a leading dash in the first filename. `--help` gives
the synopsis.

| Exit | Meaning |
| --- | --- |
| 0 | No conflicts, or help. Review any unknowns. |
| 1 | At least one conflict, or an unknown with `--deny-unknown`. |
| 2 | Option, input, structural, limit or I/O error. |

The packet example is clear. The snapshot example deliberately writes
the borrowed payload through its parent. Its computed scratch cell writes
also produce unknowns. The stdin example reports an `unknown-call` and
exits 0 by default. Adding `--deny-unknown` changes its exit to 1 and
leaves the report identical.

## What the pass checks

- A local `borrow` starts after its initializer and lasts to the closing
  brace of that block. A borrowed parameter lasts throughout the body.
  Nested blocks inherit loans. Sibling branches and subsequent statements
  outside the block do not inherit its local loans.
- An enum payload is visible throughout its guard and arm body. When a
  match tests a direct constructor such as `Item.Data(s)` or a chain of
  local aliases of it, the matching slice payload retains the original
  view of `s`. A payload from an opaque enum still has an identity for
  loans and writes within that arm.
- Each named binding has a declaration token. Chains of ordinary `let`
  aliases, optional annotations, whole-expression parentheses and nested
  `subslice` calls retain their original root. An alias can predate or
  follow the loan. Inline subslices work on either side.
- [Fixed arrays](../../tests/native-arrays/) contain unsigned words.
  The pass keeps `[u64; N]` together and skips internal commas when
  locating call arguments. It checks calls in every element, including
  unselected elements of a read and both the original and replacement
  expressions in [`array_with`](../../tests/array-with/). The compiler
  checks lengths and index bounds. An array read used as a slice offset
  counts as a computed offset.
- A literal `slice_put` index selects one byte. A computed index can
  select any byte of its target view. Decimal offsets and lengths allow
  disjoint half-open intervals to be skipped even on a parameter with
  an unknown base address. An empty view cannot conflict. When bounds
  are dynamic, a shared root can produce a conservative conflict.
- Independently constructed `packed_slice` views can overlap. Known
  workspace addresses also allow comparison with `packed_set`,
  `packed_put_word`, `put_cell`, `packed_copy`, `packed_read` and
  `packed_remove`. One cell spans eight bytes. Comparisons use the
  possible destination span, including the requested count for a read.
- A direct call taking a possibly overlapping slice is an `unknown-call`
  for a plain slice parameter, a generic parameter or an unresolved
  callee. Supplying the declaration lets the pass recognize a checked
  `borrow` parameter in that position. Read primitives and view
  construction are allowed. Nested arguments are checked independently.
- A [callback](../../tests/callbacks/) signature accepts ordinary slices
  and cannot declare a borrow parameter. Passing a possibly overlapping
  argument in a slice position gives `unknown-call`. For example, in
  `fn apply(f:fn(slice)->slice,x:slice)->slice{borrow v=x; f(x)}`,
  strict checking rejects `f(x)`. The pass marks the missing contract.
  It cannot infer a write from the call to a pure callback.
- A write to an unrelated-looking parameter or a value returned by a
  helper can still alias the loan. If the relationship cannot be
  established, the pass emits `unknown-alias`. A named result and its
  direct aliases still share an identity even if the producer is opaque.

## JSON contract

A completed analysis has `schema: "oil.loan.v1"` and `ok: true`. Check
`status` (`conflict`, `unknown`, or `clear` in descending priority),
`loans`, `conflicts`, `unknowns` and `count` (total diagnostics). Each
file records `path` (null for stdin), combined `start` and byte length
`bytes`. Diagnostics appear in call-token order, then argument order.

- `kind` is `conflict` or `unknown`. Each entry has a `code`, `message`
  and `evidence`. One witness per argument is selected, preferring
  `same-root`, then `packed-overlap`, then `unknown`. Ties use the most
  recent live loan.
- The primary range selects the operation name. `file` indexes the files
  array. `byte` and exclusive `endByte` are zero-based file offsets.
  `combinedByte` includes the file start. `line` and `column` count from
  one in bytes. `argument` counts from one. `argumentSpan` gives the
  argument's half-open **combined** byte range, including nested syntax.
- Related ranges use the same six location fields. `owner` is the
  enclosing function, `borrow` the loan name, `root` its original binding
  and `scopeEnd` the closing brace. `binding` identifies the accessed
  name's declaration when present. `accessRoot` is its root or the inline
  producer. `parameter` points to a resolved callee's corresponding
  parameter, possibly in another file. For indirect calls it points to
  the callback parameter whose signature specifies the argument types.
  Uncertain relationships can add `accessOrigin` or `borrowOrigin`
  pointing to an opaque producer.

Option errors use `oil.loan.v1`. Input and scope errors use the shared
`oil.index.v1` error object with `ok: false` and `error.code`. A stream
failure can leave partial output.

## Limits and verification

This is a local, lexical check. A conflict describes a possible write,
including unreachable code and operations that might fail at runtime.
A clear result cannot guarantee stable memory. The pass does not trace
callee bodies back to callers, prove separation of different parameters,
evaluate arithmetic, follow hidden workspace effects or model every
native primitive. A borrow parameter constrains only that descriptor.
Calls without a recognized slice argument can still affect the workspace.
Branches, loop-carried values, result payloads, enums returned by helpers,
deferred handlers and callback or generic return values can hide aliases.
Locally bound values from such expressions get a new identity.
The pass cannot prove how they relate to
earlier bindings. Use the compiler for syntax, type, range and escape
checks. The reader accepts partial bundles.

The [indexer limits](../oindex/README.md#scope-and-verification) apply,
including 2 MiB of combined source, 524,288 tokens and 8,192 nested
delimiters. The pass accepts up to 64 simultaneous names per function
and 8,192 pending control headers. The compiler can exhaust its slots
sooner for multiword types.

Run `bootstrap/tools/oloan/verify.sh` with Bash and Python 3. Each run
uses a private temporary directory. The suite builds a local compiler
from source, compares its two tool images with the host seed's builds,
validates both ELF layouts, checks example programs and runs the alias
example. Tests include exact source locations, 168 interval combinations,
array element, guard and callback diagnostics against strict checking,
scope boundaries, unknowns, malformed input, large reports and nesting limits.
Set `QEMU_AARCH64` on Linux x64 or `QEMU_X86_64` on Linux ARM64
to a local user-mode emulator for second-seed byte comparisons, compiler
checks on both hosts and identical tool reports and exits on both targets.
