# oloan

Run this optional pass after `oil check` to find writes through other
descriptors or workspace addresses during a [slice borrow](../../tests/borrows/).
The freestanding Linux executable uses the [oindex](../oindex/) reader
and resolver and the [olint builtin inventory](../olint/builtins.oil).
It never executes or edits the input. Running it has no
effect on the compiler, linter or generated program.

For [collection loops](../../tests/native-iteration/), the pass treats
a recognized slice source as an implicit borrow from the start of the
body to its closing brace. Reports point at the `for` keyword. Use the
explicit `slice(expr)` loop wrapper for an opaque producer. The pass
reserves one additional binding slot for a possible implicit loan.

For [`on_exit`](../../tests/native-cleanup/), the pass visits arguments
at registration and checks each outer call in reverse order before the
block's loans expire. A later borrow can therefore conflict with an
earlier registration. A borrow in a completed inner block has expired.
The pass checks each lexical block once. A possible earlier `try` or
loop jump can make a cleanup's incoming capture uncertain.

## Try it

Run from the repository root with Bash on Linux x64. Use
`bootstrap/seeds/oil-linux-arm64` on Linux ARM64.

```bash
d=$(mktemp -d)
compiler=bootstrap/seeds/oil-linux-x64
"$compiler" build bootstrap/tools/oindex/{scan,declarations,links,buffer}.oil \
    bootstrap/tools/olint/builtins.oil \
    bootstrap/tools/oloan/{scopes,views,report,writes,capture,analysis,main}.oil -o "$d/oloan"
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
the example too. It checks descriptor origins and known byte ranges.
In this example both checks follow the slice through the guarded enum
arm and identify a write to byte 19 of the workspace.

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
  workspace addresses also allow comparison with the raw writes below.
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

### Slice fields and record updates

The pass follows a descriptor through positional and labeled constructors,
local copies, projections and updates. It uses declaration order for
positional arguments, including when an option occupies two words.
For example, the update below retains `p.b` and replaces only `a`.

```oil
record Pair<T>(a: T, b: T);
fn main() -> unit needs { native } {
    let p = Pair(packed_slice(14, 4), packed_slice(30, 4));
    let r = Pair(a: packed_slice(22, 4), ..p);
    borrow v = r.a;
    let old = packed_set(16, 66);
    let overlap = put_cell(3, 66);
}
```

Byte 16 belongs to the original field and lies outside the loan. Cell 3
writes bytes 24 through 31 and overlaps the replacement at bytes 24 and
25. A computed replacement address can leave both writes uncertain.
The pass never assumes the old span still applies to a replaced field.

A literal boolean can select an `if` arm. When either arm can run,
each field keeps any span both arms agree on. Two fields keep a shared
descriptor identity when both arms establish that alias. Other fields
can vary independently. A known option, result or enum tag can select
an unguarded match arm. A successful `try` can carry the `ok` payload.
A matching guard, an opaque helper result or a changing fold can leave
the selected span unknown. The pass still checks writes in every arm.
It accepts [generic enum](../../tests/native-enums/) qualifications with
`.` or `::`, including empty variants. A simple helper returning a single
constructor can supply a known span through its first unguarded match
arm when that arm returns the payload unchanged.

### Writes through helpers

While a loan is live, the pass follows ordinary calls to possible
writers in the supplied bundle. For example, `relay(14)` writes byte
15, inside `[14,18)`. Changing the argument to 17 selects byte 18
and clears the report.

```oil
fn main() -> unit needs { native } {
    borrow view = packed_slice(14, 4);
    let changed = relay(14);
}
fn relay(p: u64) -> u64 needs { native } { store(wrap_add(p, 1)) }
private fn store(at: u64) -> u64 needs { native } { packed_set(at, 33) }
```

The index resolves file-private names and forward references. A pure
callback parameter can shadow a writer. Each helper gets its own names,
with actual arguments substituted by position. The pass follows slice
descriptors, decimal offsets and widths through immutable locals and
parameters. It recognizes a single unshadowed `wrap_add` of two bounded
values per expression. Operands and sums must fit in 0 through 33,554,432.
Direct matching `ok`, `err`, `some` and enum constructors can supply
payloads. Record arguments carry their fields into the helper, including
bounded scalar offsets such as `item.pos`.

A helper's own loans are counted and checked once in its body. If its
only reference in the bundle is a direct call from `main` and the helper
is not exported, the pass uses the caller's arguments for that check.
For example, given `let buf = packed_slice(14, 4);`, calling the following
helper with `edit(buf, 2)` produces a conflict at `put_cell`. Calling it
with `edit(buf, 3)` is clear. With both calls present the relationship
is unknown.

```oil
fn edit(borrow view: slice, dest: u64) -> unit needs { native } {
    let changed = put_cell(dest, 33);
}
```

A direct `ok` or `err` argument carries its payload into the matching
arm of a result parameter. A binding can also extract a slice from a
pure helper whose entire body constructs an enum. For example, suppose
`wrap` returns `Packet.Data(subslice(input, 0, 4))`. In a match on
`wrap(buf)`, a first arm of `Packet.Data(s) { s }` keeps the exact
span of that subslice. This requires a known byte span, the same enum
and variant, no guard and a body that returns the payload unchanged.

An argument expression runs before the parameter loan starts and can
still write during an existing caller loan. A simple `defer(handler, x)`
stores the plan. The pass follows the handler at `run`, with `x` first
and the service arguments following it. A composed or unresolved plan
gives `unknown-call` at `run`. A missing declaration can also give
`unknown-call` even with no slice arguments.

### Raw workspace writes on Linux

The pass checks these destinations for unshadowed primitives. Cell
`i` covers bytes `[8*i, 8*i+8)`. For example, a loan of bytes
`[14,18)` overlaps both `read_cells(1,1)` and `bytes_to_cells("!",2,1)`.
Either write is disjoint at cell 3. A read can be short or fail. The
requested range is the possible write span even when only a prefix
changes. A computed address or count gives `unknown-alias` unless the
pass can rule out overlap.

| Operation | Destination argument | Possible writes |
| --- | ---: | --- |
| `packed_set`, `packed_put_word` | 1 | 1 or 8 bytes |
| `packed_read`, `packed_remove`, `packed_copy` | 1 | Byte count in argument 2, or 3 for copy |
| `packed_dir_read`, `packed_dir_read_at`, `packed_dir_scan` | 2 | Byte capacity in argument 3 |
| `put_cell` | 1 | 1 cell |
| `read_cells`, `cwd` | 1 | Cell count in argument 2 |
| `local_read`, `file_read`, `file_read_at`, `dir_read`, `dir_read_at`, `read_link` | 2 | Cell count in argument 3 |
| `file_info`, `file_info_at`, `packed_file_info_at`, `packed_file_info_in` | 2 | 16 cells |
| `packed_usage_in` | 2 | 6 cells |
| `local_poll` | 1 | Only the third cell in each of up to 18 triples |
| `bytes_to_cells` | 2 | One cell per text byte, bounded by argument 3 |
| `format` with an interpolated argument | 1 | One cell per formatted byte, bounded by argument 2 |
| `capture_end` | 1 of `capture_begin` | One cell per captured byte, bounded by the begin capacity |

For text and [stdout capture](../../README.md#capturing-stdout), a known
empty payload or overflow leaves the destination unchanged. A literal
uses its decoded UTF-8 byte length. An unknown payload can still be
disjoint when the entire capacity lies outside the loan. Source ranges
for file, stream and stdout output are reads. Pixels and immutable
strings have separate storage.

For [interpolated output](../../tests/native-interpolation/), the pass
counts literal UTF-8 bytes, escapes, doubled braces and literal decimal
or string fields. Dynamic widths use the capacity bound. A `format`
operation leaves a caller's capture unchanged. Calls in its fields
still run before formatting and receive their own checks. The lexical
walk includes fields a failed `{try ...}` might skip. A user-defined
`format` without an interpolated argument follows ordinary call rules.

The pass records a local `capture_begin` even before a borrow starts.
It counts direct `write` and `print` calls (including the numeric and text
aliases), `emit_byte`, `write_cells` and `packed_write`. A print adds one
newline. Only `capture_end()` copies into the workspace, so only loans
live at that call participate. A helper can end a capture started by
its caller. The pass evaluates the destination and capacity at the
begin, so names in the helper cannot change them. It carries the
accumulated length into the helper when the arguments cannot affect
stdout. It inspects up to 128 argument tokens for that decision.

After a call declaring `stdout`, the length can be uncertain. A helper
also declaring `native` could replace the capture. Unresolved calls,
`run`, nested begins, loops and conditional pairing can also obscure
the destination. An end without a known begin gives `unknown-alias`
for a live nonempty loan.

## JSON contract

A completed analysis has `schema: "oil.loan.v1"` and `ok: true`. Check
`status` (`conflict`, `unknown`, or `clear` in descending priority),
`loans`, `conflicts`, `unknowns` and `count` (total diagnostics). Each
file records `path` (null for stdin), combined `start` and byte length
`bytes`. Ordinary diagnostics appear in call-token order, then argument
order. Delayed calls appear at block exit in reverse registration order.
Their spans still select the original call names.

- `kind` is `conflict` or `unknown`. Each entry has a `code`, `message`
  and `evidence`. One witness per argument is selected, preferring
  `same-root`, then `packed-overlap`, then `unknown`. Ties use the most
  recent live loan.
- The primary range selects the operation name. `file` indexes the files
  array. `byte` and exclusive `endByte` are zero-based file offsets.
  `combinedByte` includes the file start. `line` and `column` count from
  one in bytes. `argument` counts from one. `argumentSpan` gives the
  argument's half-open **combined** byte range, including nested syntax.
- For a helper write, the primary range selects the invoking call
  during the loan. Both argument fields are null. `effectSite` locates
  the underlying operation or unresolved call, possibly in another file.
  `destinationSpan` gives the combined range of the destination expression
  when available. In the example these select `relay`, `packed_set` and
  `at`, respectively. At most one additional witness follows the ordinary
  argument diagnostics for a call, using the same evidence and loan
  priority, then the first operation visited. An unresolved call without
  a specific argument also has null argument fields.
- For `capture_end()`, both argument fields are null. When the begin
  is known, `accessRoot` points to `capture_begin` and `destinationSpan`
  gives the combined range of its first argument. A caller's begin can
  occur later in the source than the helper's end. When the begin is
  unknown, `accessRoot` points to the end call and the span is absent.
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

## Coverage on the ownership probes

With the Linux compiler at `7482e197`, strict checking and `oloan` agree
on all 87 [ownership probes](../../tests/ownership-probes/). Native x64
and ARM64 under QEMU produced identical traces and diagnostics. Ordinary
execution establishes which writes changed the bytes seen by a live loan.

| Ordinary execution | Strict checking | `oloan` |
| --- | --- | --- |
| 46 mutations through overlapping byte ranges | 46 rejected | 46 `packed-overlap` conflicts |
| 4 required alias conflicts | 4 rejected | 4 `same-root` conflicts |
| 37 stable controls | 37 accepted | 37 clear |

Both default mode and `--deny-unknown` exit 1 on all 50 mutations and 0
on all 37 controls. Neither reports an unknown. Strict checking now
rejects all seven mutations it accepted at `23f4159c`. The diagnostics
point to the same operation in 41 programs, including `capture_end` for
both overlapping captures, `run` for the deferred write and `poke` for
the record, enum and guard cases.

In the other nine conflicts, strict checking points to the call to
`edit` and `oloan` points inside its body. For example, in
`slice.result-overlap`, a fresh slice inside `ok` overlaps the first
argument. The compiler reports `edit` at byte 738. The pass follows the
argument into the match arm and reports `slice_put` at byte 189. Moving
the destination from byte 14 to 18 clears both reports.

The [interval matrix](../../tests/loan-intervals/) and a second version
that forwards each operation through two helpers each gave 2,588 conflicts
and 4,182 clear controls per target. Neither version produced unknowns.

With the Linux compilers at `3225f800`, the [record suite](../../tests/loan-records/)
checks 174 ordinary executions against both loan samples and the final
workspace bytes. `oloan` flags all 84 mutations at the marked writes and
clears 90 stable controls. Strict checking rejects the same 84 writes.
The [field probes](../../tests/field-spans/) give 11 conflicts, three
clear controls and 15 unknowns. The separate escaped alias example
prints 66 and reports a shared root. Two strictly accepted programs
replace a field at a computed address. One observes the old field's
write and the other stays stable. Both give `unknown-alias`.

## Limits and verification

This is a lexical check. A conflict describes a possible write,
including unreachable code and operations that might fail at runtime.
A clear result cannot guarantee stable memory. A borrow parameter
constrains only that descriptor. Supply all callers when using the
single-call check. An exported helper, additional reference, indirect
use or missing caller leaves its parameters unspecialized. The reader
accepts partial bundles. Branches, loop-carried values, general arithmetic,
arena reuse and other helper returns can hide aliases. Use the compiler
for syntax, type, range and escape checks.

The [indexer limits](../oindex/README.md#scope-and-verification) apply,
including 2 MiB of combined source, 524,288 tokens and 8,192 nested
delimiters. The pass accepts up to 64 simultaneous names per function
and 8,192 pending control headers. The pass reserves 76,304 cells for
caller inputs, four per saved call plus eleven per parameter. Calls
that do not fit keep the ordinary parameter check. Helper expansion
allows 64 nested calls and 8,192 shared lexical frames. Each expanded
body costs its token count plus one against a budget of 4,194,304 per
bundle. A cycle on a possible write path or an expansion beyond these
limits supplies an unknown witness. The compiler can exhaust its slots
sooner for multiword types.

Compound values use a stack of 128 frames and a pool of 67,000 cells
shared with saved argument values. A record or tag takes one cell plus
eleven per field or payload. Copies share storage. Reaching either
limit leaves the affected value opaque. Chains of plain `subslice`
calls use the separate delimiter stack.

Run `bootstrap/tools/oloan/verify.sh` with Bash and Python 3. Each run
uses a private temporary directory. The suite builds a local compiler
from source, compares its two tool images with the host seed's builds,
validates both ELF layouts and runs the alias example. It checks ten
local captures at the last committed byte and the first untouched byte.
Strict checking rejects the mixed output example at `capture_end`. Its
ordinary build observes the last cell change from 0 to 65 while the
next cell stays at 0.

Three further programs exercise a helper ending its caller's capture.
In ordinary builds the commit changes the borrowed byte from 65 to 33,
even when a failed nested begin leaves the original capture active.
Strict checking rejects both calls to `finish`. The separate `oloan`
pass reports a conflict for the simple overlap and `unknown-alias`
for the nested case. The adjacent control passes and stays at 65.
Tests include exact source locations,
168 interval combinations, raw destination edges and gaps, all generated
ownership probes, scope boundaries, unknowns, malformed input, large
reports and nesting limits. The suite also compares array element, guard
and callback diagnostics with strict checking. [The helper matrix](helper_intervals.py)
builds and executes 6,770 ordinary cases with reordered parameters,
checks the two loan samples and destination readback against the original
byte oracle, and checks the invoking call and underlying write locations.
Set `QEMU_AARCH64` on Linux x64 or `QEMU_X86_64` on Linux ARM64
to a local user-mode emulator for second-seed byte comparisons, compiler
checks on both hosts and identical tool reports and exits on both targets.
The verifier compares each marked program with the strict compiler
and both `oloan` modes. Run
`bootstrap/tests/ownership-probes/verify.sh --both --exact --verbose`
with the same emulator setting to reproduce the executable traces and
fail on any mutation that passes strict checking.
