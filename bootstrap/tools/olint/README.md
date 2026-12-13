# olint

Check freestanding Oil source for likely mistakes and receive one
machine-readable report. The executable is written in Oil, reuses the
[oindex](../oindex/README.md) source reader and symbol resolver, and uses
only Linux system calls. It never executes or edits the input program.

## Build and use

Run these commands from the repository root in Bash on Linux x64.
Use `oil-linux-arm64` on Linux ARM64. The destination must be new.

```bash
mkdir -p out
bootstrap/seeds/oil-linux-x64 build \
    bootstrap/tools/oindex/{scan,declarations,links,buffer}.oil \
    bootstrap/tools/olint/{report,options,expressions,flow,builtins,effects,bindings,analysis,main}.oil \
    -o out/olint
out/olint --help
out/olint bootstrap/effects.oil
out/olint --must-use bootstrap/tests/try/bindings.oil
out/olint --strict bootstrap/tools/olint/examples/readings.oil
out/olint --strict --must-use bootstrap/tools/oindex/examples/readings/{library,main}.oil
out/olint --strict bootstrap/models/fixed.oil bootstrap/models/counter.oil
```

Read stdin with no files. File operands use compiler order, with one LF
inserted between each pair. Pass `--` before a path beginning with a dash.
The optional `--json` flag comes first. JSON is also the default output.
Use `--context` after the optional `--json` and before rule selection for
additional source ranges. Repeat `--only CODE` to select a set of rules,
including opt-in rules.
Alternatively, combine `--strict`, `--must-use` and `--require-labels`
in any order, then repeat `--exclude CODE` to remove rules. The two
modes are exclusive.
Repeating the same code has no additional effect. Findings always follow
source order.

```bash
out/olint --only unused-result --only unchecked-diagnostic bootstrap/effects.oil
out/olint --strict --exclude unused-parameter bootstrap/effects.oil
```

```bash
printf '%s\n' 'fn test(x:u64)->bool{x==x}' | out/olint --only self-comparison
```

This command exits 1. The comparison operator occupies bytes 22 and 23.
The suggested edit replaces the entire comparison with `true`. Review the
intent first. A mistaken second variable may need correction instead.

## Report contract

| Status | Meaning |
| --- | --- |
| 0 | No selected findings, or a successful `--help` catalogue query |
| 1 | One or more findings, in source order |
| 2 | Invalid options, input, declarations, delimiters or I/O |

On status 0 or 1 a completed analysis uses schema `oil.lint.v1` and
`ok: true`. The result includes a `files` array, `diagnostics` and `count`.
Each file records its path (null for stdin), combined start offset and
byte length. A diagnostic carries a rule `code`, a `message` and these fields.

- `file` indexes the files array. `byte` and exclusive `endByte` are
  zero-based offsets in that file. `combinedByte` includes the file start.
- `line` and `column` count from 1. Columns count bytes.
- With `--context`, `owner` points to the enclosing declaration.
  An optional `related` points to the previous binding for `shadowed-binding`,
  the referenced constant for `constant-order` or the declaration of a
  resolved direct call or handler in an effect, service or recursion
  diagnostic. For `unused-result`, `discarded-result` and `discarded-option`,
  a direct call discarded as a statement or held in an unread `let`
  links to the function that produced the value. For `callback-mismatch`,
  it points to the named target or the binding supplied as the callback.
  A callback parameter used as a deferred handler gets an `invalid-handler`
  link to the parameter. For `callback-arguments`, it points to the
  callback parameter being invoked. For `record-arity`,
  `record-update-base` and `positional-record`, it points to the record
  declaration. For `stale-handle`, it points to the handle
  argument at the first close. Enum diagnostics link to the variant
  declaration for payload or arity errors, the expected enum declaration
  or instance for unknown, unqualified or wrong-enum references, the first unconditional
  arm for duplicate arms and the first uncovered variant for missing arms.
  For `redundant-enum-arm`, the related span identifies the wildcard.
  Both contain the same six location fields
  as the primary diagnostic, so they can refer to other files. Builtins
  have no source declaration.
- `missing` lists each absent capability for a direct call or `run`.
- `service-mismatch` includes the one-based `service` position and its
  `expected` and `actual` types. For `service-count`, `expected` and
  `actual` are the numbers of services. For `record-arity`, they are
  the field count and supplied argument count. For `variant-arity`, they
  are the declared payload count (zero or one) and the supplied count.
  Even empty parentheses on a payload-free tag produce a finding.
  For `variant-payload` and
  `record-update-base`, they are the declared and inferred types.
  Nominal types use `record` or `enum`. Fixed arrays use `array`.
  When two distinct records disagree, `expectedRecord` and `actualRecord`
  give their names.
