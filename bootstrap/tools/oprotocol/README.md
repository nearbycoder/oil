# Static protocols for Oil

`oprotocol` specializes a constrained function for named record types.
It emits ordinary freestanding Oil with direct calls. The
[ranking example](ranking.oprotocol) uses one algorithm to select the
highest bid and the fastest open route. The two records have different
layouts and different comparison rules.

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

`oprotocol [FILE]` reads one file or stdin. Exit 0 means the source was
lowered successfully. Always check the generated Oil with the seed. An
input or resolution error exits 2 with empty stdout and a code followed
by a zero-based byte offset on stderr. For instance, deleting the
`impl Ranked for Route` block reports `missing_impl` at `Route` in the
instantiation. I/O errors give an errno instead of an offset. A failed
write can leave a partial file.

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
fn higher_bid(a: Bid, b: Bid) -> bool { a.price > b.price }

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

## Resolution rules

* The entire input shares one top-level namespace. Records, enums and
  constants precede functions and instantiations. Protocols, mappings and
  functions can refer forward. `Self` is reserved at the top level.
  Method names belong to their protocol.
  [The counter example](tests/nested.oprotocol) implements two protocols
  that both declare `step` for the same record.
* Each protocol and concrete record pair has at most one implementation.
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
  protocol bound. It must appear in an input. Each template needs at least
  one named instantiation and each template and record pair gets one
  name. Call `better_bid(a, b)` directly. Both `better(a, b)` and
  `better<Bid>(a, b)` report `use_named_instance`. Builtins, `main` and
  special forms such as `try` and `range` cannot be generated call
  targets. There is no inference, overload selection, blanket
  implementation, default method or automatic specialization.
* Use the parameter as a complete input or return type, a local
  `let winner: T = ...` annotation or the qualifier in `T::ahead(...)`.
  A parameter that collides with a declaration is ambiguous. Other uses
  of its exact identifier, including fields, labels, shadowing bindings,
  constructors and nested type arguments, are rejected. Matching text in
  comments and string literals does not trigger substitution.
* Contract signatures accept ordinary non-generic records, `u8`, `u16`,
  `u32`, `u64`, `bool`, `bytes`, `slice` and `unit` for returns. Narrow
  integers must match by spelling. Borrows, explicit ranges, typed results,
  enums, generic records and generic implementation functions are outside
  this signature subset. Ordinary Oil code in the bundle can still use
  those features. Only non-generic records can implement a protocol.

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
| Implementations per input | 256 |
| Named instantiations per input | 256 |
| Generated source | 4 MiB |

These limits are independent of the [seed limits](../../README.md#implementation-boundaries).
For example, each field of a record argument consumes a parameter word.

## Verify

Run `bootstrap/tools/oprotocol/verify.sh` with Bash and Python 3. It
builds temporary compilers from [Oil](../../oil.oil), builds both Linux
targets, checks their ELF layouts and runs native tests. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to a user-mode emulator
to run both compilers, both lowerers and both generated program targets.

The suite compares source, diagnostics and binary images across CPUs.
It compares the ranking executable with handwritten direct calls and
a mapped build, exercises forward and nested dispatch, checks omissions
of every published capability, tests the resource limits and rejects
malformed or ambiguous inputs. It also checks that
the seed rejects invalid concrete calls and undeclared body effects
after a successful lowering.
