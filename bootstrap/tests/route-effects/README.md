# Routes through deferred service plans

[route.oil](route.oil) passes a `Route<u64>` with three optional stops
through deferred handlers. Every handler returns
`result<Route<u64>, RouteError>`. The two services are a live
[scope handle](../../lib/effect/scope.oil) and the stop index.

```oil
let select = and_then(defer(load, 7), select_stop);
let plan = and_then(recover(select, cancel_pending), publish);
report(run(plan, scope, 1))
```

The first three runs select an absent stop, a present zero and 42.
An invalid lookup cancels the scope with reason 125. The recovery
handler returns the original `RouteError.Past(18446744073709551615)`,
so publication is skipped. The next lookup observes
`RouteError.Cancelled(125)`.

A second scope receives a cancellation **between** loading and selection.
The check sees reason zero. Requesting cancellation again leaves the
first reason intact. The named error crosses `recover` and `try` and
publication is skipped again. See the [expected trace](route.out).
Cancellation is cooperative. Handlers decide where to check the scope
and how to handle an earlier error.

## Handler contract

- `defer` still captures one `u64` when the plan is built. The success
  type can be `u64` or a concrete record, including an instantiation
  such as `Route<bytes>`. The handler itself must have a concrete signature.
- `and_then` takes the exact success type. `recover` takes the exact
  error type. Each step keeps the same result pair and one or two
  positional services. `run` evaluates those services once, left to right,
  and requires every handler's declared capabilities, even on skipped paths.
- The [compiler](../../oil.oil) stores the extra word count for the
  widest continuation in plan slot 67. It copies just the active payload past
  the result tag. Each handler still has a 16-word argument budget
  including services. A 15-word array record fits with one service.
  The [strict check for deferred writes](../deferred-loans/) still
  applies to the unconditional first handler.

## Verify on Linux

From the repository root, run the following on x64. On ARM64 set
`QEMU_X86_64` to the x64 emulator instead.

```sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 bootstrap/tests/route-effects/verify.sh --both
```

The [verifier](verify.py) builds temporary compilers from the checkout.
Pass a directory containing staged `oil-linux-x64` and `oil-linux-arm64`
compilers to use those instead. With no emulator, omit `--both` to build
for both targets and execute only native programs.

The suite checks and builds with `--must-use --strict-borrows`.
It runs the example and passes a [15-word record](widths.oil) through
each continuation. An earlier argument must survive each call. A full
32-step plan traces service evaluation across two runs. Both compiler
hosts must emit identical images per target.
Rejections check exact diagnostics, exit status and absence of an image
or map. They include mismatched substitutions, an incompatible `try`,
missing capabilities, a dropped result and a write during a live loan.