- An optional `fix` has its own file-local `byte`, exclusive `endByte`
  and `replacement`. Only direct self-comparisons and unsigned bound
  comparisons have suggested replacements. Spans crossing file boundaries
  or containing a comment receive no edit. Recheck edits with `oil check`.

Option errors use `oil.lint.v1` with `ok: false` and `error.code`.
The shared reader returns its original `oil.index.v1` error object for
input and structural errors, including source coordinates and Linux
errno where available. An interrupted output stream can leave partial JSON.

## Rules

`--help` returns the complete rule catalogue with each code, message and
default status. The default checks favor local evidence.

| Code | Evidence |
| --- | --- |
| `empty-range` | A constant zero bound in a range loop or fold |
| `self-comparison` | The same bare identifier or direct field access on both sides of a comparison |
| `impossible-mask` | An AND or OR mask cannot produce the compared constant |
| `unsigned-bound` | A known unsigned operand compared with either extreme of the u64 range has a fixed outcome |
| `remainder-bound` | A comparison is constant for every residue of an unsigned dividend and positive constant divisor |
| `after-exit` | A statement follows `process_exit`, `break;`, `continue;` or a guaranteed exit in every branch of an if or exhaustive match |
| `shadowed-binding` | A binding reuses an active name, including a constant hidden by a parameter or local. A type parameter cannot shadow a constant, record or enum in either declaration order. |
| `constant-order` | A constant initializer or a constant or record bound refers to the same or a later constant in the same file |
| `constant-arithmetic` | A constant initializer or unsigned bound has an overflowing literal, overflow, underflow or a zero divisor |
| `constant-range` | An integer range is empty, an endpoint exceeds the width or a known value lies outside the declared range |
| `callback-mismatch` | A named callback target declares effects, restricts a parameter or differs from the expected signature, or a local binding lacks the required callback type |
| `callback-arguments` | A call through a callback parameter supplies the wrong count or a known incompatible type |
| `option-payload` | An option payload is unsupported, a constructor has the wrong arity or a known value has the wrong option type for a field, binding, argument or return |
| `option-arms` | The known subject type disagrees with the option patterns, or an option match fails to cover `some(value)` and `none` exactly once each |
| `unused-result` | An unread binding holds a known result, including one produced by a branch or fold |
| `missing-effect` | A direct call, `run` or slice loop requires capabilities absent from the enclosing function |
| `invalid-cleanup` | An `on_exit` target is a callback parameter, a known non-unit function or a primitive that terminates the process |
| `invalid-handler` | A deferred handler is a callback parameter or has the wrong parameter types, ranges, arity or return type |
| `service-mismatch` | Adjacent handlers disagree on a service type, or `run` supplies a different type |
| `service-count` | Adjacent handlers or `run` disagree on how many services the plan requires |
| `recursive-call` | A resolved direct call or handler reference closes a cycle |
| `invalid-try` | A `try` binding has a type annotation, or the operand of a binding or template field `try` is known to be a non-result |
| `try-block` | A block containing `try` cannot propagate an error as a result |
| `record-arity` | A resolved record constructor without a base has too few or too many arguments |
| `mixed-record-arguments` | A positional field appears alongside a labeled field or an update base |
| `record-update` | A base is empty, precedes another argument or appears in an ordinary call, or an override lacks a distinct, known field label or a value |
| `record-update-base` | The inferred base type differs from the record being updated |
| `record-field-type` | A field needs `bool`, a signed or unsigned integer with optional bounds, a record type parameter, an option or a fixed array of `u64` or options |
| `unknown-variant` | A resolved enum has no variant with this name |
| `unqualified-variant` | A bare call uses the name of an enum |
| `variant-arity` | A payload variant lacks its one argument or a payload-free tag has parentheses |
| `variant-payload` | A known argument type disagrees with the variant declaration |
| `duplicate-arm` | An arm for a variant follows its unconditional arm |
| `missing-arm` | A variant has no unconditional arm or final wildcard, even if a guard is always true |
| `invalid-wildcard` | A wildcard has a guard or payload, precedes another arm or appears in a known result or option match |
| `unreachable-wildcard` | All variants already have an unconditional arm before the wildcard |
| `match-arm-type` | An explicit arm and the final wildcard return different known scalar or nominal types |
| `wrong-enum` | An arm uses a different enum, or an explicit constructor or pattern disagrees with known type arguments |

`--strict` enables the default rules and the following additional checks.

