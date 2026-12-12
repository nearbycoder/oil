# Fallible bindings

In the self-hosted Linux compiler, `let name = try expression;` evaluates
a `result` once. Success binds its payload as a `u64` in the range
0 through 18,446,744,073,709,551,615. Failure skips the remaining statements
and returns the same tagged error from the **innermost block**. The block
must end in a `result` expression. The binding cannot have a type annotation.

In [bindings.oil](bindings.oil), the first binding in `checkout` skips
the discount service if the original price is an error. The second skips
payment if the service fails.

```oil
let cents = try price;
let amount = try run(defer(half_price, cents), eligible);
write("paid ");
ok(amount)
```

The checker still requires the effects of both the operand and the
remaining statements. In `recover_price`, an error leaves the selected
`if` arm and the surrounding function handles the error with `match`.
In `scan`, an error becomes the fold accumulator for the next iteration.

Run `bootstrap/tests/try/verify.sh` from the repository root. By default
the script rebuilds the compiler from source using the host seed. To test
a candidate, pass its path as the first argument or set `OIL`. The script
checks valid and invalid builds on both Linux targets and runs the native
executable. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the
emulator path to run the other executable too.
