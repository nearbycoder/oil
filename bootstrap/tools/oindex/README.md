# oindex

Read a freestanding Oil program, navigate its declarations and references,
and plan symbol renames. The executable is written in Oil and uses Linux
system calls. It never executes or modifies the input program.

## Build and try it

From the repository root, use Bash with a new destination path. On an ARM64
machine use the `oil-linux-arm64` seed.

```sh
mkdir -p out
bootstrap/seeds/oil-linux-x64 build \
    bootstrap/tools/oindex/{scan,declarations,links,query,buffer,json}.oil \
    bootstrap/tools/olint/builtins.oil bootstrap/tools/oindex/{rename,main}.oil -o out/oindex
out/oindex --help
out/oindex --name lex bootstrap/oil.oil
out/oindex --calls --locals --name main bootstrap/effects.oil
out/oindex --arguments --refs cost bootstrap/smoke.oil
out/oindex --unresolved --deps main bootstrap/effects.oil
out/oindex --refs update bootstrap/models/fixed.oil bootstrap/models/counter.oil
out/oindex --graph bootstrap/smoke.oil
out/oindex --impact cost < bootstrap/smoke.oil
out/oindex --path main cost bootstrap/smoke.oil
out/oindex --position 0 1 4 bootstrap/smoke.oil
out/oindex --rename update tick bootstrap/models/{fixed,counter}.oil
out/oindex --rename-position 0 1 9 quantity bootstrap/smoke.oil
printf 'fn cost(x:u64)->u64{x}\nfn total()->u64{cost(3)}' | out/oindex --at 39
```

Pass files in compiler order. Include imported sources explicitly.
The indexer skips `use NAME;` directives and reads only the paths supplied.
Each pair of files has one synthetic LF between them. With no files, the
tool reads stdin. Use `--` before a path beginning with a dash. A literal
`-` after `--` is a filename.

## Choosing a query

