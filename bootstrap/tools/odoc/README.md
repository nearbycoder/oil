# odoc

Generate documentation from freestanding Oil source, search public interfaces
and check a proposed release for breaking changes. The program shares the
[oindex parser](../oindex/) and the [Oil UTF-8 decoder](../../lib/utf8/).
It reads source text without executing the input program.

## Build and explore

Use Bash from the repository root and a new destination path. Use the
`oil-linux-arm64` seed on an ARM64 machine.

```sh
mkdir -p out
bootstrap/seeds/oil-linux-x64 build \
  bootstrap/lib/utf8/{codec,packed}.oil \
  bootstrap/tools/oindex/{scan,declarations,links,query,buffer,json}.oil \
  bootstrap/tools/odoc/{search,options,comments,render,markdown,versions,diff,main}.oil \
  -o out/odoc
out/odoc --help
out/odoc --json --search digit bootstrap/lib/ascii.oil
out/odoc --signature 'bytes,... -> result' bootstrap/lib/parse.oil
out/odoc --markdown --name ascii_hex_value bootstrap/lib/ascii.oil
out/odoc --markdown --all --name Point bootstrap/tools/odoc/examples/records.oil
out/odoc --all --signature 'Point -> Point' bootstrap/tools/odoc/examples/records.oil
out/odoc --all --markdown --search Toggle bootstrap/tools/odoc/examples/enums.oil
out/odoc --all --contract --name Pulse bootstrap/tools/odoc/examples/enums.oil
out/odoc --all --signature 'result<Header,bytes>,borrow slice,...->*' bootstrap/tests/typed/pass/borrow.oil
out/odoc --all --signature 'u32,u8[1..=255]->u32' bootstrap/tests/narrow/widths.oil
out/odoc --all --signature 'i8[-128..=-1]->i8[-128..=-1]' bootstrap/tests/signed-narrow/samples.oil
out/odoc --all --signature 'i64[-500..=500],i64[-20..=20]->i64[-500..=500]' bootstrap/tests/signed-native/temperature.oil
out/odoc --all --signature 'Entry<B,A>,B->Entry<B,A>' bootstrap/tests/generic-records/pass/updates.oil
out/odoc --all --signature 'option<bool> -> option<bytes>' bootstrap/tests/option/pass/find.oil
out/odoc --all --markdown --search 'note:option<bytes>' bootstrap/tools/odoc/examples/attempt.oil
out/odoc --all --contract --signature 'fn(u64)->u64, u64 -> u64' bootstrap/tests/callbacks/apply.oil
out/odoc --all --markdown --name MAX_BODY bootstrap/tests/const/protocol/{units,frame}.oil
out/odoc --all --effect fs bootstrap/oil.oil
out/odoc --missing --by-file bootstrap/lib/{ascii,parse}.oil
out/odoc --require-docs < bootstrap/tools/odoc/examples/v1.oil
```

By default, odoc lists `export fn` declarations, the records and enums
named in their parameter or return types and constants used by public ranges
or array field lengths.
It follows both result payloads and records carried by a public enum.
References inside a function body stay private. Pass `--all` to include internal
functions, effectful host APIs and every record, enum and constant. Models stay outside
the API. Supply paths in compiler order. With no paths, documentation mode
reads stdin. Put `--` before a first path that starts with a dash.

In the [record example](examples/records.oil), the public function
`advance` takes and returns a number. Use `--all` to see the internal
`shift` function and the layouts of `Point` and `Lamp`. In the executable
[enum example](examples/enums.oil), searching for `Toggle` with `--all`
finds the declaration `enum Pulse { Count(u64), Toggle(bool) }`. The
compiler restricts exports to scalar interfaces. odoc also reads partial
bundles and proposed signatures that expose a record or enum directly.

### File-local functions

Use `--all` in documentation mode to inspect `private fn` declarations.
For example, the following command shows the two independent callbacks
from the [native example](../../tests/private-functions/).

```sh
out/odoc --all --name adjust --by-file bootstrap/tests/private-functions/{left,right}.oil
```

Each helper has its own location, comment and coverage entry. Markdown
retains the modifier. In JSON only these functions include `"private":true`
and `spans.private`. Their `start` points at the modifier, `exported` is
false and `spans.export` is null.

Contracts and release comparisons use names shared across files. Even
with `--all`, they omit file-local functions, which can have different
signatures under the same name. Changing a shared function to `private fn`
removes it from any contract that included it. `--diff --impact` still
follows calls through each old helper in its own file.

## Documentation and search

