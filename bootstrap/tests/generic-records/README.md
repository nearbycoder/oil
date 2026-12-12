# Generic records in the self-hosted compiler

A constructor infers its type arguments from the fields. Both fields of
this pair must have the same type. The function infers `T` from its
argument and returns a pair of that same type.

```oil
record Pair<T>(first: T, second: T);

fn reverse<T>(p: Pair<T>) -> Pair<T> {
    Pair(p.second, p.first)
}

fn main() -> unit needs { stdout } {
    let words: Pair<bytes> = Pair("left", "right");
    let numbers = Pair(first: 1, second: 2);
    print(reverse(words).first);
    print(Pair(first: 7, ..numbers).first)
}
```

This prints `right` and `7`. [Updates](pass/updates.oil) keep the base's
type arguments even if every field is replaced. A different declaration
with the same fields is a distinct type. So are `Pair<bool>` and
`Pair<u64>`. The compiler checks one shared function body and uses one
register per scalar field and two per optional field.

## Limits of this experiment

* Declare one to four distinct type parameters. Each must occur in at
  least one field. Type parameters are local to the declaration.
* Each argument can be `u64`, `bool`, `bytes`, an ordinary `slice` or a
  [generic function's](../generics/) type parameter. A borrowed slice
  cannot escape into a record. A concrete field can still declare `bool`
  or an unsigned integer with optional inclusive bounds. Bounds on a type argument are
  unsupported. A generic field instantiated with `u64` has the full range.
* Write all type arguments in annotations. Constructor calls infer them
  from positional or labeled fields and the optional final update base.
* An [optional field](../generic-options/) can supply the only occurrence
  of a parameter. For `record Box<T>(item:option<T>);`, use `Box(some(0))`
  or `let b: Box<u64> = Box(none);`. The payload must resolve to `u64`,
  `bool` or `bytes`. Other parameters can still represent slices.
* Records cannot substitute for scalar type variables. Nested records,
  generic record payloads of results or enums, and record parameters or
  returns on exports are unsupported. The limits of eight record words and
  16 flattened argument slots still apply.

## Verification

From the repository root on Linux x64 or ARM64, run
`bootstrap/tests/generic-records/verify.sh`. With Python 3 and the native
seed it builds temporary compilers for both targets and checks their
self-rebuilds. To use staged compilers instead, pass the directory
containing `oil-linux-x64` and `oil-linux-arm64` as the sole argument.

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the other
architecture's emulator to run both compilers, execute both targets and
compare images byte for byte. The [runner](verify.py) checks all 256
ordered scalar substitutions with one nominal slot left, compares
generic and concrete code, checks detailed call diagnostics, and
requires [invalid programs](fail/expected.tsv) to fail both checking and
building without creating an executable.