Use `--help` alone to read the usage, limits and coordinate conventions as
JSON. Use a [rename query](#planning-a-rename) on its own. For navigation,
choose one optional output modifier, then optionally
`--unresolved`, `--arguments` and `--locals` in that order, then at most
one selector, followed by paths. With no selector the response contains
every declaration.

| Output modifier | Additional data |
| --- | --- |
| `--calls` | Resolved references in each declaration, including nested calls, callbacks, nominal types, fields and variants |
| `--external` | All of the above plus unresolved names with a null target, including builtins |
| `--graph` | Whole-bundle `edges` array with one row per distinct source and target pair. Takes no selector. |

`--unresolved` adds an `unresolved` array in order of first reference.
Within the selected declarations, each unresolved name has a total
`sites` count, a distinct `callers` count and a `first` site with caller
ID, kind and location. Builtins are included. This is a dependency
inventory, so an entry alone is no evidence of a missing definition.
Combine with `--external` to inspect individual sites. With `--refs`,
only the queried name is counted. Incompatible with `--graph`.

`--arguments` implies `--calls`. It also works with `--external` and
`--refs`, and is incompatible with `--graph`. Direct calls gain a combined
exclusive `callEnd` after the closing parenthesis, plus `arguments` with one
`[start, end)` combined byte span per argument. Spans run from the first
token through the last, keeping interior comments and whitespace. Empty
lists give `[]`. A missing argument around a comma gives `null` in that
slot. A single trailing comma after an argument adds no slot.
Record constructors include the label and colon in each labeled
argument's span, in source order. In a record update, the final span
includes both dots and the base expression. Callbacks, match patterns, type annotations
and field references have neither field.

`--locals` includes sites of `let` and `borrow` bindings, `for` and `fold` variables,
accumulators, and `ok`, `err`, `some` and enum pattern bindings. Function parameters
are always included. The rename selectors also resolve local reads.

| Selector | Result |
| --- | --- |
| `--name NAME` | Exact declaration name |
| `--prefix TEXT` | Declarations beginning with TEXT |
| `--effect CAP` | Functions declaring this capability in `needs` |
| `--refs NAME` | Callers and only their references to NAME, including unresolved names |
| `--deps NAME` | Named roots and every transitively referenced declaration |
| `--impact NAME` | Named roots and every transitive caller |
| `--path FROM TO` | A shortest chain of resolved dependencies, with evidence for each step |
| `--cycles` | Declarations in recursive dependency groups, including self-calls |
| `--unreachable` | Declarations outside the combined dependency closure of main, runnable tests, exports and models |
| `--at BYTE` | Definition referenced under a zero-based combined byte offset, or its enclosing declaration |
| `--position FILE_INDEX LINE COLUMN` | Same cursor query using file-local coordinates from a location or compiler diagnostic |

All identifier selectors are case-sensitive. `--deps` and `--impact`
include `distance`, the minimum number of edges from a root. They retain
source order and terminate even on cycles. An empty match is successful.
For `--at` the `cursor.kind` is `definition`, `reference`, `external`,
`enclosing` or `outside`. An unresolved call or a position outside all
declarations selects no definition. Comments and literals inside a function
select their enclosing function.

For `--position`, files start at 0 (stdin is 0). Lines and byte columns
start at 1. LF starts the next line. Every other byte counts as one
column, including CR, tabs and UTF-8 continuation bytes. The position after the
line's contents addresses its LF or EOF. An absent file or a position past
these boundaries gives `invalid_position` on exit 2. Coordinates are decimal
with at most seven digits, a file index up to 16,383 and line and column
up to 2,097,153.

`--path` returns declaration IDs in traversal order in `path`. Each entry
in `steps` has `from`, `to`, `kind` and the reference's `location`. The
selected declarations stay in source order and carry their `distance`
from the start. Breadth-first search breaks ties by source order of roots
and sites. Equal endpoints yield a single ID if present. A missing endpoint
or disconnected pair yields empty arrays.

`--cycles` groups mutually reachable declarations using the same links as
`--graph`. For each match, `component` is the smallest declaration ID in
its group and `componentSize` is the group's size. `cyclicComponents`
counts such groups, including singletons only if they have a self-edge.
Use `--calls --cycles` to see the sites, including calls outside a group.
This structural query is useful for partial source and callback loops.
It does not imply the compiler accepts recursion.

`--unreachable` reports each assumed entry point's ID, name, location and
kind (`main`, `test`, `export` or `model`) in `entryPoints`. An exported main
or runnable test appears once as `main` or `test`. The `reachable` count
includes those roots and all their transitive dependencies, including
callbacks. The declarations array contains the remainder, even if they
call each other. With no entry points every declaration matches. Treat
this as a bundle-level result. Missing files or callers outside the bundle
can change it.

Even in a library without `main`, [oproject](../oproject/#tests) calls
functions whose names start with the exact prefix `test_` and whose
signatures take no arguments, declare no effects and return `bool`.
Helpers used only by these tests are reachable. A `test_` function with
an invalid signature gets a failed test row without a call, so the
prefix alone does not make it an entry point.

## File-local functions

A plain `fn` or `export fn` is shared across the bundle. A `private fn`
is visible only in its own input file. Two files may each declare a
private helper with the same name. A duplicate in one file or a collision
with a shared declaration in either order gives `duplicate_declaration`.
The modifier through the closing brace must stay in one file
(`split_private_function`). A private `main` is invalid (`private_main`).
The word `private` still works as a function, parameter or local name.

Try the [native example](../../tests/private-functions/) with both
definitions of `adjust` in the same query.

```sh
files=(bootstrap/tests/private-functions/{main,right,left}.oil)
out/oindex --refs adjust "${files[@]}"
out/oindex --path right pick "${files[@]}"
out/oindex --rename-position 1 5 33 increase "${files[@]}"
```

The two callback sites have different `target` IDs. The path follows
`right` through its own `adjust` to its own generic `pick`. A direct call,
callback, deferred handler or model hook in a file without a visible
definition remains unresolved. `--unreachable` treats a private `test_`
function as a helper, so it needs a caller to be reachable.

Name queries can match multiple declarations. Use the file and ID to
distinguish them. A name-only rename of either repeated name fails with
`ambiguous_name`. The cursor above selects the callback in `right.oil`
and edits just that reference and its definition. The new name may be
another file's private helper or unresolved call. A shared declaration
or a call that would become bound in the same file blocks the rename.

## Navigating constants

The [protocol example](../../tests/const/protocol/) uses checked unsigned
constants for frame lengths. Supply the files in dependency order.

```sh
protocol=bootstrap/tests/const/protocol
out/oindex --refs WORD "$protocol"/{units,frame,checksum,main}.oil
out/oindex --impact HEADER "$protocol"/{units,frame,checksum,main}.oil
out/oindex --rename CAPACITY FRAME_SIZE "$protocol"/{units,frame,checksum,main}.oil
```

A `const` declaration includes `type` and `value` strings. For example,
`const HEADER: u64 = 2 * WORD;` has value `"2*WORD"`. The index preserves
the expression, dropping comments and spaces. Its `bodyStart` points to
`=` and `end` follows the semicolon.

Reads in initializers, range bounds and function bodies have kind `const`
and contribute dependency edges. A rename leaves same-named field labels,
projections and enum variants alone. For partial bundles the indexer links
known names in either declaration order. Use `oil check` to enforce
declaration order, evaluate expressions and check arithmetic and bounds.

## Native fixed arrays

Pass the constants module first in the [two-file example](examples/arrays/main.oil).

```sh
files=(bootstrap/tools/oindex/examples/arrays/{width,main}.oil)
out/oindex --arguments --locals "${files[@]}"
out/oindex --refs LAST "${files[@]}"
out/oindex --rename WIDTH SIZE "${files[@]}"
```

The parameter and return of `rotate` retain their declared lengths as
`[u64;WIDTH]` and `[u64;(LAST+1)]`. Lengths in signatures and local
annotations, literal elements and indices such as `pair[LAST]` contribute
ordinary `const` references. A cursor on `LAST` selects its definition
in [width.oil](examples/arrays/width.oil).

In `rotate([0, inc(40),], inc)` the literal occupies one argument. The
first `inc` links to a call and the second to a callback. Both still refer
to the function while the local array named `inc` is being initialized.
Renaming that local changes its definition and the later indexed read.

In `array_get(array_with(a, 1, value,), offset(),)`, `--arguments --refs array_get`
shows two arguments. The [checked read](../../tests/array-get/) and
[immutable update](../../tests/array-with/) have null targets unless a
visible function or callback takes precedence. A private function affects
only calls in its own file. Callback parameters are local bindings.
`--impact offset` follows the call in the index expression. Renaming a
helper to `array_get` where it would capture the read gives `rename_conflict`.

The [checked update example](examples/arrays/checked.oil) uses the same
constants file. Follow the three arguments in source order or trace a
length through the success payload of `relay`.

```sh
files=(bootstrap/tools/oindex/examples/arrays/{width,checked}.oil)
out/oindex --arguments --refs array_set "${files[@]}"
out/oindex --impact replacement "${files[@]}"
out/oindex --calls --name relay "${files[@]}"
```

`array_set(receive(original), offset(i), replacement(),)` has three
argument spans. Its target is null unless a visible helper takes precedence.
The native operation evaluates each argument once, left to right, even
when the index is out of bounds. A hit returns a new array. A miss
preserves the full `u64` index through `try`. Running the example prints
`array index value 42` and then `array index value 18446744073709551615`,
each followed by a line containing the original value `20`. Check the trace
with a Linux x64 compiler that supports `array_set` from this checkout.

```bash
(
    set -eu
    tmp=$(mktemp -d)
    trap 'rm -rf -- "$tmp"' EXIT
    bootstrap/seeds/oil-linux-x64 build bootstrap/oil.oil -o "$tmp/oil"
    files=(bootstrap/tools/oindex/examples/arrays/{width,checked}.oil)
    "$tmp/oil" check --json --must-use --strict-borrows "${files[@]}"
    "$tmp/oil" build --must-use --strict-borrows "${files[@]}" -o "$tmp/app"
    "$tmp/app" > "$tmp/trace"
    printf '%s\n' 'array index value 42' 20 'array index value 18446744073709551615' 20 | cmp - "$tmp/trace"
)
```

Use `result<[u64; N], u64>` for a checked update of unsigned words on internal
parameters, returns and locals. The tag leaves room for one to seven
elements. The reader rejects literal widths outside this range and
indexes constants in length expressions. Use `oil check` to evaluate
computed widths and verify that each success value has the declared type.

The reader accepts native `[u64; N]` annotations on internal parameters,
returns and locals. It checks bracket pairing and length syntax. Use
`oil check` for the [native limits](../../tests/native-arrays/), including
lengths from 1 through 8, element types and constant index bounds. For
additional forms supported by [oarray](../oarray/), index the lowered
source to navigate the generated records and helper calls.

### Arrays of options

In the [slot example](examples/arrays/slots.oil), `relay` accepts
`result<[option<bytes>; WIDTH], u64>`. The length in this parameter and
the one in the local `changed` both link to the definition of `WIDTH`.
The return preserves the expression `(LAST+1)`.

```bash
files=(bootstrap/tools/oindex/examples/arrays/{width,slots}.oil)
out/oindex --calls --name relay "${files[@]}"
out/oindex --arguments --refs array_get "${files[@]}"
out/oindex --rename WIDTH SLOTS "${files[@]}"
```

An element can be `option<u64>`, `option<bool>` or `option<bytes>`.
Each occupies two words. A fixed array holds one to four elements.
A checked update returns the copy inside a result, leaving room for
one to three elements. The reader checks these literal lengths. Use
`oil check` to evaluate constants and verify inferred types and bounds.

The example infers the type of `[some(0), none]` from its first element.
An annotation supplies the type for the leading `none` in `original`.
Reading a slot with `array_get` distinguishes an empty string
(`ok(some(""))`), an absent value (`ok(none)`) and a miss (`err(index)`).
The trace prints `row index value` once per update, including on a miss.
The alias still holds the original three-byte label after both updates.

## Collection loops

Try the [native iteration example](../../tests/native-iteration/visits.oil).

```sh
visits=bootstrap/tests/native-iteration/visits.oil
out/oindex --arguments --locals --name main "$visits"
out/oindex --rename-position 0 23 12 riders "$visits"
```

In `for i, count in stops().counts`, both locals have kind `for`.
Their scope starts at the body, so the source expression still sees
the enclosing names. Renaming `count` changes the binding and the
read in `match count`. The call to `stops` and the field `counts`
retain their own links. A single binding names the item.

Immediately after the loop's `in`, `bytes(...)` and `slice(...)` specify
the collection type. The index follows references inside these wrappers
and omits the wrappers from the call graph. Grouping the source as
`in (bytes(x))` makes `bytes` an ordinary call. Renaming a function or
callback parameter to either spelling gives `rename_conflict` if it
would change a direct call into a type assertion.

## Navigating records

Given the following contents of `point.oil`, `out/oindex --refs Point point.oil`
finds three type annotations and the constructor. `out/oindex --refs x point.oil`
finds both the label and the field read on line 3.

```oil
record Point(x: u64, y: u64[0..=10], on: bool);
fn shift(p: Point) -> Point {
    let q: Point = Point(on: p.on, x: p.x, y: p.y,);
    q
}
```

The `calls` array uses `kind: "type"` for record annotations, `"call"`
for constructors and `"field"` for labels and projections. Each targets the record
declaration, so these sites also count toward dependency edges. `--refs`
matches the spelling at the site. When several records declare `x`, use
the `target` IDs to distinguish them. A cursor on a resolved label or projection
selects its record, whose `fields` array gives the definition locations.
In `x: x`, only the first `x` refers to the field. The second is a local read.
Positional construction such as `Point(p.x, p.y, p.on)` also works.

In `Point(x: x, ..fetch(p))`, the indexer links the constructor to
`Point`, the label to its field and the base call to `fetch`. Even if
every field has an override, the base still contributes its references.
In `Point(..p)`, a local rename follows the read of `p`. Inherited
fields have no explicit label or projection to index or rename.

Unsigned annotations retain their declared widths and any explicit bounds.
For example, in `record Packet(tag: u8[1..=127], u16: u16, length: u32);`,
`--refs u16` finds labels and projections for the field named `u16`.
Renaming the field leaves its type annotation unchanged. Use `oil check`
to verify that range endpoints and values fit the declared width.

Signed annotations `i8`, `i16`, `i32` and `i64` work on parameters, returns,
local bindings and record fields. Try `--name negative` on the
[sample program](../../tests/signed-narrow/samples.oil) to see
`i8[-128..=-1]` on both the parameter and return. Each bound is a decimal
literal with an optional minus sign. The index keeps the width, digits
and sign, including `-0` and `-9223372036854775808`. A field, function or
binding named `i8` can be renamed independently of type annotations.

Module constants still require `u64`. The reader rejects direct signed
arguments in generic records, results and options, direct signed enum
payloads, signed callback types and exported signed signatures. A record
containing signed fields can itself be a result or enum payload.

The indexer follows parameter and local types, constructor calls, function
results, grouped expressions, matching branches and fold states. It omits
unresolved annotations, labels and projections even with `--external`.
It indexes recognized labels in incomplete calls, including repeated
labels. Use `oil check` with a compiler that supports record updates to
validate argument order, completeness, uniqueness and types.

## Generic records

In a [generic record](../../tests/generic-records/), field types can refer
to the declaration's own type parameters. For example, try

```sh
pairs=bootstrap/tests/generic-records/pass/pairs.oil
out/oindex --calls --name Pair "$pairs"
out/oindex --refs T "$pairs"
out/oindex --rename-position 0 1 13 Item "$pairs"
```

The first query returns the `typeParameters` and `fields` of
`record Pair<T>(first: T, second: T);`. Each field's `T` links to
the record. The `T` in `fn reverse<T>(p: Pair<T>) -> Pair<T>` links
to the function. The rename changes only the record's type parameter
and its two uses. A field rename reaches the corresponding labels and
projections across all instances of that record.

Annotations preserve the supplied arguments, including their order.
For example, `Entry<B, A>` appears as `Entry<B,A>`. Constructors infer
their arguments, so a call to `Pair` links to the record without any
explicit argument types. Use `oil check` to verify substitutions.

### Array fields and typed results in Oil 0.3

The [route library](examples/routes/library.oil) uses both sides of a
typed result. The [caller](examples/routes/main.oil) matches the result
and indexes a different field in each arm.

```oil
const STOPS: u64 = 1 + 2;
record Route<T>(id: u64, stops: [option<T>; STOPS]);
record Missing<T>(id: u64, details: [option<T>; 1]);
```

```bash
routes=(bootstrap/tools/oindex/examples/routes/{library,main}.oil)
out/oindex --external --arguments --locals --name revise "${routes[@]}"
out/oindex --impact STOPS "${routes[@]}"
out/oindex --effect stdout "${routes[@]}"
out/oindex --rename-position 1 5 21 stations "${routes[@]}"
```

The return type of `revise` is `result<Route<u64>,Missing<bytes>>`.
Both names link to their declarations, including in a local annotation
ending in `>>=`. Each instance in a result takes one to four arguments
of type `u64`, `bool` or `bytes`. An ordinary named error or a plain
`u64` error can also accompany a record. The `try` binding in `revise`
retains the success record. In `show`, the `ok` and `err` bindings
resolve to `Route` and `Missing` respectively.

The last command starts at `r.stops[0]` and plans a rename of the
field, its labels and projections across both files. The six words of
`stops` occupy one field and one argument in
`Route(stops: array_with(r.stops, 0, some(r.id)), ..r)`. The update
base has its own argument span. The effect query lists `show` and
`main`, which declare `stdout`.

Use `[u64; N]` for one to eight words or `[option<T>; N]` for one to
four two-word elements. The payload may also be a concrete option
scalar. Field lengths must resolve from decimal literals, earlier
`u64` constants and checked unsigned expressions. The reader keeps the
expression in the field type and links each referenced constant.
A zero, unknown, overflowing or out-of-range length gives
`array_field_width`. A direct self-reference, including through an
optional element, gives `recursive_record_layout` at the field name.

## Generic functions

```oil
fn choose<T>(flag: bool, a: T, b: T) -> T { if flag { a } else { b } }
fn first<T, U>(a: T, b: U) -> T { a }
fn answer() -> u64 { choose(true, first(42, false), 0) }
fn unwrap<T, E>(r: result<T, E>, fallback: T) -> T {
    match r { ok(v) { v } err(e) { fallback } }
}
```

A plain or file-local function can declare one to four distinct type parameters.
Each name starts with an uppercase ASCII letter. A final comma is optional.
Each type parameter must occur as an input type, as an argument of a
generic record input or as either payload of a `result` input.
In `unwrap`, the success type must agree with the fallback
and the error type comes from `r` alone. Calls infer `u64`, `bool`, `bytes`
or `slice`. Generic exports and other containers are unsupported.
Use `oil check` to validate argument types and the function body.

Generic functions include a `typeParameters` array with a `name` and
`location` for each definition. Value parameters retain their declared
types. For the example above, `--refs T` finds annotations in `choose`,
`first` and `unwrap`. Each has kind `typeParameter` and targets its enclosing
function. These local references add no graph edges or unresolved names.
`--arguments --refs first` reports one ordinary call with two arguments.

Use `--rename-position 0 1 11 Value` on the first line above to rename
the first `T` and its uses. A cursor on a parameter, return or local
type annotation works too, including either payload in `result<T, E>`.
The plan leaves value names, calls and other functions' type parameters
unchanged. A replacement must start with an
uppercase letter and avoid other type parameters in that function,
record and enum names, and unresolved annotations it would capture.

## Options

The index prints [option](../../tests/option/) annotations as
`option<u64>`, `option<bool>` or `option<bytes>`. In a parameter or return
type, a draft such as `option<Missing>` preserves the spelling without
creating a nominal reference. Neither `some(value)` nor `none` adds a call.

An optional field can also use a type parameter declared by its record.
In the [box example](examples/optional-box.oil), `record Box<T>(item: option<T>);`
binds `T` through the payload alone. Try these queries.

```sh
boxes=bootstrap/tools/oindex/examples/optional-box.oil
out/oindex --refs T "$boxes"
out/oindex --arguments --name enable "$boxes"
out/oindex --rename-position 0 1 15 value "$boxes"
```

The first query links the payload to the record as a `typeParameter`.
The rename reaches labels and projections of `Box<bool>`, `Box<bytes>` and
`Box<u64>`, including the nested update. It leaves `Count.item` and the
binding in `some(item)` alone. Use `oil check` to verify that every
substitution for an optional payload is `bool`, `bytes` or `u64`.

In `record Item<T>(note: option<bytes>, id: T);`,
`note` uses two words but has one entry in `fields` and takes one
constructor argument. Renaming it reaches the label in
`Item(note: none, ..item)` and the projection in `item.note`. A nested
update has its own set of labels. A duplicate override in either update
blocks the entire rename.

In `match value { none { 0 } some(n) { n } }`, `--locals` reports `n` with
kind `some`. A rename at either occurrence of `n` edits both. The same
rules apply with the arms reversed. A local can itself be named `some`
or `none`. Renaming it leaves constructors and pattern markers untouched.

## Pure callback parameters

In [apply.oil](../../tests/callbacks/apply.oil), `apply` takes a parameter
`f` with type `fn(u64)->u64`. Callback signatures retain a trailing comma
when present. The index accepts zero to sixteen scalar arguments and a
scalar or `unit` return. The compiler checks purity and compatibility.

```sh
callbacks=bootstrap/tests/callbacks/apply.oil
out/oindex --arguments --refs increment "$callbacks"
out/oindex --path main increment "$callbacks"
out/oindex --rename increment increase "$callbacks"
```

In `apply(increment, 41)`, the call to `apply` and the bare reference to
`increment` both link from the caller. The latter has kind `callback`.
The index needs the receiving function's declaration to identify callback
positions. An unknown target in a known position appears in `--external`
and `--unresolved`. A call through `f` or a direct forward of `f` stays
local, even when a global function shares its name. Renaming the parameter
updates both forms as reads. A global rename is conservatively rejected
if a function passing the target also binds the proposed name.

## Typed results and borrowed slices

A signature such as `fn parse(borrow input: slice) -> result<Head, Failure>`
reports `"borrowed": true` on the `input` parameter and
`"returns": "result<Head,Failure>"`. The marker is absent on ordinary
parameters, including one named `borrow`. A local `borrow view = input;`
appears as a `borrow` binding in `--locals`. Renaming a view updates only
its binding and reads within scope.

Payload annotations in parameters, returns and local bindings resolve
as `type` references. Renaming a record or enum updates those names.
The indexer follows record projections through `try` bindings and either
arm of a result match when the input has a known result annotation.
For example, run these queries from the repository root.

```sh
packet=bootstrap/tests/portable/packet.oil
out/oindex --refs Header "$packet"
out/oindex --locals --name main "$packet"
out/oindex --rename DecodeError PacketError "$packet"
```

### An optional reading or an index error

In the [readings example](examples/arrays/optional.oil), `reading` returns
`result<option<u64>, u64>`. A zero in the array gives `ok(none)`. A missed
index gives `err(index)`. The `try` bindings in `above` and `label` forward
that error and leave the option for a separate match.

```bash
files=(bootstrap/tools/oindex/examples/arrays/{width,optional}.oil)
out/oindex --arguments --locals --name show "${files[@]}"
out/oindex --path main above "${files[@]}"
out/oindex --rename-position 1 30 12 item "${files[@]}"
```

The rename follows `ok(value)` to the subject of the nested match.
The sibling `err(value)` keeps its own binding. A compact local such as
`let flag:result<option<bool>,u64>=above(sample, 40);` also keeps the
type names separate from local or constant reads.

Only `option<u64>`, `option<bool>` and `option<bytes>` can occupy this
success position. The error must be `u64`. Use this form on internal
function parameters, returns and locals. The example interprets ordinary
unsigned words. A checked read from an [array of options](#arrays-of-options)
returns this result type directly.

## Navigating enums

The [signals example](examples/signals.oil) has two enums with a variant
named `Count`. Run these queries from the repository root.

```sh
source_file=bootstrap/tools/oindex/examples/signals.oil
out/oindex --name Signal "$source_file"
out/oindex --arguments --refs Count "$source_file"
out/oindex --locals --name value "$source_file"
out/oindex --rename-position 0 2 5 Level "$source_file"
```

An enum's `variants` array lists each name, location and payload `type` in
source order. Its `bodyStart` points to `{` and its `end` follows `}`.
In `Signal.Count(n)` the qualifier has kind `type` and the member has kind
`variant` for a constructor or `pattern` for a match arm. Both identifiers
link to the owning enum and count as separate graph sites. The `target`
IDs distinguish `Signal.Count` from `Event.Count`. An unknown member is
omitted, while its known qualifier remains navigable. The local payload
binding in an arm has kind `pattern` and is scoped to that arm.

In [guarded arms](../../tests/match-guards/), the payload binding is
visible in both the condition and the body. Renaming `p` in
`Event.Move(p) if p.x > 0 { p.x }` reaches both reads and leaves
same-named bindings in subsequent arms unchanged. Renaming the variant
reaches every guarded pattern, the unconditional pattern and its
constructors. Calls inside guards contribute ordinary dependency edges.

A [final wildcard](../../tests/wildcards/) can handle the remaining enum
variants and failed guards. The `_` in `_ { ... }` creates no binding,
reference or graph edge. Its body has its own scope and sees the names
visible outside the match. In `Event.Move(_)`, the payload still has the
ordinary name `_`. Its scope ends before the next arm.

Try the last match in [order.oil](../../tests/wildcards/pass/order.oil).
The wildcard and the read of an outer `let _` are four bytes apart.

```sh
source_file=bootstrap/tests/wildcards/pass/order.oil
out/oindex --position 0 46 44 "$source_file"
out/oindex --rename-position 0 46 48 outer "$source_file"
```

The first query returns the enclosing function. A rename at that position
gives `rename_not_found`, and an [agent context](../oagent/) lookup gives
`no_symbol`. The second query edits the binding on line 45 and its read
on line 46. A constant or callback named `_` also keeps its usual
references inside the body. Use `oil check` to enforce coverage, arm
order and the prohibition on shadowing live bindings.

A variant can be a bare tag or carry one value. Concrete payloads can be
`u64`, `bool`, `bytes`, `slice` or an earlier nongeneric record occupying
at most seven words. A record in a result's enum payload fits six words.
For example, in `enum Event { Move(Point), Data(bytes), Region(slice) }`,
`Point` is a `type` reference from `Event`. A record rename updates this
site. In an arm such as `Event.Move(p) { p.x }`, a field rename follows
the binding to the field on `Point`. An enum cannot carry another enum.

The last command renames only `Signal.Count`, including its constructor
and match arm. Use `--rename Signal Reading` to change the enum name,
annotations and qualifiers together. Enum and variant names must begin
with an uppercase ASCII letter. Invalid replacements give
`invalid_enum_name` or `invalid_variant_name`. The planner conservatively
rejects a new enum spelling that could be shadowed by a binding in a
function using the enum's qualified variants.

### Generic enums, interpolation and cleanup in Oil 0.4

The [stop report](examples/readings/library.oil) declares
`enum Reading<Data, Problem> { Missing, Found(Data), Fault(Problem), Closed }`.
The [caller](examples/readings/main.oil) constructs
`Reading<Stop, bytes>::Found(...)` and `Reading.Missing`.

```bash
report=(bootstrap/tools/oindex/examples/readings/{library,main}.oil)
out/oindex --name Reading "${report[@]}"
out/oindex --arguments --refs passengers "${report[@]}"
out/oindex --rename-position 0 18 58 total "${report[@]}"
```

The first query lists `typeParameters` in declaration order. A tag without
a payload has `"type":null`. Its use has no `arguments` or `callEnd`. Both
`.` and `::` resolve the same variant. An explicit type argument such as
`Stop` is itself a type reference. Its comma stays inside the annotation
when the indexer counts arguments of an enclosing call.

The second query finds the call in `{try passengers(s.count)}`. The rename
at `count` in that expression also reaches the definition on `Stop` and the
constructor label in the other file. The guarded arm binds `s` to the
record supplied for `Data`. The indexer follows known payloads through
typed parameters, constructors, result arms and `try`.

A template argument span includes the `f` prefix and both quotes. Only
expressions between single braces contribute references. Literal text,
doubled braces and comments do not. In `format(100, 32, f"next {format(on_exit)}")`
the outer call targets the native operation and the inner call resolves to
the program's `format` function. Direct templates select the native operation
even when a callback parameter is named `print`, `write` or `format`.
Renaming that callback leaves the template call unchanged.
In `on_exit finish(on_exit);` the first
`on_exit` is a marker and the last reads the local. The function `finish`
is a direct call site. The dependency graph records the reference without
predicting when cleanup will run.

## Planning a rename

Use one of these selectors without any output modifiers. Add paths after
the operands or pipe a single source file into stdin.

| Selector | Target |
| --- | --- |
| `--rename OLD NEW` | Unique function, constant, record, enum or model named OLD |
| `--rename-at BYTE NEW` | Identifier containing the combined byte offset |
| `--rename-position FILE_INDEX LINE COLUMN NEW` | Identifier at a file-local position, using the same coordinates as `--position` |

The cursor may point anywhere in the name of a definition, call, callback,
local read, type annotation, field label, projection or qualified variant.
Renaming requires an exact identifier hit. A comment, string, punctuation
mark, primitive type or unresolved reference produces `rename_not_found`.

The response selects the declaration that owns the definition. Its
top-level `rename` object contains `name`, `newName`, `kind`, the definition's
`location` and an `edits` array. Each edit has `newText`, a `location` in the
original source and a `kind` of `definition`, `read`, `call`, `callback`, `defer`,
`and_then`, `recover`, `model`, `const`, `type`, `typeParameter`, `field`, `variant` or `pattern`. This command returns one
definition edit and one read edit for the parameter `x`.

```sh
printf 'fn id(x:u64)->u64{x}' | out/oindex --rename-at 6 value
```

Edits are disjoint and in source order. To apply them, verify that the
input buffers are unchanged and each byte slice still equals `rename.name`.
Work backwards through the edits, replacing bytes `[byte, endByte)` in the
buffer indexed by `location.file`. This keeps earlier offsets valid even
when the new spelling changes length. Recheck the edited bundle with
`oil check --json`. Callers outside the supplied files, including users
of exported functions, are outside the plan. Renaming a model changes
the model name embedded in generated traces. Adding or removing the
`test_` prefix changes test discovery. Compare the names in
`oproject test --unlocked` before and after such a rename.

Functions and record constructors share a namespace. Bare reads resolve
to parameters and local bindings in the enclosing function.
A `let` or `borrow` takes effect after its initializer. Iteration variables and fold
accumulators are visible only in the loop body. Each `ok`, `err` or `some`
binding belongs to its own arm. Sibling scopes may reuse a name.

Renaming a record updates the declaration, its constructors and its type
annotations. Record names must start with an uppercase ASCII letter
(`invalid_record_name`). To rename a field, select its declaration, a
resolved constructor label or a projection with a cursor. For example,
`out/oindex --rename-position 0 1 14 horizontal point.oil` changes the
declaration, the label and `p.x` in the example above. The plan leaves local
variables and fields of other records alone. A name already taken by
another field or a repeated label for the selected field in one call
gives `rename_conflict`. The same error protects an unresolved projection
whose name matches either the old or new field name, or an unknown
label on that record that would acquire the renamed field.

Failures exit 2 and omit the plan. Both name operands use ASCII identifiers
of up to 256 bytes. A malformed operand gives `usage`. Model names over
64 bytes give `invalid_model_name`. The indexer rejects keywords such as
`break` and `continue` as replacement names and protects `main` and builtins
(`reserved_name`). Existing bindings and functions named `break` or
`continue` can be renamed. A function and model with the same name require a
cursor selector (`ambiguous_name`). A repeated name, overlapping bindings,
or a change that would capture an unresolved site gives `rename_conflict`
at the conflicting token. Incomplete local scopes can give `invalid_scope`.

## Reading the response

Each invocation writes one `oil.index.v1` JSON object to stdout and exits 0
on success. The index includes `bytes`, `tokens`, `files`, `total`,
`matched` and `declarations`. Numeric declaration IDs are zero-based,
assigned in source order before filtering, and meaningful within this bundle.

* `location.file` indexes the `files` array. A file has `path`, combined
  `start` and `bytes`. Stdin has a null path. Invalid UTF-8 path bytes
  become replacement characters.
* `location.byte` and `endByte` are zero-based file-local byte offsets
  around the name. The end is exclusive. `combinedByte` equals the file
  start plus `byte`. `line` and `column` are one-based and count bytes
  as in `oil check --json`.
* Declaration `start`, `bodyStart` and exclusive `end` are combined byte
  offsets. Functions report `exported`, `parameters`, `returns` and
  declared `effects`. Only file-local functions add `"private":true`.
  Their `start` points at the modifier and `exported` is false.
  Signed and unsigned ranges retain decimal
  spellings and omit whitespace and comments, as in `u8[0..=9]`. A record lists `fields`
  with the same `name`, `type` and `location` as parameters. Its `bodyStart`
  points to `(` and `end` follows `;`. A model lists its `fields`, preserving
  decimal values as strings.
* A call has a `name`, `location`, `target` ID and `kind` of `call`, `callback`,
  `defer`, `and_then`, `recover`, `model`, `const`, `type`, `typeParameter`, `field`, `variant` or `pattern`. Dependency edges
  include callback references. They describe potential dependencies, including
  deferred work, without predicting whether a call executes.
* Each graph edge contains `from` and `to` IDs, `sites` and `firstByte`
  in the combined input. Only user-declaration links produce graph edges.

On a usage, input or structural error the tool exits 2 with `ok: false` and
an `error.code`. A source diagnostic also carries a file path or null,
file-local and combined byte offsets, line and column. Open and read errors
include Linux `errno`. An interrupted output stream can leave partial JSON.

## Scope and verification

The scanner understands the self-hosted declaration grammar, records, enums,
line comments, byte strings, interpolation, cleanup calls and a trailing model. It checks signature
punctuation, duplicate names, delimiters and string escapes. It accepts incomplete bundles,
unknown signature types, forward references and cycles to support navigation
while editing. Enum payload records must already be in scope.
Use `oil check --json` for type, match coverage, range and effect
checks. Hosted modules, macro expansion and runtime dispatch are
outside the supported subset.

Limits are 2 MiB of combined input, 524,288 source tokens, 16,384 files,
16,384 declarations, 8,192 nested delimiters, 8 fields per record,
8 variants per enum (up to 7 words in a payload record),
4 type parameters, 16 value parameters and 256 effect names per function.
A record with an array field can occupy 16 words, or 15 when used
as a result payload. Other records can occupy 8 words, or 7 inside
a result. Each option adds one tag word. The reader checks both result
arms, including references to records in later files of the same bundle.
Use `oil check` to validate aggregate argument and local storage limits.
Identifier operands accept 1–256 ASCII bytes each.
The `--at` decimal offset can be up to 2,097,152. Builtins and generated
code consume part of the compiler's budgets, so an indexable program can still exceed
the compiler's limits.

Run `bootstrap/tools/oindex/verify.sh` from the repository root. Only
verification needs Bash, Python and optionally QEMU. Set `QEMU_AARCH64` on
x64 or `QEMU_X86_64` on ARM64 to execute the second architecture. The
suite compares executable bytes between seeds, validates ELF images,
checks JSON against the compiler and compares response bytes across CPUs.
It exercises full-size inputs, malformed source, hash collisions, cyclic
graphs, multi-file models and nested effect handlers. It checks direct
call spans against declared arities, compares cycle membership to an
independent reachability calculation and tests a 16,384-node cycle.
The rename suite compares plans byte for byte across CPUs, applies the
edits to temporary copies and checks for identical executable bytes before
and after function, callback, local, enum and variant renames with both available seeds.
The [file-local checks](tests/private_functions.py) compile the native
example before and after a cursor rename using a temporary compiler
built from `bootstrap/oil.oil`. The [array checks](tests/native_arrays.py)
compare snapshot queries, recompile a cross-file constant rename,
check references in a lowered frame and run the native iteration
example before and after a loop item rename. The [option array checks](tests/option_arrays.py)
run the slot example through [oarray](../oarray/) before and after a
cross-file rename and a compact binding edit. The readings and slot examples also run
directly with the checked-in seeds. To use different native compilers,
pass their directory as the first argument to `verify.sh`. Name them `oil-linux-x64` and
`oil-linux-arm64` for the targets being run. The suite checks and builds
the original, a scoped rename and a version with compact bindings. All
three images must match byte for byte on each target for each example.
The readings program prints `missing`, `high`, `normal` and
`18446744073709551615` on separate lines.

The [stop report tests](tests/readings.py) require Linux 0.4 compilers.
They check navigation in the index, agent and session tools. They also
check, build and run the report with `--checked` and compare each renamed
executable with the original. Add `--lang2` before the optional compiler
directory to run the [route program](tests/record_arrays.py) before and
after its field rename with `--must-use --strict-borrows`.

The [wildcard checks](tests/wildcards.py) exercise agent context selection,
repair rejected bindings under `--strict-borrows` and verify the 2 MiB
candidate limit in the agent's rewrite helper.
Set `OIL_REFERENCE` to the absolute path of the reference compiler to
check record fixtures before and after applying each rename. Set
`OIL_SEED` to a record-capable native compiler's absolute path to
compare executable bytes for the freestanding record examples.
