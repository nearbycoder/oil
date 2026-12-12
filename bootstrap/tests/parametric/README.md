# Generic result payloads

A [generic function](../generics/) can infer type parameters from either
side of a [typed result](../typed/). In [unwrap.oil](pass/unwrap.oil),
the result supplies both types and the fallback must agree with the
success type.

```oil
fn unwrap<T, E>(r: result<T, E>, fallback: T) -> T {
    match r {
        ok(value) { value }
        err(problem) { fallback }
    }
}

fn main() -> unit needs { stdout } {
    let status: result<bytes, bool> = err(false);
    print(unwrap(status, "missing"))
}
```

The annotation supplies the type of the absent success value. An
[inline constructor](pass/constructors.oil) can infer its active type
when the other side is concrete, already known from an earlier argument,
or the same type variable. Both types are checked even if only one arm
runs. For example, two inputs sharing
`E` must agree on the error type [even when both succeed](fail/hidden-error.oil).
[Forwarding with `try`](pass/forwarding.oil) preserves that error type while
allowing a different success type.

Type variables can stand for `u64`, `bool`, `bytes`, an ordinary `slice`, or
a type variable of the caller. A [concrete record or enum](pass/nominal.oil)
can occupy the other side of the result. Borrowed slices cannot be
returned in a result. The [numeric shorthand](pass/legacy.oil) `result`
and `result<u64, u64>` remain interchangeable after substitution.

## Verification

Run `bootstrap/tests/parametric/verify.sh [SEEDS_DIRECTORY]` on Linux x64,
Linux ARM64 or Apple silicon. The runner checks the examples, both arms
of all 16 ordered scalar pairs, and [diagnostics](fail/expected.tsv) in
both check and build modes. On Linux, set `QEMU_AARCH64` or `QEMU_X86_64`
to the other architecture's emulator to run both compilers and compare
their output binaries for each target.
