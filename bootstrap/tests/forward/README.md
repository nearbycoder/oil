# Forward calls in native Oil

A function can call another function declared later in the same source or in
another file passed to the same Linux compiler invocation. For example, these
two files can be passed as `oil build app.oil math.oil -o demo`.

```oil
// app.oil
fn main() -> unit needs { stdout } {
    print(twice(21))
}
```

```oil
// math.oil
fn twice(n: u64) -> u64 {
    wrap_add(n, n)
}
```

The compiler checks each call against the callee's signature and effects.
It rejects recursive cycles, including calls in unused functions and
references to handlers in `defer`, `and_then` and `recover` even when the plan
never runs. The `recursive call cycle` diagnostic points to the name that
closes the cycle.

## Verification

Run from the repository root with Bash and Python 3. The suite generates
temporary source files and executables. It runs a 4,096-function chain on
the usual 8 MiB Linux stack.

```sh
bootstrap/tests/forward/verify.sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 bootstrap/tests/forward/verify.sh
OIL_SEED=./out/oil bootstrap/tests/forward/verify.sh
```

The suite always builds Linux x64 and ARM64 images and compares separate
inputs with the same source joined by newlines. It runs the host programs.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the other target
and compare each target's output bytes across both checked-in compilers.
Set `OIL_SEED` to test a single host compiler instead. QEMU still runs the
other target's programs when configured.

The suite compiles [graph-order.oil](graph-order.oil) with callers first
and again in the expected depth-first postorder. The two images must match
byte for byte on each target. This checks the order of calls, arguments,
deferred handlers and disconnected functions.

Other checks cover shared callees, name collisions, branches, guarded
arithmetic, malformed bodies and cycle diagnostics. Rejected programs must
report the expected file, byte offsets, line and column in `check --json`
and leave no executable after `build`.