A function, record, enum or constant inherits the consecutive whole-line `//`, `///` or `//!`
comments immediately above its declaration. Indentation before the comment,
the marker and one optional space are removed. A blank source line, code
or a file boundary stops attachment. Empty comment lines preserve paragraphs.
A trailing comment on a previous declaration stays separate. CRLF line
endings are normalized to LF. Each malformed UTF-8 byte in a comment becomes
a replacement character when rendered.

| Option | Behavior |
| --- | --- |
| `--json` | Return a single JSON object. This is the default. |
| `--markdown` | Emit Oil signatures, escaped comment text and numbered source locations. |
| `--name ID`, `--prefix ID`, `--effect ID` | Choose at most one case-sensitive identifier selector. Only functions match an effect. |
| `--signature 'TYPES->TYPE'` | Select functions by positional parameter and return types. Combine with an identifier selector and text search. |
| `--search TEXT` | Also require a substring in declaration, argument, field or variant names, types, effects, constant expressions or normalized documentation. ASCII comparisons ignore case. Other bytes match exactly. |
| `--missing` | List only declarations lacking documentation. The coverage totals still include all declarations matching the search. |
| `--by-file` | Add coverage by source file and apply any minimum to each file. |
| `--min-coverage N` | Require a whole percentage from 0 to 100. Use this or `--require-docs`. |
| `--require-docs` | Exit 1 if any matched declaration lacks a comment with a byte greater than ASCII space. |

Quote the signature so the shell preserves the arrow and wildcards.
Separate parameter types with commas. Use `*` for one type or a final
`...` before the arrow for zero or more trailing parameters. For example,
`'->unit'` selects zero-argument procedures, `'...->bool'` finds predicates
of any arity and `'bytes,*,...->*'` requires
at least two arguments with `bytes` first. Identifiers match case exactly.
Spaces and tabs between tokens are optional. The pattern limit is 256 bytes.

Unsigned types `u8`, `u16`, `u32` and `u64` can each have an inclusive
range. The entire annotation counts as one type. For example, in the
[widths example](../../tests/narrow/widths.oil),
`--all --signature 'u32,u8[1..=255]->u32'` finds `quotient`.
Signature queries match the declared spelling. Plain `u8` matches only
`u8`. Use `*` to match any type. JSON, Markdown, contracts and text search
keep the width and decimal digits while omitting comments and whitespace
inside a range. For example, `u16 [ 01 ..= 127 ]` becomes `u16[01..=127]`.

Signed ranges on `i8`, `i16`, `i32` and `i64` use a decimal literal with an
optional minus sign at each end. In the [temperature example](../../tests/signed-native/temperature.oil),
`--all --signature 'i64[-500..=500],i64[-20..=20]->i64[-500..=500]'`
selects `correct`. A selector preserves the digits and sign, so
`i64[-0..=07]` and `i64[0..=7]` match different spellings.

The [packet example](../../tests/typed/pass/borrow.oil) combines a
`borrow` parameter with typed results. A type such as `result<Header,bytes>`
counts as one parameter. The query matches both payload names in order,
ignoring spaces and tabs around punctuation. Bare `result` matches that
exact spelling. Use `borrow slice` to require a read-only parameter,
`slice` for an ordinary slice or `*` for either. A parameter named
`borrow` remains an ordinary parameter unless separately marked.

The `oil.doc.v1` object contains `files`, `scope`, `functions`, `matched`
and `coverage`. Each function records its name, visibility, parameters,
return type, declared effects and documentation. A null `doc` means no
comment block. An empty string means an empty block was attached.

When the input declares records, the object also contains a `records`
array. Each row has `kind` set to `record`, a name, a location, documentation
and an ordered `fields` array. Each field has a name, type and location.
Similarly, inputs declaring enums include an `enums` array with `kind` set
to `enum` and ordered `variants`. Each variant has a name, payload `type`
and location. Bare tags have `"type":null`. Generic enums include ordered
`typeParameters` with locations. These arrays retain source order and can be empty after
filtering. Each selected declaration counts once in coverage, regardless
of its number of fields or variants. The `matched` total counts printed
functions, records, enums and constants.

* `location.file` indexes `files`. `byte` and exclusive `endByte` delimit
  the identifier within that file. Lines and byte columns start at 1.
* All other offsets use zero-based combined bytes. Join inputs with one LF,
  including between old and new bundles in diff mode. File `start` plus
  local `byte` equals `combinedByte`.
* `start`, `bodyStart` and exclusive `end` delimit the declaration and
  its body. `docStart` and exclusive `docEnd` cover the original comment
  block from the first slash to the last line's content.
