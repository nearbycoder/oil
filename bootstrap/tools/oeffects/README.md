# oeffects

`oeffects` infers the smallest `needs` set for each function in a closed
bundle of freestanding Oil source. It proposes edits, shows which calls
account for each capability and exits without changing files or running
the input. The compiler still checks explicit effects. Removing excess
permissions is optional, and adding permissions deserves review.
Use [`--diff`](#gate-an-edit-against-a-prior-snapshot) to gate a change
to public capabilities against a prior source bundle.

## Try it

Run in Bash from the repository root on Linux x64 or ARM64. The build
destination must be new.

```bash
work=$(mktemp -d)
bootstrap/tools/oeffects/build.sh "$work/oeffects"
printf '%s\n' 'fn main()->unit{greet()}' \
    'fn greet()->unit needs{fs}{write("hello")}' > "$work/example.oil"
"$work/oeffects" --explain main "$work/example.oil" || test "$?" = 1
"$work/oeffects" --all bootstrap/effects.oil
"$work/oeffects" --explain main bootstrap/tools/oindex/examples/readings/{library,main}.oil
```

The first report proposes adding `stdout` to `main` and replacing `fs`
with `stdout` on `greet`. These fields from the two rows explain the
edits. The chain ends at the builtin that requires permission.

```json
[
  {
    "name": "main",
    "chains": {"stdout": ["main", "greet", "write"]},
    "fix": {"byte": 15, "endByte": 15, "expected": "", "replacement": " needs { stdout } "}
  },
  {
    "name": "greet",
    "missing": ["stdout"],
    "excess": ["fs"],
    "via": [{"effects": ["stdout"], "byte": 52, "builtin": "write"}],
    "fix": {"byte": 42, "endByte": 51, "expected": "needs{fs}", "replacement": "needs { stdout } "}
  }
]
```

In the [two-file readings example](../oindex/examples/readings/),
`main` has a `stdout` path through its `on_exit finish(on_exit);`
registration and a `native` path through `summarize` and `format`.
The local value named `on_exit` supplies the cleanup argument.
The example already declares both capabilities and needs no edits.

## Reading an edit proposal

```text
oeffects [--json] [--all | --explain NAME [--file N]] [--] [FILE ...]
oeffects --help
```

JSON is the default. Supply files in compiler order, or omit all paths to
read one bundle on stdin. Use `--` before a leading dash in a path. Pass a
complete bundle without `use` directives. The tool never follows imports.

| Exit | Meaning |
| --- | --- |
| 0 | No changes suggested, or help requested |
| 1 | At least one proposed change, including excess permissions alone |
| 2 | Usage, input or analysis error. Discard any incomplete output |

A completed analysis returns one `oil.effects.v1` object with `ok: true`.
`total` counts all functions and `changes` counts edits. The default
`functions` array includes changed functions and the functions needed to
explain their inferred sets. A clean bundle gives an empty array.
`--all` includes every function, including pure and unused ones.
`--explain NAME` adds the named function, its supporting rows and a
`chains` object on that row. Both options retain the entire edit plan.

Two files can each declare a `private fn helper`. In that case,
`--explain helper` exits 2 with `ambiguous_name` at the second declaration.
Use `oeffects --explain helper --file 1 left.oil right.oil` to select
the helper in `right.oil`. The file index starts at zero. A missing name
or a name absent from the selected file gives `unknown_function`.

* Each row has a `name`, a `file` index into `files`, a file-local
  `byte` at the name, and `declared` and `inferred` arrays in compiler bit
  order. An empty set means pure. Rows follow source order. Only file-local
  functions carry `"private":true`. Key them by `(file, name)` and shared
  functions by name.
* Each inferred capability has one witness in `via`. Follow the same
  capability through the row named by `call` until reaching `builtin`.
  Calls and handlers targeting a file-local function also give `callFile`.
  Use `(callFile, call)` for that step, even when a name occurs twice
  in one `chains` path. The paths themselves remain arrays of names.
  Multiple capabilities can share one site. `byte` points to the call or
  handler name in the row's file. A handler also has `runByte` at the
  first `run` that activates it. The first contributing site in source
  order wins. The tool shares common path suffixes even on long chains.
* A changed row also has `missing`, `excess` and one `fix`. Excess means
  no contributing site needs that permission after the other edits.
  An unchanged function can be necessary evidence for a changed caller.
* Each file has a `path` (null for stdin), combined `start` and length in
  `bytes`. As in [oindex](../oindex/), one LF separates adjacent inputs.
  Offsets count bytes from zero. `endByte` is exclusive.

Treat all fixes as **one proposal** against the exact original inputs.
Keep a stable snapshot, check each row's file and verify that the bytes
in `[byte, endByte)` equal `expected`. An insertion has an empty span,
so matching `expected` alone cannot detect stale input. Apply replacements
in descending byte order within each file on private copies. Run
`oil check --json` on the complete edited bundle and run its tests before
accepting any edit. Review effects on callers outside the bundle, public
contracts and `test_*` eligibility.

## Gate an edit against a prior snapshot

`--diff` compares **each public function** with its previous requirements.
It catches a previously unused permission starting to matter, even if
both versions compile and every `needs` clause stays the same.

```text
oeffects [--json] --diff [--before-files N] [--] BEFORE... AFTER...
```

For two files, run `oeffects --diff old.oil new.oil`. For multiple files,
give the number of paths in the first bundle, then both complete lists in
compiler order. Supply at least one path per side. Use an empty file for
an empty snapshot. Keep inputs stable. Each path occurrence is read once.

The public functions are Oil's `export fn` and functions named in
[`// ovis export NAME` headers](../ovis/#declare-a-surface). The shared
header parser checks the exact name and owning file. A header naming
a `private fn` gives `private_export`. Types and constants have no
effect rows. An ordinary `main` or helper is outside the public surface.
Supply closed bundles without `use`. Run `ovis` separately for project
lock, import and visibility checks.

Try this with the executable and temporary directory from above.

```bash
printf '%s\n' '// ovis export render' \
    'fn render()->unit needs{native,stdin,stdout}{service()}' \
    'fn main()->unit{}' > "$work/api.oil"
printf '%s\n' '// ovis export service' \
    'fn service()->unit needs{native,stdin,stdout}{leaf()}' \
    'fn leaf()->unit needs{native,stdin,stdout}{print(1)}' > "$work/old.oil"
sed 's/print(1)/write("new");let v=read_byte();/' "$work/old.oil" > "$work/new.oil"
"$work/oeffects" --diff --before-files 2 \
    "$work/api.oil" "$work/old.oil" "$work/api.oil" "$work/new.oil" || test "$?" = 1
```

Only `leaf` changed. The gate exits 1 with two regressions. Here is the
first row of `exports`.

```json
{
  "name": "render", "status": "changed", "regression": true,
  "added": ["native", "stdin"], "removed": [],
  "declaredAdded": [], "declaredRemoved": [],
  "chainsChanged": ["stdout"], "missing": [], "impureExport": false
}
```

To verify `stdin` in this example, follow the `via` entry in `after`
containing `stdin` from `render` (file 2, byte 67) to `service` (file 3,
byte 69), then `leaf` (file 3, byte 139 at `read_byte`). The same sites
explain `native`. Compare `stdout` on both sides. The path through
`service` and `leaf` now ends at `write` instead of `print`, both at byte
120 of their respective files. The two public declarations already
covered all three capabilities.

### Reading a comparison

A complete `oil.effects.diff.v1` response has `ok: true`. Check the exit
status **and** `regressions` when deciding whether to accept an edit.

| Exit | Meaning |
| --- | --- |
| 0 | Complete comparison, zero regressions |
| 1 | Complete comparison, at least one export failed the gate |
| 2 | Usage, input or analysis error. Discard incomplete output |

* `files` covers both lists, separated like all other adjacent inputs by
  one LF. The first `beforeFiles` entries belong to the baseline. File
  indices address this single table. Byte offsets are local to the file.
* `before` and `after` contain every public function and the private
  functions needed to follow its witnesses, in source order. Each row
  carries the ordinary name, location, sets and `via` evidence, plus
  `export` (`"oil"`, `"ovis"` or null), `missing` and `excess`. Handler
  sites include `handler` (`defer`, `and_then` or `recover`) and `runByte`.
  The comparison never suggests fixes. It can report commented clauses.
  `beforeOmitted` and `afterOmitted` count other private functions analyzed
  but left out of the evidence. No public rows are truncated.
* `exports` pairs public functions by exact name across files. Rows follow
  current source order, then removals in previous order. `status` is
  `added`, `removed`, `changed` or `unchanged`. Losing visibility counts
  as removal, gaining it as addition. A rename gives both. A missing
  side contributes empty sets. `total` counts rows. Check that it covers
  the intended surface. Two bundles without exports give zero rows.
* `added` and `removed` compare body requirements. `declaredAdded` and
  `declaredRemoved` compare public grants. `missing` lists current body
  requirements absent from the declaration. `impureExport` flags a current
  Oil `export fn` with declared or inferred effects.
* `chainsChanged` lists retained capabilities whose first witness path
  changed in any function name, builtin or handler role. The comparison
  follows each resolved call in its own snapshot, so a change to one
  private helper affects only paths through that helper. File moves,
  offsets and other possible paths do not count. `unchanged` counts
  matches with equal export kind, declarations, requirements and
  witness paths. It makes no claim about runtime behavior or types.
* A row has `regression: true` on removal, any new requirement or grant,
  any current omission or an impure Oil export. Current omissions and
  impurity fail even if present on both sides. `regressions` counts these
  rows once each. A chain change alone, a reduction or a new pure
  function passes. Private helper omissions can appear in the evidence.
  Always check both complete bundles with the compiler.
* Unknown calls, unresolved imports, cycles and other analysis failures
  on **either** side abort the comparison, including in private code.
  Analysis errors give `error.side`, `code` and source location. For
  example, deleting the definition of `leaf` while keeping its call gives
  `unknown_call` on `after`. Scanner, parser, header and reader errors
  retain `oil.index.v1` and the path. No partial comparison is returned.

The two snapshots have separate namespaces and declaration limits.
Together they share the source, token and file limits below. For each
retained capability the analyzer visits callees first and assigns the
same ID to identical witness paths. Shared suffixes stay compact even
when every caller is public.

## How inference works

[The indexer](../oindex/) supplies the scanner, declarations and resolved
sites. An iterative traversal visits callees before callers, including
forward references across files. Each function starts with zero supplied
capabilities for [olint's effect and scope analysis](../olint/effects.oil).
Its callees now carry their inferred masks. This gives the union required
by the body, independent of the original annotations. For example, if a
pure helper declares `fs`, removing that declaration can fix an otherwise
pure caller without granting it filesystem access.

* The [generated builtin table](../olint/builtins.oil) supplies the effect
  bits. Arithmetic, slice descriptions and ordinary constructors can be
  pure. `cell` needs `native`, `read_byte` needs both `native` and `stdin`,
  and `loopback_listen` needs both `local` and `network`. A result type
  alone implies no permission.
* A [cleanup](../../tests/native-cleanup/) such as
  `on_exit finish(read());` counts both the registered call and its
  eager arguments. The witness for the registered call points to
  `finish`. A callback parameter or known non-unit target stops the
  proposal with `invalid_cleanup`.
* [Interpolated](../../tests/native-interpolation/) `print` and `write`
  require `stdout`. The template operation
  `format(start, capacity, f"{try read()}")` requires both `native`
  and `stdout`. Its witness uses `"builtin":"format"`. A call to an
  ordinary function named `format` uses that function's inferred effects.
  The two workspace expressions and every template field contribute
  their own calls, even after a field that can return an error.
* [Generic enum](../../tests/native-enums/) construction is pure.
  A constructor such as `Reading<Stop, bytes>::Found(read())` includes
  the effects of `read`. A bare tag such as `Reading.Missing` introduces
  no call or pattern binding. Its guard and body still contribute
  effects. Known arity and payload mismatches give `invalid_variant`.
  A recovery handler accepting `Failure<bytes>` requires that same
  concrete error type throughout the plan.
* All arguments, record overrides and update bases count. The checker
  inspects both branches, every match guard and arm, both sides of short
  circuits, loop headers and bodies, even for constant conditions or empty
  ranges. An enum payload is visible in its guard and its body. For
  [options](../../tests/option/), the operand of `some` and both arms of
  the match contribute their own effects. For an [option field](../../tests/record-options/),
  the checker also counts effects in each override and the base expression,
  including a base whose optional value is replaced. A final wildcard arm also
  contributes its effects. Only identifiers can witness an effect.
* In a [collection loop](../../tests/native-iteration/visits.oil), the
  optional index and item are visible only inside the body. Iterating
  an array or byte string is pure. A slice loop needs `native` for the
  implicit read, including in `for b in slice(data) {}`. Its witness
  uses `"builtin":"for"` at the `for` keyword. This marks a language
  operation outside the primitive inventory. The source expression and
  body contribute their own effects, including for empty collections.
* In `result<option<T>, u64>`, `T` can be `u64`, `bool` or `bytes`.
  An `ok` arm or `try` binds the option. Only a nested `some` arm binds
  its scalar. In `ok(some(argc()))`, the call requires `args`.
  Constructing `ok(none)` is pure. The analyzer rejects known option
  mismatches and invalid `try` bindings before proposing edits.
* A [native array](../../tests/native-arrays/) occupies one argument.
  In `[read_byte(), argc()][1]`, both calls contribute effects.
  [`array_with(a, K, value)`](../../tests/array-with/) counts all effects
  of evaluating `a` and `value`, including the element being replaced.
  The checked read `array_get(a, i)` counts all effects of evaluating
  `a` and `i`. The checked update `array_set(a, i, value)` also counts
  the replacement, even when the index is out of bounds. For example,
  `array_set([0], 9, argc())` still needs `args`. These operations add
  no capabilities of their own. A visible function or callback with
  the same name takes precedence.
  A `[u64; N]` annotation needs a constant length from 1 through 8. In
  `result<[u64; N], u64>`, the tag leaves room for 1 through 7 elements.
* A fixed array of `option<u64>`, `option<bool>` or `option<bytes>`
  holds 1 through 4 elements. `a[K]` and `array_with(a, K, value)`
  require a constant index. `array_get(a, i)` returns the option inside
  a result. For example, this function needs no capabilities.

  ```oil
  fn relay(a: [option<bytes>; 2]) -> result<option<bytes>, u64> {
      array_get(a, 0)
  }
  ```

  A successful `array_set` returns a copy of the array. Each option
  occupies two words, so the result tag leaves room for 1 through 3
  elements. Both checked operations return the full index on a miss.
  In `array_set([some(0)], 9, some(argc()))`, the replacement still
  requires `args`. The analyzer checks computed lengths, fixed indices
  on known option arrays and known option payload mismatches before
  proposing edits. Use `oil check` for full contextual inference,
  operand types and call limits.
* [Constants](../../tests/const/) supply values for unsigned bounds.
  Signed arithmetic and concrete `i64` fields are pure. Recheck signed
  intervals with the compiler. Constants, records and enums have no
  function rows. Constructing or
  projecting a [generic record](../../tests/generic-records/) adds no
  permission beyond the expressions it evaluates. For a
  [generic option field](../../tests/generic-options/) such as
  `record Box<T>(item:option<T>);`, the payload must resolve to `u64`,
  `bool` or `bytes`. In `Box(item:produce(),..base())`, both calls
  contribute effects even if `produce()` returns `none`.
* A record field can hold `[u64; N]` or `[option<T>; N]`. The latter
  accepts a record parameter or a concrete `u64`, `bool` or `bytes`.
  A fixed array counts as one field. Its elements occupy one word
  each for `u64` and two for options. Records with an array can use up
  to 16 words, or 15 as a result payload. Other records retain the
  limits of eight and seven words respectively. Both layouts allow
  up to eight fields.
* Either side of a result can carry a record specialized with
  `u64`, `bool` or `bytes` arguments. Each arm gets its own field types.
  In this example `try` propagates a `u64` error and binds a route on
  success. The only permission comes from the call to `argc()`.

  ```oil
  record Route<T>(id: u64, stops: [option<T>; 3]);

  fn stop(reply: result<Route<bool>, u64>) -> result<option<bool>, u64> needs { args } {
      let r = try reply;
      array_get(r.stops, argc())
  }
  ```

  A fixed read such as `r.stops[0]` returns the option directly. In
  `Route(stops:array_with(r.stops,0,some(flag())),..base())`, the
  proposal includes effects from both `flag` and `base`.
* [Callback parameters](../../tests/callbacks/) are pure. A receiver
  such as `fn apply(f:fn(u64)->u64)->u64{f(argc())}` still needs `args`,
  and callers inherit it through `apply`. The tool follows bare function
  names and forwarded callback parameters. It checks each named target
  against its inferred effects, so a redundant `needs` clause can be
  removed from an otherwise pure target in the same proposal.
* Constructing a [deferred plan](../../README.md#deferred-effects)
  evaluates its input. A dormant handler contributes nothing to its
  owner. `run` includes service expressions and all handlers in `defer`,
  `and_then` and `recover`, including recovery that may never execute.
  Parentheses and scoped immutable aliases preserve the handler chain.
  Builtins eligible as handlers use the same effects as their direct calls.

## Limits and verification

No partial edit plan is emitted for unresolved calls, handlers, effects,
imports, unsupported plan expressions at `run`, recursive cycles, impure
exports or impure callbacks. A callback target that depends on another
callback receiver, even through a helper or dormant deferred handler,
also stops the plan. The compiler forbids that dependency. Unknown
callback targets and computed callback arguments are rejected. A
declaration spanning files or a changed clause containing a comment
also stops the plan. Analysis errors have `ok: false` and `error.code`.
Scanner, I/O and structural failures retain the shared `oil.index.v1`
schema. Analysis locations use file indices, while reader errors use paths.

This is a source analysis. It can reject valid programs when the shared
resolver cannot determine a field, binding or plan. For example, a field
on the error payload of a recovered plan may remain unresolved. It can
accept partial bodies with unrelated syntax, type, borrow, range,
control-flow or model errors. Always recheck the complete edited bundle.
The [indexer limits](../oindex/#scope-and-verification)
include 2 MiB combined input, 524,288 tokens, 16,384 files and
declarations, and 8,192 nested delimiters. Scope tracking allows 64 live
names. The compiler allows 2,900 plan steps in total and 32 per chain.

Run [verify.sh](verify.sh) with Bash and Python 3.10 or newer. It builds
local stages from [the compiler source](../../oil.oil), builds both
Linux targets and checks their ELF layouts. On x64 set `QEMU_AARCH64`
to a local emulator, or set `QEMU_X86_64` on ARM64, to compare builds
and output bytes across CPUs. The suite applies edits to temporary
copies, rechecks them with the compiler and requires a second analysis
to propose no changes. Repaired readings and cleanup examples run with
`--checked` and verify template output, cleanup order and calls to
ordinary functions and callbacks named `format`.
It runs a repaired `array_set` example to check
evaluation order, unchanged aliases and the full error index. Repaired
option array programs also distinguish zero, false and empty bytes from
absence, and trace the receiver, index and replacement on misses. A repaired
generic record example checks that the override runs before the base
and that clearing the copy preserves the original option. A two-file
example passes `ok(some(text))`, `ok(none)` and a full-width `u64` error
through `try`, with two private producers and a same-named callback.
A second two-file program returns a 15-word route or a record carrying
an optional error message. It checks the repaired program's update,
zero, absent stop, invalid index and error output.
The suite checks every [published signature](../../agent/),
single-permission omissions, shared call graphs, malformed inputs and
the maximum declaration depth. It also checks edits inside nested guards
and option arms, generic record updates and forwarded callbacks, including
refusal of indirect dependencies and impure targets. Comparison tests
check reordered files, paths through two private helpers with the same
name, two compiler-accepted bundles with the same public grants, every
single-permission omission in the builtin inventory, header and analysis
errors, deferred handlers and two 16,384-export graphs with a changed
shared suffix. No primitive probe is executed.

After changing compiler registrations, first refresh the shared
[olint contracts](../olint/#updating-compiler-contracts) and
[builtin inventory](../../agent/#refresh-and-verify). Then run
`python3 bootstrap/tools/oeffects/generate.py --write` to update
[shapes.oil](shapes.oil), which adds arities, handler service signatures
and output labels. Running the generator without `--write` checks for
drift. Building and running the tool itself require no Python.
