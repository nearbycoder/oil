# Generic functions in the self-hosted compiler

The compiler infers type arguments from values, including the fields of
[generic records](../generic-records/).

```oil
record Pair<T>(first: T, second: T);

fn choose<T>(flag: bool, a: T, b: T) -> T {
    if flag { a } else { b }
}

fn left<T>(p: Pair<T>) -> T { p.first }

fn main() -> unit needs { stdout } {
    print(choose(true, "ready", "waiting"));
    let numbers: Pair<u64> = Pair(first: 42, second: 7);
    print(choose(false, 0, left(numbers)))
}
```

This prints `ready` and `42`. In the second call, `left` infers `T` as
`u64` from `Pair<u64>`. The alternatives passed to `choose` must agree.
For example, `choose(true, 0, false)` fails at compile time.

Declare one to four distinct type parameters with names starting in
`A` through `Z`. Each must appear in a function parameter. Type arguments
can be `u64`, `bool`, `bytes`, ordinary `slice` or a type parameter from the
calling function. [Forwarding](pass/forwarding.oil) shows how independent
type arguments flow through nested calls and local annotations.

The compiler checks one shared body. It may pass a value on, bind it,
select it in a branch or carry it through a [fold](pass/folds.oil).
An unconstrained type parameter cannot be used as a number or a condition.
[Concrete parameters](pass/mixed.oil) can still include records, typed
results, [options](../option/) and borrowed slices. Those types cannot
substitute for `T`.
Either payload of [`result<T, E>`](../parametric/) can supply a type
argument. A [narrow integer](../narrow/) passed as `T` gives the full
`u64` type. Use concrete annotations to enforce bounds. Write type
arguments on record annotations and let calls infer them. Generic
functions cannot be exported.

## Verification

Run from the repository root on Linux x64, Linux ARM64 or Apple silicon.

```sh
bootstrap/tests/generics/verify.sh
```

An optional argument selects a directory of rebuilt seeds. On Linux,
set `QEMU_AARCH64` or `QEMU_X86_64` to the other architecture's emulator
to run both compilers and compare their images byte for byte. Each Linux
compiler builds both targets. Apple silicon runs the native macOS seed.

The runner checks output against adjacent `.out` files, compiles all 256
ordered substitutions for a four-parameter function in one program, and
checks rejection diagnostics in both check and build modes. It also
compares the generated binaries for a generic selector and the equivalent
concrete selector for each supported type.
