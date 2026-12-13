# Static protocols for Oil

`oprotocol` specializes a constrained function for named record types.
It emits ordinary freestanding Oil with direct calls. Use
[`--specialize`](#specialize-at-the-call-site) to select instances at
typed calls. The default mode keeps the 0.2 named instantiations. The
[ranking example](ranking.oprotocol) uses one algorithm to select the
highest bid and the fastest open route. The two records have different
layouts and different comparison rules. The [tank gauges](tanks.oprotocol)
combine signed measurements, a callback and a fallible method.
The [batch example](tests/batches.oprotocol) shares one implementation
across several concrete types of a generic record. The
[settings example](tests/defaults.oprotocol) fills missing values in
generic option fields.

## Run the example

Run in Bash from the repository root on Linux x64. On ARM64 change
`host` to `linux-arm64`. Use separate input and output paths.

```bash
set -euo pipefail
host=linux-x64
dir=bootstrap/tools/oprotocol
work=$(mktemp -d)
oil=bootstrap/seeds/oil-$host
"$dir/build.sh" "$work/oprotocol" "$host"
"$work/oprotocol" "$dir/ranking.oprotocol" > "$work/ranking.oil"
"$oil" check --json "$work/ranking.oil"
"$oil" build "$work/ranking.oil" -o "$work/ranking"
"$work/ranking"
```

The program prints

```text
High bid 42
Open route in minutes 9
```

`oprotocol [--specialize [--report]] [FILE]` reads one file or stdin.
Exit 0 means the source was lowered successfully. Always check the
generated Oil with the seed. An input or resolution error exits 2
with empty stdout and a code followed by a zero-based byte offset
on stderr. For instance, deleting the
`impl Ranked for Route` block reports `missing_impl` at `Route` in the
instantiation. I/O errors give an errno instead of an offset. A failed
write can leave a partial file.

## Specialize at the call site

The [transit example](delays.oprotocol) adds the delays at two stops.
One feed supplies minutes. Another reports whether the passenger missed
a connection, which costs ten minutes. Each record carries a stop key
and an optional reading. An absent reading contributes zero.

```oil
record Reading<Key, Value>(stop: Key, value: option<Value>);
protocol Delay { fn minutes(r: Self) -> u64; }
impl<K> Delay for Reading<K, u64> { minutes = measured; }
impl Delay for Reading<bytes, bool> { minutes = connection; }

fn total<T: Delay>(a: T, b: T) -> u64 {
    wrap_add(T::minutes(a), T::minutes(b))
}
```

Run with the variables and lowerer from the first section.

```bash
"$work/oprotocol" --specialize "$dir/delays.oprotocol" > "$work/delays.oil"
"$work/oprotocol" --specialize --report "$dir/delays.oprotocol"
"$oil" check --json --must-use --strict-borrows "$work/delays.oil"
"$oil" build --must-use --strict-borrows "$work/delays.oil" -o "$work/delays" --target "$host"
"$work/delays"
```

The program prints `12`, `10` and `7` on separate lines. Both
`total<Reading<bytes, u64>>(...)` calls use one function that calls
`measured` twice. The `total<Reading<bytes, bool>>(...)` call selects
a second function that calls `connection` twice. The unused declaration
`instantiate total<Reading<u64, u64>> as by_id;` adds no function.

* Give the concrete record type explicitly. A constrained template can
  forward its own parameter with a call such as `total<T>(a, b)`.
  `total(a, b)` fails with `expected_type_argument`. Ordinary Oil generic
  functions still use the seed's inference rules.
* The lowerer keeps all ordinary functions, including library entry points
  and private helpers. Calls in those bodies start the work queue. For
  each selected template and ordered concrete type, follow calls in its
  body once. Calls inside an unused template request nothing. This counts
  syntactic uses in retained code, including both branches of an `if`.
* A matching `instantiate` supplies the shared name for both forms of
  call. Every declared instance still needs a valid implementation.
  Without an alias the lowerer generates a private name in first-use
  order. It reserves `__oprotocol_` followed by three digits when generating
  such names. Use an alias for a stable name in a public interface.
* Calling `total<Reading<bytes, bytes>>` fails with `missing_impl` at
  `Reading`. Adding both a generic key implementation and a specific
  key implementation for that payload fails with `overlapping_impl`
  at the second record name. Identical coverage gives `duplicate_impl`.
  The same coherence checks apply to unused implementations.

`--specialize --report` performs the same expansion and writes one
`oil.oprotocol.v1` JSON object to stdout. `instanceCount` counts emitted
functions and `sourceBytes` measures the complete generated file. Each
entry in `instances` identifies the template, concrete type without
trivia, generated name, zero-based byte offset and byte length of the
function. Run both commands on the same input. The [measurement
run](#measure-specializations) uses native maps to measure machine code.

## Measure tank levels

A float measures water depth from the bottom. An ultrasonic gauge
measures the air gap from the top. In a 2000 mm tank, a depth of 970 mm
with a correction of −5 mm puts the water 35 mm below the midpoint.
An air gap of 880 mm with a correction of +10 mm puts it 130 mm above.

The [example](tanks.oprotocol) selects channels with a pure callback.
`select` returns the reading or a fault identifying a skipped channel.
Only successful readings reach `deviation`. The correction is limited to
±20 mm, so the seed can prove the result fits the declared interval.

```oil
protocol Gauge {
    fn select(sample: Self, enabled: fn(u64) -> bool) -> result<Self, Fault>;
    fn deviation(sample: Self, correction: i64[-20..=20]) -> i64[-1020..=1020];
}
```

Run these commands after building the tool above.

```bash
"$work/oprotocol" "$dir/tanks.oprotocol" > "$work/tanks.oil"
"$oil" check --strict-borrows --must-use --json "$work/tanks.oil"
"$oil" build --map "$work/tanks.map" "$work/tanks.oil" -o "$work/tanks"
"$work/tanks"
```

```text
Deviation in mm -35
Deviation in mm 130
Offline channel 2
Excluded channel 3
```

In `report_echo`, the annotated local becomes
`let reading: result<EchoGauge, Fault> = select_echo(sample, enabled);`.
The success arm calls `echo_delta` directly. The supplied `enabled`
callback remains an ordinary Oil callback.

## Declare, implement and instantiate

A protocol lists required signatures. Each method receives a `Self`
value first and can take additional `Self` arguments or return `Self`.
Map every member to an ordinary function by name. The implementation
chooses how to interpret the record.

```oil
record Bid(price: u64);

protocol Ranked {
    fn ahead(candidate: Self, current: Self) -> bool;
}

impl Ranked for Bid { ahead = higher_bid; }
private fn higher_bid(a: Bid, b: Bid) -> bool { a.price > b.price }

fn better<T: Ranked>(a: T, b: T) -> T {
    if T::ahead(b, a) { b } else { a }
}

instantiate better<Bid> as better_bid;

fn main() -> unit needs { stdout } {
    print(better_bid(Bid(15), Bid(42)).price)
}
```

At the instantiation site the tool emits

```oil
fn better_bid(a: Bid, b: Bid) -> Bid {
    if higher_bid(b, a) { b } else { a }
}
```

The original records, concrete functions and callers stay in the output.
The protocol, implementation block and template disappear. Each
specialization adds one function. There is no runtime method table.

The generated `better_bid` can call `higher_bid` because both are in the
same output file. The lowerer preserves `private fn` on ordinary Oil
functions, including generic implementation targets. Keep each output
in its own file when compiling with other sources. Concatenating files
would give their callers access to each other's private helpers.

Named instances are shared. A constrained template marked `private`
fails with `private_template` before any output is written. The modifier
is also invalid on protocol methods and `instantiate` declarations.
`private fn main` fails with `private_main`. The word `private` remains
available as a function or parameter name.

## Reuse an implementation for a generic record

In [batches.oprotocol](tests/batches.oprotocol), counts add for any label
type. Alarm flags use a separate function for byte-string labels.

```oil
record Batch<Label, Value>(label: Label, value: Value);

protocol Merge {
    fn combine(a: Self, b: Self) -> Self;
}

impl<Key> Merge for Batch<Key, u64> { combine = total; }
impl Merge for Batch<bytes, bool> { combine = alarm; }

fn total<K>(x: Batch<K, u64>, y: Batch<K, u64>) -> Batch<K, u64> {
    Batch(value: wrap_add(x.value, y.value), ..x)
}
```

Specify every argument when requesting an instance. These two functions
call the same `total`. Oil infers its scalar parameter at each direct call.

```oil
instantiate merge_three<Batch<bytes, u64>> as by_name;
instantiate merge_three<Batch<u64, u64>> as by_id;
```

Run the complete example with the variables from the first section.

```bash
"$work/oprotocol" "$dir/tests/batches.oprotocol" > "$work/batches.oil"
"$oil" check --strict-borrows --must-use --json "$work/batches.oil"
"$oil" build "$work/batches.oil" -o "$work/batches"
"$work/batches"
```

```text
bolts 28
42
oven
```

An `impl` can bind one to four distinct type parameters. Each name must
start with an uppercase letter, avoid `Self` and top-level names, and
appear in the record arguments. A fixed argument or a concrete instance
argument must be `u64`, `bool`, `bytes` or `slice`. An option field
restricts its payload further, as described below. Repeating a parameter
requires equal types in those positions. For example, `Pair<X, X>` covers
four pairs and `Pair<X, Y>` covers sixteen.

The lowerer checks all possible argument lists for each protocol and
record declaration, including types never requested by `instantiate`.
The second conflicting record name gets the diagnostic.

| First implementation | Second implementation | Resolution |
| --- | --- | --- |
| `Pair<X, X>` | `Pair<u64, bool>` | Disjoint, both allowed |
| `Pair<X, X>` | `Pair<Y, Y>` | `duplicate_impl` for identical coverage |
| `Pair<X, bool>` | `Pair<u64, Y>` | `overlapping_impl` at the shared type `Pair<u64, bool>` |
| `Pair<X, Y>` | `Pair<bytes, bool>` | `overlapping_impl` even for a single concrete exception |

Each mapped function must declare as many scalar type parameters as
the `impl`. Their names and declaration order may differ. The first
argument must preserve the same record, fixed arguments and repeated
positions. Each additional `Self` and a `Self` return must match that
receiver exactly. A fully concrete implementation maps to a non-generic
function. All targets remain ordinary Oil functions in the output.
Their scalar parameters and those of records may be named `Self`, but
cannot shadow a record, enum or constant.

## Fill a missing setting

In [defaults.oprotocol](tests/defaults.oprotocol), an explicit `false`
turns sound off. Clearing the setting with `none` restores its default.
The same template supplies a numeric retry limit.

```oil
record Setting<Key, Value>(key: Key, value: option<Value>);

protocol Defaults { fn fill(setting: Self) -> Self; }
impl<K> Defaults for Setting<K, bool> { fill = enable; }
impl Defaults for Setting<bytes, u64> { fill = retry_limit; }

fn with_default<T: Defaults>(s: T) -> T {
    match s.value {
        some(value) { s }
        none { T::fill(s) }
    }
}

instantiate with_default<Setting<bytes, bool>> as flag;
instantiate with_default<Setting<bytes, u64>> as retries;
```

Any record parameter used in an [option field](../../tests/generic-options/)
must be fixed to `u64`, `bool` or `bytes` in implementations, instances
and contract signatures. This applies even if a plain field also uses
that parameter. Here `Key` can still be generic or take `slice`.
`impl<K, V> Defaults for Setting<K, V>` fails with
`invalid_option_argument` at `V`. The mapped Oil function would need an
abstract option payload, even if the only requested instance used `bool`.

Run with the variables from the first section.

```bash
"$work/oprotocol" "$dir/tests/defaults.oprotocol" > "$work/defaults.oil"
"$oil" check --strict-borrows --must-use --json "$work/defaults.oil"
"$oil" build --strict-borrows --must-use "$work/defaults.oil" -o "$work/defaults"
"$work/defaults"
```

```text
sound off
sound on
retries 3
```

## Resolution rules

* The entire input shares one top-level namespace. Records, enums and
  constants precede functions and instantiations. Protocols, mappings and
  functions can refer forward. `Self` is reserved at the top level.
  Method names belong to their protocol.
  [The counter example](tests/nested.oprotocol) implements two protocols
  that both declare `step` for the same record.
* A protocol can have at most one implementation for a concrete record type.
  Record identity includes all ordered type arguments.
  Each member needs exactly one mapping. Missing, extra and repeated
  mappings fail, including in unused implementations. A record with
  identical fields and a different name needs its own implementation.
* After replacing `Self`, each target must match the ordered parameter
  types, result and declared `needs` set exactly. Parameter names and
  capability order may differ. A method declaring `needs { stdout }`
  requires that permission on both its target and any template calling it.
  The template can also require other capabilities. The lowerer checks
  method names and argument counts and never adds permissions.
* Each constrained function has one uppercase type parameter with one
  protocol bound. It must appear in an input. In the default mode each
  template needs at least one named instantiation. Give each concrete
  type one name per template and call `better_bid(a, b)` directly.
  Without `--specialize`, both `better(a, b)` and `better<Bid>(a, b)`
  report `use_named_instance`. Builtins, `main` and
  special forms such as `try` and `range` cannot be generated call
  targets. Neither mode provides fallback implementations, priority
  order or default methods.
* Use the parameter as a complete input or return type, either payload of
  an explicit `result<T, Error>` or `result<Value, T>`, a corresponding
  local `let` annotation or the qualifier in `T::ahead(...)`. With
  `--specialize`, a constrained call can also forward `T` as its sole
  type argument.
  A parameter that collides with a declaration is ambiguous. Other uses
  of its exact identifier, including fields, labels, shadowing bindings,
  constructors and scalar type arguments, are rejected. Matching text in
  comments and literal text does not trigger substitution. Within a
  template such as `f"T::get {T::get(v, 1)}"`, only the call inside
  braces is a method dispatch. Oil 0.4 enum qualifiers such as
  `Reading<u64, bytes>::Value` pass through to the compiler.

## Contract types

The first parameter of each method must be exactly `Self`. Other
parameters and the return type can use these forms.

| Form | Agreement between method and target |
| --- | --- |
| `i64`, `i64[-20..=20]` | Both inclusive endpoints must match. A bare `i64` spans the full signed domain. |
| `u8`, `u16`, `u32`, `u64`, `bool`, `bytes`, `slice`, return-only `unit` | Exact type name, including the unsigned width |
| Non-generic record or enum | Same declaration, even for identical layouts |
| `Limits<u64, bool>` | Same generic record, arity and ordered scalar arguments. Option payload positions exclude `slice`. |
| `option<bytes>` | Same payload from `u64`, `bool`, `bytes` |
| `result<Self, Fault>` | Both payloads must agree after substitution. Use unrestricted `u64`, `bool`, `bytes`, `slice`, a non-generic record or a non-generic enum. |
| Parameter-only `fn(u64, bool) -> bool` | Same ordered inputs and return under the [pure callback rules](../../tests/callbacks/). A trailing comma is optional. |

[Signed bounds](../../tests/signed-native/) are decimal literals with
an optional minus. The lowerer rejects malformed intervals, overflow and
reversed endpoints even in unused protocols. It compares numeric values,
so `-0` equals `0` and `-007` equals `-7`. A wider input or narrower
output still fails the exact comparison. No signed type matches an
unsigned type. The original source spelling survives in emitted code.

An implementation target that a template's callback would intercept
causes `shadowed_method_target` at the dispatch. This check covers every
requested instance. A conflicting mapping for a method the template
never calls is harmless.

The [payload test](tests/payloads.oprotocol) uses a typed result as the
only input containing the template parameter. It also passes a generic
record, an enum, an option and a two-argument callback through methods.
Keep `i64` inside a non-generic record when using it as a result payload.
The seed checks the seven-word payload limit. The seed cannot encode a
[generic record](../../tests/generic-records/) in a result. The lowerer
reports `generic_record_payload` if such an implementation would put
`Self` in a result, or an instance would put the template parameter in
a result signature or local annotation. Options, callback inputs and
generic record arguments cannot hold the implementing record. Borrows,
explicit unsigned intervals and shorthand `result` remain outside the
contract subset. Ordinary Oil declarations can still use them.

## Integration limits

This is a separate source step. The seeds and project tools accept the
**generated** file. Give the lowerer one closed input without `use` or
`model` declarations. It reads no dependencies, launches no compiler and
runs no input code. Build the tool with Bash, awk and a seed. The build
uses a temporary copy of the [index scanner](../oindex/scan.oil) with
stderr diagnostics and shares [declaration helpers](../oindex/declarations.oil)
and the [capability and builtin table](../olint/builtins.oil).

The seed checks expression types, field access, ranges, record widths,
ordinary calls, body effects and cycles **for the requested concrete
instances**. A template can still rely on a field shared by the selected
records. There is no separate proof that it works for every future
implementation. Seed diagnostics and `build --map` locations refer to the
generated file. Keep that file alongside the map.

| Resource | Limit |
| --- | ---: |
| Input | 2 MiB |
| Scanner tokens | 524,288 |
| Nested delimiters | 8,192 |
| Declarations including methods, implementations and instances | 16,384 |
| Methods per protocol | 16 |
| Parameters per function or method | 16 |
| Type parameters per implementation | 4 |
| Concrete argument lists per record declaration | 256 |
| Implementations per input | 256 |
| Named and automatically created instances combined | 256 |
| Generated source | 4 MiB |

These limits are independent of the [seed limits](../../README.md#implementation-boundaries).
For example, each field of a record argument consumes a parameter word.
One reusable implementation counts once, regardless of how many types
it covers. Each distinct anonymous specialization consumes one instance
and one declaration. A named instantiation consumes both even if unused.

## Verify

Run `bootstrap/tools/oprotocol/verify.sh` with Bash and Python 3. It
builds temporary compilers from [Oil](../../oil.oil), builds both Linux
targets, checks their ELF layouts and runs native tests. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to a user-mode emulator
to run both compilers, both lowerers and both generated program targets.

The suite compares source, diagnostics and binary images across CPUs.
It compares ranking, batch, settings and signed boundary programs with
handwritten direct calls, checks mapped builds and compares ordinary
builds with `--strict-borrows --must-use`. Tests cover both signed extremes,
range mismatches, inactive payloads, callback capture, forward and nested
dispatch, every published capability and the resource limits. The suite
compiles two separately lowered files with different private helpers of
the same name and checks that removing one leaves its caller unresolved.
It also runs all 256 ordered four-argument types through one shared
implementation and through 256 distinct implementations. It checks all
676 ordered pairs of two-argument patterns without requesting an instance.
Nine implementations cover all 144 argument lists for a record with
two optional and two unrestricted parameters.
Invalid concrete calls, overflow and effect violations must fail in the
compiler without creating an executable or map.

## Measure specializations

Run from the repository root. Set the emulator as above to execute both
targets. The tests go to stderr and the JSON measurements go to stdout.

```sh
bootstrap/tools/oprotocol/verify.sh --bench
```

The [recorded run](delays.measure.json) used Linux x64 on an AMD Ryzen
AI MAX+ 395. The compiler rebuilt from checkout `30b8e769` matched the
[Linux x64 seed](../../SHA256SUMS). The host lowerer took a median
0.356 ms with `--specialize` on [delays.oprotocol](delays.oprotocol).
Its two functions occupied 124 and 130 bytes of the 975-byte source.
The host compiler built that file with `build --must-use --strict-borrows`
and `--target` as shown below. Both programs printed `12`, `10` and `7`.

| Target | Instances | Native bytes in both functions | ELF bytes | Median build | Execution |
| --- | ---: | ---: | ---: | ---: | --- |
| `linux-x64` | 2 | 148 | 18,428 | 0.488 ms | Native |
| `linux-arm64` | 2 | 264 | 16,660 | 0.496 ms | QEMU 11.1.4 |

[measure.py](measure.py) times seven fresh processes per command after
one warmup. Wall times include launch and I/O on a shared machine.
Build time covers the entire generated program. Checking, map creation,
reporting, execution and byte comparisons are outside the timers.
Each build uses a fresh output path and must reproduce the mapped
image. The [map format](../oaddr/README.md) gives the start and end of
each function. The script checks the two direct call destinations in
each body against the implementation symbols. The verifier also compares
both images byte for byte with handwritten direct calls.
