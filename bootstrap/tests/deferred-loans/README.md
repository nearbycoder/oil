# Deferred writes during a live loan

In the [ownership probe](../ownership-probes/) `indirect.deferred-15`,
`defer(store, 15)` captures the input before the borrow begins. The call
to `run(plan, 33)` writes byte 15 while the view of bytes 14 through 17
is live. The ordinary program reads `OPQR` and then `O!QR` through the
same view. With `--strict-borrows` the [compiler](../../oil.oil) reports
`write overlaps borrowed slice` at the start of `run` (byte 612).
Changing the input to 18 leaves both samples at `OPQR` in both modes.

```oil
fn store(p: u64, x: u64) -> result needs { native } {
    ok(packed_set(p, x))
}

fn main() -> unit needs { native } {
    let plan = defer(store, 15);
    borrow view = packed_slice(14, 4);
    let _discard_write = run(plan, 33);
}
```

## What is checked

* Construction evaluates the input once. The first handler runs only
  when the plan is invoked. Its unused branch selector in plan slot 4
  holds the input operand for strict checking. Extending a plan copies
  that operand along with the handler descriptor.
* Every `run` has its own argument row. The compiler places the captured
  input first and saves one or two services as they are evaluated.
  After checking the service types and the combined effects, it applies
  the first handler's [helper summary](../helper-loans/). Nested and
  repeated invocations leave the original plan unchanged.
* A write in an eager `ok` or `err` payload can supply a summary, as can
  a write evaluating a plan input or service. A straight-line wrapper
  can forward the summary to the caller that supplies the missing bounds.

The check covers the unconditional first handler. Later `and_then` and
`recover` steps depend on the preceding result and receive its payload.
Their stores remain unchecked by this rule, even when they execute.
Unknown destinations, conditional stores and additional writes beyond
the selected helper summary can also escape detection.

## Verify

Run from the repository root on Linux with Bash and Python 3.

```sh
bootstrap/tests/deferred-loans/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/deferred-loans/verify.sh --both
```

On ARM64 set `QEMU_X86_64` for the other compiler host. An optional
directory argument selects staged `oil-linux-x64` and `oil-linux-arm64`
compilers. Otherwise the runner builds from source with the native seed.

The [runner](verify.py) checks 47 ordinary traces on each host. It requires
23 exact overlap diagnostics with and without `--must-use` and runs all
24 stable controls in strict mode, comparing their images and maps byte
for byte. Rejected builds must exit 2 and leave neither file. Separate
cases check recovery with `--all`, missing effects on a skipped handler,
a wrong service type and a callback shadowing the handler name.