| Code | Evidence |
| --- | --- |
| `unused-binding` | An unread simple value, alias, record or variant constructor or direct field access |
| `unused-parameter` | An unread parameter outside exported, callback, deferred handler and model hook signatures |
| `unused-function` | A helper has no incoming call, callback, deferred handler or model reference |
| `unused-effect` | No resolved direct call, executed plan or slice loop accounts for a declared capability |
| `unchecked-diagnostic` | The result of a best-effort stderr write is unread |
| `stale-handle` | A socket operation reuses a named handle after a direct `local_close` |

The `unused-function` rule checks `private fn` helpers even in a library.
It checks ordinary shared functions only when the bundle contains `main`
or a model. It exempts `main`, exports, names starting with an underscore
and shared [oproject tests](../oproject/#tests) with the exact prefix
`test_`, no arguments, no declared effects and a `bool` return. A private
`test_` helper still needs a caller. When a receiver's declaration is
missing, a bare argument may be a callback. The linter withholds the
warning for that visible function unless the argument reads a local.

Use a leading underscore for intentionally unread bindings. The conventional
local name `ignored` also suppresses unread binding warnings. Final
placeholders after an exit may be necessary for type checking. The
unreachable-statement rule allows simple values and nominal constructors
with literal or named arguments in this position. The linter recognizes
`break` and `continue` with an optional semicolon before `}`. A call or a
read of an existing binding with either name keeps its usual meaning.
Exiting an iteration does not make the statement after the loop unreachable.

In a [collection loop](../../tests/native-iteration/visits.oil), the item
and optional index enter scope at the opening brace of the body. For
`for i, x in [some(0), none]`, `x` holds an option and `--must-use`
reports an unread one. Array and byte string iteration adds no effects.
Reading a slice requires `native`, even if the body ignores the item.
The linter reports this requirement at `for` and checks calls in the
source expression and body separately.

### Requiring record labels

`--require-labels` adds `positional-record` to the default checks. Use
`--only positional-record` to run just this rule. Positional construction
remains valid and passes the label check by default, including under
`--strict` and `--must-use`. Include the record declaration so the linter
can distinguish constructors from ordinary calls.

```bash
printf '%s\n' 'record Point(x:u64,y:u64);' \
    'fn origin()->Point{Point(0,0)}' | out/olint --context --require-labels
```

This reports one finding at `Point(0,0)`. Use `Point(x:0,y:0)` to name
the fields. Updates such as `Point(y:1,..p)` also pass the rule. Each
nested constructor is checked separately.

### Checking result and option handling

`--must-use` adds five rules to the default checks. These checks remain
disabled under `--strict` alone. Use `--only discarded-result --only swallowed-error`
to isolate the result checks.

| Code | Evidence |
| --- | --- |
| `discarded-result` | An unread result binding, parameter or fold accumulator, or a result expression followed by a semicolon |
| `swallowed-error` | A complete result match has an empty error arm, only copies its error into an unread local, returns `ok(literal)` on failure or returns the same literal in both arms |
| `discarded-option` | An unread option binding, parameter, collection item or fold accumulator, or a known option expression followed by a semicolon |
| `redundant-option-match` | The complete bodies of both option arms are the same literal, allowing outer parentheses |
| `redundant-enum-arm` | An unconditional named arm and the final wildcard have the same literal as their complete body |

For example, this [failed write](../../../docs/agent-review.md) passes
the type checker. The value 256 cannot fit in a byte. The following
command exits 1 and points to `ignored`.

```bash
printf '%s\n' 'fn main()->unit needs{native,stdout}{' \
    'let ignored=slice_put(packed_slice(0,1),0,256);print("saved")}' | out/olint --must-use
```

An empty `err(code) {}` followed by the same unconditional receipt
also triggers a finding. Put the receipt inside the success arm.

```oil
fn main() -> unit needs { native, stdout } {
    match slice_put(packed_slice(0, 1), 0, 256) {
        ok(n) { print("saved") }
        err(code) { print("failed") }
    }
}
```

For known results, `discarded-result` replaces the usual unread warnings,
including `unchecked-diagnostic`. A leading underscore or `ignored` alone
no longer suppresses them. To deliberately drop a result, give the
`let` binding a reason, e.g. `let _discard_best_effort_log = write_error("retry");`.
The linter checks the `_discard_` prefix and a nonempty suffix starting
with a letter or digit. Reviewers judge the reason. This convention
applies only to local bindings.

The same discard convention applies to options. For example, this
command reports the unread alias `ignored`.

```bash
printf '%s\n' 'fn first()->option<u64>{some(7)}' \
    'fn main()->unit{let ignored=first();}' | out/olint --must-use
```

A match such as `match first() { some(n) { 0 } none { 0 } }` produces
`redundant-option-match`. Check whether one arm should return the
payload. The linter proposes no replacement because the subject can
have effects. Distinct literals, named fallbacks and arms containing
other statements are left alone.

For a complete option match, a result first read inside the match must
be read in both arms or used again later. For enum matches with a final
wildcard, the result check accounts for
which variants can reach each guard. A read in one guard can discharge
the obligation for that tag. An unseen tag reaches the wildcard with
no guard reads. Reads before or after the match also count. This check
tracks direct reads in the supplied source. Use `oil check --must-use`
for the complete analysis of conditional expressions and loop paths.

Returning a result, passing it as an argument, matching it or using
`try` counts as a read. A `let` with `try` propagates to the closest block, so
discarding the result of that entire branch or fold can still lose
the error. Aliases and nested expressions use the result inference
described below. Reads after a known unreachable statement do not
count. The check does not prove that every path reads a value or
that a callee handles it.

The arm check accepts either order and checks nested matches separately.
It leaves distinct fallbacks such as `false` versus `true`, named
fallbacks, calls, error returns and loop transfers alone. If success
always exits, an empty error arm can fall through to error handling.
The rule cannot infer the intent of a constant recovery value or
verify the behavior of a nontrivial handler.

## Scope and verification

Run the compiler's `check` command for complete syntax, type and range
checking. The linter accepts partial bundles. Pass each source file
separately in one invocation. A [private function](../../tests/private-functions/)
is visible only in the file containing its declaration. Calls, callbacks,
deferred handlers and model hooks use the file of the reference, even
when a shared function spans files. Concatenating inputs on stdin erases
those boundaries. Unknown calls suppress capability overdeclaration checks.

The [two-file readings example](../oindex/examples/readings/) uses
[block cleanup](../../tests/native-cleanup/) and
[interpolation](../../tests/native-interpolation/). In
`on_exit finish(count);`, the argument reads `count` now and `finish`
contributes its declared effects to the enclosing function. An ordinary
binding or function named `on_exit` keeps its usual scope. Use
`oil check --checked` to verify captured arguments, active cleanups,
termination and loan lifetimes at each exit.

Calls inside `print(f"count {n}")` and `write(f"{read()}")` contribute
their own effects in addition to `stdout`. A direct template argument
selects `format(start, capacity, f"{try read()}")`, which requires
`native` and `stdout` and returns `result<bytes, u64>`. A failed field
returns an error from `format`. The enclosing block can handle that result
locally. An ordinary function or callback named `format` can be called
inside a field. Use the compiler for field types and error compatibility.

For a [model](../../models/), `constant-range` checks that `revision` is
positive and both `actions` and `actors` are in 1 through 100. These
fields and `initial` require decimal literals. An identifier gives
`expected_model_integer` and overflow gives `constant-arithmetic`.
Omitting the revision keeps revision 1. A resolved `step` or `reference`
function must accept four unrestricted `u64` inputs. An `observe` or
`invariant` function takes one. The invariant returns `bool` and the
other hooks return unsigned values. `callback-mismatch` reports signature
and purity errors at the hook name. For builtins it checks purity only.
Use `oil check` for the complete declaration and the model runner for
replay compatibility.

[Constants](../../tests/const/) carry their exact checked `u64` values
through later initializers, unsigned bounds and direct reads. For example,
this command reports `constant-range` at the argument `SIZE`.

```bash
printf '%s\n' 'const SIZE:u64=2*4;record Slot(index:u8[0..=SIZE-1]);' \
    'fn first()->Slot{Slot(index:SIZE)}' | out/olint --context
```

The linter checks unsigned arithmetic in initializers and bounds with
the compiler's precedence and a stack of up to 512 pending operators
and parentheses. It also compares constant expressions with the declared
ranges of local bindings, direct return values, arguments and record
fields. The mask, remainder and unsigned comparison rules recognize
constant names in the same positions as decimal literals. Field labels
and qualified variant names are independent.

Supply dependencies before importers so their values are available when
checking subsequent constants and record fields. Functions see all
successfully evaluated constants. Missing definitions, unavailable
cross-file values, overdeep expressions and invalid initializers leave
the value unknown. Use `oil check` to validate imports, expression
limits, runtime arithmetic and bounds that depend on local control flow.

For [native arrays](../../tests/native-arrays/), the linter treats
`apply([a, b], f)` as a two-argument call and checks `f` against its
callback parameter. All elements contribute effects, even for an
immediate read such as `[read_byte(), 0][1]`. The array operations
`array_get(a, i)`, [`array_with(a, K, value)`](../../tests/array-with/)
and `array_set(a, i, value)` add only the effects of their operands.
A visible function or callback with any of these names keeps its own
signature. Private helpers apply only in their own file.

| Array type | Length | `array_get(a, i)` | `array_set(a, i, value)` |
| --- | --- | --- | --- |
| `[u64; N]` | 1–8 | `result<u64, u64>` | `result<[u64; N], u64>` for N up to 7 |
| `[option<T>; N]` | 1–4 | `result<option<T>, u64>` | `result<[option<T>; N], u64>` for N up to 3 |

Here `T` stands for a concrete `u64`, `bool` or `bytes`. Each option
occupies two words. Four fit in an array, but a checked update needs
another word for the result tag. Constant indexing and `array_with`
work at all four lengths. For example, `[some(false), none]` infers
`[option<bool>; 2]`. Use `let a: [option<bool>; 2] = [none, none];`
to supply a type when the first element is absent.

```oil
fn relay(a: [option<bytes>; 2]) -> result<option<bytes>, u64> {
    array_get(a, 0)
}
```

The linter follows the element type through literals, calls, immutable
aliases and copies. A successful read binds an option in a `try` or
`ok` arm. Match it to distinguish `some("")` from `none`. A successful
update binds the entire copy. Both operations preserve the original
unsigned index in `err` and evaluate their operands once in order, even
on a miss. With `--must-use`, dropping either result gives
`discarded-result`. Leaving an extracted option unread gives
`discarded-option`.

The reader rejects unsupported payloads and invalid literal lengths
for option arrays and array results. For computed lengths,
`constant-range` flags a proven overflow of these limits or a zero
length. It also flags a known out-of-bounds fixed index on an option
array. A known mismatch in option element types or option array lengths
gives `option-payload`. Missing declarations or complex expressions can
leave the type or length unknown. Use `oil check` to verify constant
indices, contextual inference, operand types and call limits.

For [scalar options](../../tests/option/), the linter recognizes
`option<u64>`, `option<bool>` and `option<bytes>`. It follows declared
types, direct `some` constructors, field projections, aliases and
resolved calls into matches in either arm order. Only `some` introduces
a payload binding.
Locals named `some` and `none` retain their meaning as bare values.
Known options cannot be propagated with `try`. The must-use checks
follow branches, complete matches and folds that consistently produce
options. Unresolved calls and complex expressions can leave the payload
unknown. Use the compiler for full contextual inference of `none`,
payload bounds and consistency across branches.

In `result<option<T>, u64>`, the success value can be `option<u64>`,
`option<bool>` or `option<bytes>`. A result annotation supplies the type
for `ok(none)`. A successful `try` or an `ok(value)` arm binds the entire
option. Match it again to get the scalar. The `err` arm binds a `u64`.

```oil
fn size(r: result<option<bytes>, u64>) -> result {
    let value = try r;
    match value {
        some(text) { ok(len(text)) }
        none { ok(0) }
    }
}
```

With `--must-use`, dropping `r` gives `discarded-result`. Leaving
`value` unread after `try` or in an `ok` arm gives `discarded-option`.
The compiler enforces result use. The option warning is a lint rule.
The linter follows matching declared result types through aliases,
branches, matches and folds. Use the compiler when a constructor takes
its type from an enclosing expression or the branch types are uncertain.

An option field takes one constructor argument and two words.
Positional and labeled constructors and updates check known
payloads. For example, `Item(label: none, ..item)` clears the field.
Omitting the label preserves it. The following command reports
`option-payload` because the new label carries a number.

```bash
printf '%s\n' 'record Item(id:u64,label:option<bytes>);' \
    'fn rename(item:Item)->Item{Item(label:some(7),..item)}' | out/olint
```

Use `oil check` for parameter and local slot limits and bounds on the
value inside `some`.

In a [generic record](../../tests/generic-options/), a field such as
`record Box<T>(item:option<T>);` requires a concrete `u64`, `bool` or
`bytes` for `T`. This also applies to plain fields sharing that parameter.
Independent parameters can still hold a slice. Standalone `option<T>`
annotations in functions remain unsupported.

Given `let b = Box(some(false));`, the projection
`Box(item:none,..b).item` has type `option<bool>`. A bare `none` can
take its type from another field, an update base or the other branch
of an `if` or `match`. If the evidence conflicts or a producer is
unresolved, the linter still checks option handling but leaves the
payload unknown. Use `oil check` for complete constructor inference
and agreement with the surrounding record type.

A fixed array also takes one field and one constructor argument.
`[u64; N]` uses N words and `[option<T>; N]` uses twice that many.
An option element can use the record's type parameter or a concrete
`u64`, `bool` or `bytes`. The array length limits above still apply.
The reader counts at most eight fields and checks the physical size
of each known record, including records in either position of a result.

| Record layout | Maximum words | Maximum words per result payload |
| --- | --- | --- |
| No array fields | 8 | 7 |
| One or more array fields | 16 | 15 |

Each type argument of a record inside a result must be a concrete
`u64`, `bool` or `bytes`. The linter tracks the two specializations
independently through aliases, `match` and `try`. For the route below,
`r.stops[0]` is an `option<u64>`. The checked read wraps that same
element type in a result so the caller can distinguish an empty stop
from an invalid index.

```oil
record Route<T>(id: u64, stops: [option<T>; 3]);

fn read_stop(reply: result<Route<u64>, u64>, i: u64) -> result<option<u64>, u64> {
    let r = try reply;
    array_get(r.stops, i)
}
```

With `--must-use`, an unread `let first = r.stops[0];` gives
`discarded-option`. An unread `let read = array_get(r.stops, i);` gives
`discarded-result`. A known out-of-bounds `r.stops[3]` gives `constant-range`.
In `Route(stops: [none, none, none], ..r)`, the base supplies the
element type. A sibling field using the same parameter can also supply
it. An unresolved producer leaves the payload unknown.

Pass the receiver and target declarations together for
[pure callbacks](../../tests/callbacks/). A named target counts as a
function use. Calling a callback parameter or forwarding it counts as
a read, including when its name matches a builtin. Calls through these
parameters are pure. The linter still checks effects in their operands
and in the receiver. It compares known signatures, permits a narrow
unsigned return to widen to `u64` and checks simple arguments against
the parameter's declared types. Unresolved targets or unknown argument
types can leave the check incomplete. Use the compiler for restrictions
on escaping callbacks, borrowing and transitive callback dependencies.

[Checked widths](../../tests/narrow/) such as `u8`, `u16`, `u32` and
refinements such as `u8[1..=127]` constrain a `u64` value. The linter
reports the underlying `u64` type in service and variant mismatches.
For example, passing a `u8` field to a variant expecting `bool` reports
`expected` as `bool` and `actual` as `u64`. Use `oil check` to verify
the bounds. A record with narrow fields can serve as a result or enum
payload. A direct unsigned payload requires plain `u64`.

[Signed widths](../../tests/signed-narrow/) `i8`, `i16`, `i32` and [`i64`](../../tests/signed-native/)
can appear in parameters, locals, return types and record fields.
`constant-range` checks the endpoints of explicit ranges such as
`i8[-128..=-1]`. It also checks decimal literals, including negative
ones, in local initializers, direct returns, arguments and record
constructors or updates. For example, `fn low() -> i8 { -129 }` reports
the error at `low`. A signed value in a variant payload mismatch appears
as `i64` for every width. The unsigned bound and remainder rules
require a known unsigned operand. They skip signed or unresolved values,
including a fold accumulator whose bare decimal seed might receive
signed context. In particular, `x < 0` can be true for a signed value.
Use `oil check` for signed interval arithmetic and conversions.

Include record declarations with their users to check constructor arity
and resolve field types. For example, this command reports two arguments
where three are required.

```bash
printf '%s\n' 'record Point(x:u64,y:u64[0..=10],on:bool);' \
    'fn origin()->Point{Point(0,0)}' | out/olint --context --only record-arity
```

Record construction itself requires no capabilities. In an update such
as `Point(y: read(), x: value, ..p)`, the base supplies the remaining
fields by name. The original record stays unchanged. Each override is
evaluated once in written order, then the base is evaluated once, even
when every field is overridden. Only values and the base can read bindings
or call functions. All these calls contribute effects.

The base must have the same nominal record type. It can be the only
argument, as in `Point(..p)`, and may have a trailing comma. The linter
checks known base types, including aliases, nested constructors and
resolved calls. Unresolved calls and complex expressions may leave the
type unknown. Use a compiler supporting updates for complete syntax,
field type and range checking.

For [generic records](../../tests/generic-records/), the linter tracks up
to four scalar arguments through annotations, positional and labeled
constructors, aliases, updates and resolved calls. For example, given
`record Pair<T>(a:T,b:T);`, `Pair(true,false).a` has type `bool`.
Passing it to a variant that expects `u64` produces `variant-payload`.
Repeated fields and an update base must agree on the type argument.
Conflicting evidence, unresolved calls and complex expressions can leave
an argument unknown. In that case the linter skips findings that depend
on that argument. Use `oil check` to validate all substitutions.

[The readings example](examples/readings.oil) exercises both variants of
an enum. This smaller example omits `Flag`. The diagnostic points to the
closing brace of the match, with a related span on the declaration of
`Flag` when using `--context`.

```bash
printf '%s\n' 'enum Reading { Count(u64), Flag(bool) }' \
    'fn read(r:Reading)->u64{match r{Reading.Count(n){n}}}' | out/olint --context
```

Pass the enum declaration with its users. A variant can be a bare tag
or carry one payload. Omit parentheses on bare tags in declarations,
constructors and patterns. A [generic enum](../../tests/native-enums/)
can have one to four type parameters, each used as a whole payload.
The concrete types are `bool`, `u64`, `bytes`, `slice` or a nongeneric
record with at most seven words, or six in a result. Both `.` and `::`
qualify tags. In `Reading<Stop, bytes>::Found(s)`, `s` must be a `Stop`.
The linter also checks constructors against known return, argument,
binding and result annotations. It follows simple instances through
aliases, typed results and branches, and can infer a single parameter
from a known payload. A recovery handler can use a generic error such
as `Failure<bytes>`. Its input and the plan's error type must agree on
the enum declaration and every type argument. Use `oil check` for
complete inference.

Payload checks recognize simple literals, typed bindings, aliases,
direct calls and field projections. A pattern with a payload introduces
a local binding in that arm only. For example,
`Event.Move(p) { Event.Count(p.x) }` checks the type of `x` on the record
declared by `Move`. A nested call inside a constructor still contributes effects.

An enum arm can have a [guard](../../tests/match-guards/) such as
`Reading.Count(n) if n != 0 { 84 / n }`. The payload binding is visible
in the guard and body. Both contribute effects. Several guards for the
same variant can precede its unconditional arm. The compiler checks
guard types and any range facts needed in the body.

A [final wildcard](../../tests/wildcards/) covers every variant still
missing an unconditional arm, including failed guards. It can be the only
arm. It binds no payload, so a bare `_` in its body can still refer to an
outer local. Result and option matches require the two named arms.

```oil
enum Reading { Count(u64), Flag(bool), Missing }
fn score(r: Reading) -> u64 {
    match r {
        Reading.Count(n) if n > 0 { n }
        Reading.Flag(on) { 0 }
        _ { 0 }
    }
}
```

Here `--must-use` reports `redundant-enum-arm` on `Flag`. Check whether a
distinct value was intended. The rule skips guarded arms, calls, bindings
and other statements, and never rewrites the match. Evaluating its
subject or a guard can have effects.

The coverage check uses a simple subject's declared or inferred enum
when available. Otherwise it checks against the enum of the first arm
if resolved. After an unknown, duplicate or mismatched arm, the linter
skips missing-arm and control-flow conclusions for that match. Unresolved
types, malformed expressions and complex subjects still require `oil check`.
For an exhaustive match the linter follows a common simple value type
or typed result across arms, including the wildcard. Inconsistent or
unknown evidence prevents subsequent checks that depend on that type.

In `p.x`, only `p` is a local read. The comparison checks can suggest
edits for `p.x == p.x` and `0 > p.y`. They leave calls such as
`next().x == next().x` alone because evaluating each call can have effects.

Calls and deferred handlers can refer to functions later in the same
file or in later files. The linter walks these references in source order
and reports each edge back to a function on the current call path. An
unresolved reference in a partial bundle cannot establish a cycle.
Pass imported files explicitly to include their declarations in the check.

Generic functions participate in the same call, effect and unused-parameter
checks. For a signature such as `fn first<T, U>(a: T, _b: U) -> T { a }`,
the linter follows the first argument's type through aliases and nested
calls. For example, `Reading.Count(first(true, 1))` reports a
`variant-payload` mismatch when `Count` expects `u64`. Service checks use
the same inference. For `fn unwrap<T, E>(r: result<T, E>, fallback: T) -> T`,
the success type of `r` and the type of `fallback` must agree. The linter
also follows generic result payloads through calls, aliases, `match` and
`try`. Arguments matching the return parameter must all have
the same known type (`u64`, `bool`, `bytes` or `slice`). Unknown or
conflicting types suppress the inference. Use `oil check` to validate
all type arguments and the function body.

For `run(plan, service)` and `run(plan, first, second)`, the linter combines
the requirements of all handlers in `defer`, `and_then` and `recover`,
including handlers that might be skipped. It follows parentheses and
immutable local aliases. Constructing a plan requires only the effects
of its eager arguments.
Unresolved handlers or complex plan expressions at `run` suppress the
plan deficit and the enclosing function's unused-effect check.

A handler takes a `u64` input and one or two services. Each service can
be `u64`, `bool` or `bytes`. Recovery instead takes the exact error type
as its first input. All handlers must accept each parameter's full range
and return the same [`result<u64, E>`](../../tests/typed-effects/). A
handler parameter declared as `u8`, `u16` or `u32` triggers `invalid-handler`
even without an explicit range. The service check recognizes literals,
parameters, annotated locals, simple aliases, resolved field accesses
and calls to declared functions. When the counts agree, it reports the
first proven type mismatch in argument order. An unresolved expression
in one position does not prevent checking the other.

`let x = try read();` consumes the result and binds its success payload.
For [typed results](../../tests/typed/), the linter follows a declared
payload through a simple call, local annotation, parameter or alias.
Both `ok` and `err` arms introduce payload bindings in either order. The
linter checks known payloads used as services or enum arguments. It leaves
unknown payloads from complex expressions to the compiler.
An unread payload can trigger `unused-binding` in strict mode. On failure,
the error becomes the value of the immediately enclosing block, which
may be a branch or fold body. The linter checks for a missing final
expression, a known non-result value or an incompatible function return
type. Complex expressions with uncertain types are left to the compiler.

The unread-result check follows calls, constructors, `run`, type annotations,
parameters and simple aliases. An `if` or exhaustive `match` contributes
a result only when all final arm expressions are known results. A fold requires
a known result in both the initializer and the body. If every path returns
a best-effort `write_error`, only `unchecked-diagnostic` applies.

[Borrowed slice](../../tests/borrows/) parameters and local views participate
in the same scope, shadowing and unread-binding checks as ordinary names.
Calls using views still require the underlying effects. Use `oil check`
to reject writes through a view and loans that escape their scope.

The strict handle check follows bare names and immutable aliases in the
same function. A close in a direct statement, a binding initializer
(including `try`) or a direct match scrutinee marks the handle closed in
that block and its nested blocks. A close inside a branch or loop does
not mark the handle closed after the block. The check skips computed handles, closes through
helper functions, arbitrary nested expressions and paths across iterations.
Deliberate probes for stale-handle errors may trigger this rule.

Control flow and value proofs use local expression shapes. Indirect exits,
general algebraic reasoning, arbitrary nested fold initializers and
whole-program reachability are outside this analysis. Scope tracking
assumes the compiler's maximum of 64 live slots.
The [indexer's input limits](../oindex/README.md#scope-and-verification)
apply, including a 2 MiB combined source limit. Hosted extern declarations
are outside the supported grammar.

Run `bootstrap/tools/olint/verify.sh` to build a temporary compiler from
[the current source](../../oil.oil) and check both generated executables.
Set `QEMU_AARCH64` on Linux x64 or `QEMU_X86_64` on Linux ARM64 to the
user-mode emulator path for execution and byte comparisons on both CPUs.
The examples with expected compiler diagnostics then run against both
freshly built native compilers.
Verification uses Bash, Python 3 and `readelf`. It covers positive and
negative examples, suggested edits, compiler primitive signatures,
cleanup targets, interpolation fields, generic and bare enum patterns,
large reports, malformed bundles and a scan of bootstrap Oil files.
The corpus includes incomplete bundles and deliberate failures. The scan
compares structured reader errors as well as findings on both targets.
The checked application bundles must always parse and pass default lint.

Set `OIL_REFERENCE` to the absolute path of the reference `oil` executable
to also check the record examples, diagnostics and comparison edits
against its type checker. The reference compiler can check library
modules without a native `main` entry point.

## Updating compiler contracts

The linter uses the compiler's capability bits, including `network`.
For example, both `loopback_listen` and `loopback_port` require `local`
and `network`. Missing-capability reports show whichever of the two
the caller still needs. The internal result and unknown-call flags
occupy separate bits above the low 32 capability bits.

[The catalogue generator](tests/catalogue.py) reads the `capability` parser
and literal `builtin` and `inline_builtin` registrations in
[the compiler](../../oil.oil). After changing a registration, run from
the repository root

```bash
python3 bootstrap/tools/olint/tests/catalogue.py --write
bootstrap/tools/olint/verify.sh
```

Review [the generated table](builtins.oil) and the marked effect labels in
[the JSON reporter](report.oil) together with the compiler change. Without
`--write` the generator performs a read-only consistency check. Verification
also compiles typed call sites for every registered primitive, then checks
the missing effects, result warnings and cleanup eligibility for the
same calls. No call is
executed during these probes. New argument types, registration syntax or
overload conventions may require changes to the generator and probes.
Python is only used to update and test the checked-in Oil sources.
