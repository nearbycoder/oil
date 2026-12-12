# Deferred plans with two services

A Linux Oil handler takes a `u64` input, followed by one or two services,
and returns a `result`. Each service can independently be a `u64`, `bool`
or `bytes`. Services are positional. Every handler in a plan must accept
the same number and types in the same order, including recovery handlers.

In [plan.oil](plan.oil), `authorize`, `deliver` and `fallback` each accept
a destination (`bytes`) and an access decision (`bool`).

```oil
let pending = defer(authorize, request());
let send = and_then(pending, deliver);
let safe = recover(send, fallback);
let one = run(safe, "north", true);
let two = run(safe, "south", false);
```

`defer` evaluates `request()` once. Each `run` evaluates its service
expressions once, from left to right. A handler receives both values
along with the initial input or the preceding result's payload.
`and_then` runs on success and `recover` runs on failure. Both runs
require the union of all handlers' capabilities, including handlers
that a particular run skips.

The compiler rejects `run(safe, "north")` with `missing second service`.
It also rejects extra services, wrong argument types and incompatible
handlers when checking the source. Existing one-service plans still
use `run(plan, service)`.

Run `bootstrap/tests/services/verify.sh` from the repository root.
Pass a host compiler path as the first argument to test a candidate.
The script builds both Linux targets, runs the host executables and
checks diagnostic messages. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64`
on ARM64 to the emulator path to run the guest executables too.