* `spans` records pairs of start and exclusive end offsets for `export`,
  `parameterTypes`, `returns` and `effects`. The export span is null on
  an internal function. Type and effect spans follow signature order.
  A range span includes the original source from the integer type through `]`.
  A fixed array span includes both brackets and the entire length expression.
  Options, typed results, record and enum instances span the type name through `>`.
  Callback spans run from `fn` through the callback return type.
  Spans include intervening comments. A borrowed
  parameter has `"borrowed":true` and keeps its base type `slice`.
  Functions with any borrowed parameters include `spans.borrows`, an
  array of keyword spans with null for each ordinary parameter.
  For a record, `bodyStart` points at `(`, `end` follows the semicolon,
  and `spans.fieldTypes` holds a pair of offsets per field.
  For an enum, `bodyStart` points at `{`, `end` follows `}` and
  `spans.variantTypes` holds a pair of offsets per payload type and null
  for each bare tag. Generic enums also have `spans.typeParameters`.

### Native fixed arrays

Use `--all` to include functions with [native array](../../tests/native-arrays/)
parameters or returns. In the [two-file example](../oindex/examples/arrays/main.oil),
both arrays have length two. The following selector matches the declared
expressions, including the parentheses around `LAST + 1`.

```sh
files=(bootstrap/tools/oindex/examples/arrays/{width,main}.oil)
out/odoc --all --signature '[u64; WIDTH], fn(u64) -> u64 -> [u64; (LAST + 1)]' "${files[@]}"
out/odoc --all --contract "${files[@]}"
```

The contract keeps `[u64;WIDTH]` and `[u64;(LAST+1)]` and lists the
module constants separately. Searches, contracts and comparisons ignore
comments and whitespace inside these types. Replacing `WIDTH` with `2`
changes the parameter type. Changing the initializer of `LAST` alone
reports `constant_value`. Use `--all --diff --impact` to trace callers
through array lengths and indices as well as calls inside literals.

In the [checked update example](../oindex/examples/arrays/checked.oil),
`relay` takes one argument and returns the same array result. Its parameter
uses `WIDTH` and its return uses `(LAST + 1)`. Both expression spellings
survive in the contract.

```sh
files=(bootstrap/tools/oindex/examples/arrays/{width,checked}.oil)
out/odoc --all --contract --signature 'result<[u64; WIDTH], u64> -> result<[u64; (LAST + 1)], u64>' "${files[@]}"
```

Only the success side can carry an array. The error must be `u64`.
A result can carry up to seven unsigned words or three optional elements.
The type span runs from `result` through the final `>` and preserves
intervening comments. Use `--all --diff --impact` to follow changes to a length
constant or to an effect required by any argument of `array_set`.

In the [slot example](../oindex/examples/arrays/slots.oil), `receive` takes
an array of optional labels. The checked update passes the whole result
to `relay`. Each nested type occupies one parameter and one source span.

```bash
files=(bootstrap/tools/oindex/examples/arrays/{width,slots}.oil)
out/odoc --all --signature '[option<bytes>; WIDTH] -> [option<bytes>; WIDTH]' "${files[@]}"
out/odoc --all --contract --signature 'result<[option<bytes>; WIDTH], u64> -> result<[option<bytes>; (LAST + 1)], u64>' "${files[@]}"
```

The element can be `option<u64>`, `option<bool>` or `option<bytes>`.
Outside a result, up to four fit in an array. The selector checks literal
lengths and matches computed lengths by their tokens. Changing the
payload or length expression breaks compatibility. A wildcard matches
the whole type. Use `--search 'option<bytes>'` to find that payload
anywhere in a signature.

### Options and pure callbacks

Use `--all` for the [option](../../tests/option/) and
[callback](../../tests/callbacks/) examples. The compiler limits these types
to internal interfaces. In the [search example](../../tests/option/pass/find.oil),
`--signature 'option<bool> -> option<bytes>'` selects `describe`.
An option has one payload. Record fields accept `option<u64>`, `option<bool>`
and `option<bytes>`. A generic record can use its own type parameter
as the payload. In a draft function parameter or return type the reader also
accepts an unknown payload name, which creates no public dependency.

A result can carry a concrete `option<u64>`, `option<bool>` or
`option<bytes>` on success with `u64` on error. In the
[readings example](../oindex/examples/arrays/optional.oil), `above`
compares a present reading with a limit and preserves a missing one.

```bash
files=(bootstrap/tools/oindex/examples/arrays/{width,optional}.oil)
out/odoc --all --contract --signature 'result<option<u64>, u64>, u64 -> result<option<bool>, u64>' "${files[@]}"
```

The first parameter occupies one span through the outer `>`. Its contract
spelling is `result<option<u64>,u64>`. Changing the inner scalar or removing
the option breaks compatibility. `--all --diff --impact` reports
`parameter_type` or `return_type` and traces calls through `show` to `main`.
See [the unchanged lookup clients](#compare-optional-results-with-unchanged-clients)
for examples of which edits the compiler accepts.

Use `--search 'note:option<bytes>'` to find the [delivery record](examples/attempt.oil).
Record searches compare each field as `name:type`, ignoring spaces and
comments between source tokens. Each option occupies one entry in `fields`
and one span in `spans.fieldTypes`. In a proposed public signature that
exposes `Attempt`, odoc also includes `MAX_ATTEMPTS` from the following
field's range. This works through enum variants and result payloads too.

A callback counts as one parameter of its receiver. In the
[composition example](../../tests/callbacks/apply.oil),
`--signature 'fn(u64)->u64, u64 -> u64'` finds `apply`.
The first arrow gives the callback result. The last gives the receiver
result. Write the complete callback type or use `*` for the entire parameter.
Callback signatures accept zero to sixteen inputs of type `u64`, `bool`,
`bytes` or `slice`. Their return type may also be `unit`.
An optional trailing comma in the callback input list is ignored for
signature matching, contracts and compatibility.

The native compiler permits all signed widths in internal function
parameters, return types and record fields. It excludes direct signed exports,
module constants, enum payloads, generic type arguments, option and result
payloads, and callback inputs or returns. The reader rejects these
declarations before emitting documentation. A record containing a signed
field can itself be a typed result or enum payload.

### Constants and named bounds

An exported return type such as `u64[0..=LIMIT]` makes `LIMIT` public.
If `LIMIT` depends on `WORD` in its initializer or type, `WORD` is public too.
The same rule applies to bounds on public record fields. Use `--all` to see
constants used only in function bodies or private declarations.

In the [protocol example](../../tests/const/protocol/frame.oil), run
`--all --name MAX_BODY` to inspect the constant or
`--all --signature 'Frame -> u64[0..=MAX_BODY]'` to find `payload`.
Signature queries accept names, decimal digits, parentheses and the
[unsigned operators](../../tests/const/) in either endpoint. They match
the expression's spelling after removing whitespace.

Inputs declaring constants include a `constants` array. Each row has
`kind` set to `const`, a name, location, documentation, declared `type`
and a `value` string containing the initializer tokens. For example,
`MAX_BODY` has value `CAPACITY-(HEADER+WORD)`. The strings omit comments
and whitespace. The byte spans `spans.type` and `spans.value` preserve
the original text between the first and last token. `bodyStart` points
at `=` and `end` follows the semicolon.

### Generic functions

Generic functions cannot be exported. Use `--all` to include ordinary
generic functions in documentation, contracts and comparisons.
Signature queries match the declared names
literally. For example, this query finds a function that returns its first
argument.

```sh
printf 'fn first<T,U,>(a:T,b:U)->T{a}\n' | out/odoc --all --markdown --signature 'T,U->T'
```

Markdown renders `fn first<T, U>(a: T, b: U) -> T`. JSON includes ordered
`typeParameters` with names and locations, plus `spans.typeParameters`
for the definition tokens. Contracts retain the ordered names as strings.
Ordinary signatures omit these fields.

Calls infer each type from a direct input, either payload of a result
or an argument of a generic record. For example, `--all --signature 'result<T,E>,T->T'` matches
`fn unwrap<T, E>(r: result<T, E>, fallback: T) -> T`. A consistent rename or reorder
of the type parameter list is advisory (`type_parameter_name`). Changing
the number of type parameters (`type_parameter_count`), which arguments
must agree (`parameter_type`), or which argument determines the return
type (`return_type`) is breaking. The comparison distinguishes success
and error positions even when a single argument supplies both types.

### Generic records

In the [box example](../oindex/examples/optional-box.oil), the contract
keeps one `Box` declaration with `item` of type `option<T>`. The signature of
`show` records each concrete argument. Use `oil check` to verify that an
optional payload resolves to `bool`, `bytes` or `u64`.

```sh
boxes=bootstrap/tools/oindex/examples/optional-box.oil
out/odoc --all --search 'item:option<T>' "$boxes"
out/odoc --all --contract --signature 'Box<bool>, Box<bytes>, Box<u64> -> unit' "$boxes"
```

Use `--all` to inspect [generic records](../../tests/generic-records/) and
their functions. In the [update example](../../tests/generic-records/pass/updates.oil),
`record Entry<Value, Key>` declares its value type first, although its
first field is the key. JSON lists the ordered `typeParameters` with
locations and the definition tokens in `spans.typeParameters`. A contract
keeps the names in declaration order, independently of the field order.

The query `--signature 'Entry<B,A>,B->Entry<B,A>'` finds `change`.
An instance has one to four type arguments and counts as one type.
Spaces around punctuation are optional. Each name and its position must
match. Use `*` for the entire instance. The selector accepts neither
nested records nor a wildcard inside the angle brackets.

A consistent type parameter rename is advisory (`type_parameter_name`).
Record annotations supply arguments by position, so moving a field from
the first parameter to the second breaks compatibility (`field_type`).
For example, changing `Entry<Value, Key>` to `Entry<Key, Value>` while
leaving the field types untouched changes the meaning of
`Entry<bytes,bool>`. Changing the number of parameters is also breaking
(`type_parameter_count`). For generic functions, the comparison tracks
which input and which record argument first supplies each inferred type.

### Generic enums in Oil 0.4

The [stop report](../oindex/examples/readings/library.oil) distinguishes
two empty tags from two variants carrying generic payloads.

```sh
file=bootstrap/tools/oindex/examples/readings/library.oil
out/odoc --all --contract --name Reading "$file"
out/odoc --all --signature 'Reading<Stop,bytes> -> result<bytes,u64>' "$file"
```

The contract retains `Data` and `Problem` in declaration order. Both
`Missing` and `Closed` have a null payload type. The selector finds
`summarize` with `Stop` in the first argument slot. A selector can also
name a generic enum inside a result, such as `result<Reading<Stop,bytes>,u64>`.
Include the enum declaration when selecting an instance with a record
or slice argument in a result. When the instance occurs in a proposed
export, the public surface includes the concrete record.

### Array fields and record results in Oil 0.3

The [route example](../oindex/examples/routes/library.oil) declares a
generic `Route<T>` with two fields, `id` and `stops`. Its contract
keeps `[option<T>;STOPS]` as one field type. `STOPS` has a separate
constant row. A change to its initializer gives `constant_value`.
Changing the length expression in the field itself gives `field_type`.
Use `--diff --impact` to trace either change to callers through the
old signatures and projections.

```bash
routes=(bootstrap/tools/oindex/examples/routes/{library,main}.oil)
out/odoc --all --search 'stops:[option<T>;STOPS]' "${routes[@]}"
out/odoc --all --contract --signature 'u64 -> result<Route<u64>, Missing<bytes>>' "${routes[@]}"
out/odoc --all --effect stdout --signature 'result<Route<u64>, Missing<bytes>> -> unit' "${routes[@]}"
```

The contract query matches `lookup` and `revise`. The last command
matches `show`. The selector accepts one to four concrete arguments
(`u64`, `bool` or `bytes`) on either record in a result. Commas inside
an instance stay inside that payload. A change to an argument on either
side changes the enclosing parameter or return type. The corresponding
span covers the entire result, including comments between tokens.

### Checking coverage

`--min-coverage 75` exits 1 if fewer than three quarters of the selected
declarations have documentation. The comparison is exact, before rounding.
The JSON `coverage` object adds `minimumPercent` and `passed`. An empty
selection passes. Selectors and text search apply before counting.
`--missing` narrows the printed declarations after counting.

With `--by-file`, `coverage.byFile` contains one row per input in order,
including inputs with zero matches. A declaration belongs to the file
containing its name. Each row gives the zero-based `file` index, `total`,
`documented` and `missing`. With a minimum, each row also reports `passed`,
and all rows must pass for the check to succeed. Markdown refers to
numbered sources.

## Save a reproducible API contract

```sh
out/odoc --contract bootstrap/lib/{ascii,parse}.oil > out/api.json
out/odoc --contract --prefix ascii_ --signature 'u64->bool' bootstrap/lib/ascii.oil
```

`--contract` writes one compact `oil.doc.v1` JSON object with
`mode: "contract"`, `scope`, `matched` and `functions`. Function names and each
function's effect names are sorted by ASCII bytes. Rows preserve `name`,
`exported`, ordered `parameterTypes`, `returns` and `effects`. File paths,
declaration order, parameter names, documentation and bodies do not affect
the bytes. A byte comparison detects additions and removals alike. Use
`--diff` to distinguish compatible edits from breaking ones.

The contract uses `"borrow slice"` in `parameterTypes` for a read-only
parameter and compact type strings such as `"result<Header,bytes>"`.
In a proposed export, either result payload can expose a record or enum.

If a record matches, the contract includes a `records` array sorted by name.
Each entry preserves the record's name and the ordered names and types of
its fields. This captures positional construction and named field access.
Matching enums appear in `enums`, sorted by enum name. Each entry preserves
the enum name and its `variants` in declaration order, including each
variant's name and payload type. Generic records and enums retain
`typeParameters` in declaration order.
The optional `constants` array is sorted by name and preserves `name`,
`type` and `value` for each selected constant.

This mode accepts `--json`, `--all`, an identifier selector and `--signature`.
Text searches, Markdown, coverage checks and diff options are unavailable.

## Compare releases

Try the executable [first](examples/v1.oil) and [second](examples/v2.oil)
examples. The first command exits 1. It identifies a rename, a removal
and a new function. The second command includes changes to the host
capabilities required by `report` and `main`.

```sh
out/odoc --diff --rename admit allow bootstrap/tools/odoc/examples/{v1,v2}.oil
out/odoc --markdown --all --diff --rename admit allow bootstrap/tools/odoc/examples/{v1,v2}.oil
```

Pass two paths in order, old then new. For multi-file releases, provide
`--before-files N` and list the N previous files followed by all new
files. Both bundles need at least one path. Each has its own namespace.
For example, this self-comparison exits 0.

```sh
out/odoc --diff --before-files 2 bootstrap/lib/{ascii,parse}.oil bootstrap/lib/{ascii,parse}.oil
```

Functions, records, enums and constants are paired by exact name and declaration kind.
A rename requires an explicit `--rename OLD NEW` and both sides must have
the same declaration kind. Repeat for up to 64 distinct, unmatched pairs.
Missing or conflicting mappings exit 2. Without a mapping, the old name is removed
and the new name is added. Search and coverage flags are unavailable in
diff mode to avoid hiding removals.

| Breaking changes | Advisory changes |
| --- | --- |
| Removal, rename or loss of export | Addition or gain of export |
| Different parameter count, positional type or return type | Parameter name change |
| Removed `borrow` or lost callback or alias compatibility | Added `borrow` with neither loss |
| Different field count, positional type or field name | |
| Changed constant type or initializer | |
| Variant added, removed, renamed or given a different payload type | Variant order change |
| Additional required capability | Removed capability |
| | Normalized documentation edit |

The JSON report contains `compatible`, `changeCount`, `breakingCount` and
`changes`. Each changed declaration has a `kind`, `breaking` flag, ordered
`reasons` and complete `before` and `after` records. A missing side is null.
Changed effect sets include `addedEffects` and `removedEffects`. Changes
follow the old declaration order, then additions in the new source order.
Moving a function, reordering effect names or editing only a body produces
no interface change. Changing either result payload counts as a type
change. The [native shorthand](../../tests/typed/) `result` and
`result<u64, u64>` are equivalent in a diff. Contracts and signature
queries preserve the distinction in spelling. Whitespace and comments
inside the annotation do not affect the diff. Removing `borrow`
invalidates calls using a borrowed view (`borrow_removed`).

Adding `borrow` lets a parameter accept both ordinary and read-only views
(`borrow_added`). Two other constraints can make this change breaking.

* `callback_target_lost` means the old signature could match a
  [pure callback](../../tests/callbacks/). A callback expecting `slice`
  rejects a function taking `borrow slice`. The old function must be
  nongeneric and pure, with unrestricted scalar inputs and a scalar or
  unit result. A narrow unsigned return can widen to `u64`. The comparison
  conservatively allows for a full `u64` input range when bounds require
  evaluation. It does not inspect the body's callback dependencies.
* `borrow_alias_restricted` means another parameter still takes an ordinary
  `slice`. A caller passing the same slice to both parameters can fail
  [strict borrow checking](../../tests/exclusive/). This check covers
  explicit slice parameters. It does not trace aliases through record
  fields, type substitutions or function bodies.

These checks use the declarations even when the comparison omits client
files. Use `--all` for native shared functions with borrowed parameters.

Changing an option payload is breaking. On a record, changing the payload
or adding or removing the option wrapper reports `field_type`.
A different callback arity,
argument type, argument order or return type changes the enclosing
parameter type (`parameter_type`). Renaming the callback parameter alone
is advisory (`parameter_name`).

For unsigned types with literal bounds, `--diff` compares the effective
lower and upper bounds. The [narrow types](../../tests/narrow/)
`u8`, `u16` and `u32` have lower bound zero and upper bounds 255, 65535
and 4294967295 respectively. Replacing `u8` with `u64[0..=255]`, or
`u16[01..=127]` with `u8[1..=127]`, changes the contract spelling and
leaves the interface compatible. Changing either bound is breaking.
Run `oil check` to validate the bounds in a draft.

For [signed widths](../../tests/signed-narrow/), `--diff` uses the full
interval of each bare type. For example, `i8`, `i16[-128..=127]` and
`i64[-128..=127]` are compatible. Changing `i8` to bare `i16` changes
both endpoints and breaks compatibility. Leading zeros and the
sign of zero do not change the interval. Different spellings of an empty
or out-of-range interval are never treated as equivalent. Changing either
endpoint or switching between signed and unsigned types is breaking, even
when the two types cover the same values, as in `i64[0..=255]` and `u8`.

Named and computed bounds are compared token by token. A change to a
constant's declared type (`constant_type`) or initializer (`constant_value`)
is breaking. odoc ignores whitespace and comments but never evaluates
expressions, so replacing `2 * WORD` with `WORD + WORD` counts as a change.
Removing the last public reference to a constant removes that constant
from the public contract, even if its declaration remains in the source.

Changing the variant count (`variant_count`) breaks exhaustive matches,
even when the change only adds a variant. With the same count, a different
set of names produces `variant_name`. Payloads are compared by variant name
(`variant_type`). Adding or removing a payload on an existing tag is
breaking. A consistent type parameter rename is advisory, while changing
which parameter a variant carries produces `variant_type`.
Reordering the same names produces `variant_order` and
changes contract bytes. Oil source still names constructors and match arms
the same way, so a pure reorder is advisory for source compatibility.

### Tracing callers of breaking changes

```sh
out/odoc --all --diff --impact --markdown old.oil new.oil
```

`--impact` finds other declarations in the old release that could reach a
breaking declaration. Each caller appears once in old source order.
Traversal follows resolved calls, including `on_exit` calls and calls in
interpolated expressions, named functions supplied as callback
arguments, `defer`, `and_then` and `recover` callbacks,
constant reads in expressions and bounds, record references,
enum annotations, constructors and match
patterns. It can follow paths through private
helpers. Only callers within the selected scope are listed. A function
with its own breaking change already appears in `changes` and is omitted
from the callers. The analysis
uses static references in the supplied files. It cannot find external
consumers or predict execution, and it leaves the exit status unchanged.

JSON adds `impact.count` and `impact.callers`. Each row identifies the
caller by `name`, `location` and `exported`. Its `distance` is the minimum
number of references to a breaking change. The zero-based `changeIndex`
points into `changes` and `site` names the first reference along a shortest
path. Equal distances prefer the earlier breaking declaration, then the
earlier call site. For a distance greater than one, `changeSite` gives
the final reference on that same path. It includes the name and old
location even inside a file-local helper. Markdown numbers sources and
changes starting at one.

### Check an unchanged client

The [readings API](examples/readings/api.oil) exposes `LIMIT` and `BASE`
through the return bound of `ceiling`. The [client](examples/readings/client.oil)
also uses the shared record `Reading<bool,bytes>` and passes `width` as a
callback. Its private `read` and [another file's helper](examples/readings/other.oil)
have the same name. Only the first uses `width`.

```sh
demo=bootstrap/tools/odoc/examples/readings
old=("$demo"/{api,client,other}.oil)
work=$(mktemp -d)
sed 's/width(data:/width(borrow data:/' "$demo/api.oil" > "$work/api.oil"
new=("$work/api.oil" "$demo"/{client,other}.oil)
out/odoc --contract "${old[@]}"
out/odoc --all --diff --impact --before-files 3 "${old[@]}" "${new[@]}"
```

The comparison exits 1. In each caller row, read `changeSite` when present
and otherwise `site`. Use `location.file` to index `files` and `location.byte`
to find the callback argument in the unchanged client. The combined byte
offset changes when the API file grows.

The [verifier](corpus.py) checks, builds and runs this client with the
previous API and checks seven edits. A consistent type parameter rename
and an equivalent numeric interval still build. Reversing the type
parameters changes the binding of both optional fields and breaks the
client. Lowering `BASE` excludes its count of 42. Raising `BASE` also
reports `constant_value`, though this client still builds. A breaking
report identifies a contract change that can affect clients. Test the
actual clients to find which ones fail.

### Compare optional results with unchanged clients

The [lookup API](examples/lookup/api.oil) returns `ok(none)` for key zero,
`ok(some(0))` for key one and `err(key)` for other keys. The
[display client](examples/lookup/client.oil) passes the result directly
to `value_or` and propagates errors with `try`. It prints `42`, `0` and
`18446744073709551615` on separate lines. The
[status client](examples/lookup/status.oil) only checks the outer tag.
Each client has its own `main`. Build them separately.

Try changing the stored value to a boolean. Run these Bash commands from
the repository root with the matching Linux seed and the odoc build above.

```bash
oil=bootstrap/seeds/oil-linux-x64
demo=bootstrap/tools/odoc/examples/lookup
work=$(mktemp -d)
sed -e 's/-> result<option<u64>/-> result<option<bool>/' \
    -e 's/some(0)/some(false)/' "$demo/api.oil" > "$work/api.oil"
old=("$demo"/{api,client}.oil)
new=("$work/api.oil" "$demo/client.oil")
out/odoc --all --diff --impact --before-files 2 "${old[@]}" "${new[@]}"
"$oil" check --json --detail --must-use --strict-borrows "${new[@]}"
"$oil" check --json --all --must-use --strict-borrows "$work/api.oil" "$demo/status.oil"
```

The diff exits 1 with `return_type`. The old path runs from `main` through
`display` and its private helper `read` to `lookup`. Only `display` and
`main` appear as callers, at distances two and three. Both rows point to
`lookup` in `changeSite`. Without `--all`, only the scalar export
`display` is visible and the diff exits 0.

The first check exits 2. Its `call.type` diagnostic spans `lookup(key)`
and names the `input` parameter of `value_or`. The status client still
passes. The [verifier](corpus.py) also changes both functions together
to pass optional bytes. Both clients still run even though the diff
reports two breaking changes.

Changing the error of `value_or` to `bool` gives a valid
`result<u64, bool>` but breaks the display client's `try`. Keeping
`option<u64>` on success while changing the error to `bool` is invalid
in the API itself. The reader exits 2 with `unsupported_option_payload`.
It also rejects an optional result in an exported signature with
`unsupported_result_export`. Neither case produces a compatibility report.

### Preventing documentation regressions

Use `--diff --no-doc-regressions` to require documentation for additions
and preserve existing coverage one declaration at a time. This check allows
pre-existing gaps, including across an explicit rename. It ignores removed
declarations and counts blank comments as missing. New documentation on
one declaration cannot compensate for a loss on another.

The JSON `documentationCheck` reports `passed` and a `regressions` count.
Affected changes have a `documentationIssue` of `undocumented_addition`
or `documentation_lost`. Under `--all`, a previously undocumented internal
function gaining export also fails with `undocumented_export`. Markdown
marks each affected change. A regression exits 1 independently of the
`compatible` flag, which still describes source compatibility alone.

Compatibility covers the declared source surface. Behavior, ABI and
runtime semantics require separate verification. This tool shares
oindex's structural checks and accepts partial bundles. Run `oil check`
for type, capability, binding and range checks.

## Status and limits

* **0** means the query succeeded without a failed check. An empty match
  succeeds. Advisory changes pass unless the documentation check fails.
* **1** means a compatibility or required-documentation check failed.
  The complete report is still written. In JSON, `ok: true` indicates
  the comparison itself completed.
* **2** indicates invalid options, malformed source or an I/O failure.
  Option errors use `oil.doc.v1` and source diagnostics use
  `oil.index.v1`, including in Markdown mode. A failed write may leave
  partial output.

Both sides of a comparison share limits of 2 MiB of input, 16,384 files,
524,288 tokens and 16,384 declarations. The indexer allows 8,192 nested
delimiters, four type parameters, 16 value parameters, eight fields per
record, eight variants per enum and 256 effects per declaration. A record
with an array field can occupy 16 words, or 15 in a result. Other records
can occupy eight words, or seven in a result. Each optional value uses
two words. A variant may have no payload or carry a type parameter,
`u64`, `bool`, `bytes`, `slice` or an earlier concrete record with up to
seven words. The record limit is six words for an enum in a result.
Identifiers used as CLI arguments and search text accept 1–256 bytes.

Run `bootstrap/tools/odoc/verify.sh` to verify executable images, limit
handling, compatibility and documentation. The suite exercises searches,
renames and unchanged signatures across large function bodies with over
340,000 tokens. It also checks caller distances against a separate graph
traversal and contracts against sorted source records. Only the verification
harness needs Bash and Python. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on
ARM64 for cross-seed compilation and byte-identical JSON and Markdown
checks on both CPUs. Set `OIL_REFERENCE` to the absolute path of the
reference compiler to compare the record and enum examples' layouts and
evaluate their exported functions. The record example is a library. The
enum example also has a native `main` that prints `42`.
