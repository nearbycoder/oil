# Lifecycle regressions

These [Oil models](../README.md) check the order of events in a bounded
simulation. Each failure report contains a generated schedule, the smaller
replay and a trace beginning at the initial state. The implementation and
reference advance separately on each event.

Run from the repository root on Linux x64 or ARM64.

```sh
bootstrap/models/lifecycle/verify.sh
```

On x64, set `QEMU_AARCH64` to a user-mode emulator to repeat every test
using the ARM64 seed and ARM64 programs. The verifier uses Bash, standard
Unix utilities and the checked-in Oil compiler. The compiled models need
only the Linux kernel.

To replay one regression, use Bash from the repository root. The buggy
program deliberately exits 1. The repair exits 0.

```bash
(
    set -eu
    cd bootstrap/models/lifecycle
    case "$(uname -m)" in
        x86_64) oil=../../seeds/oil-linux-x64 ;;
        aarch64) oil=../../seeds/oil-linux-arm64 ;;
        *) exit 1 ;;
    esac
    d=$(mktemp -d)
    trap 'rm -rf "$d"' EXIT
    example=cancellation
    fault=bug
    extra=()
    if [[ -f $example/handlers.oil ]]; then extra+=("$example/handlers.oil"); fi
    for version in "$fault" fixed; do
        "$oil" model "${extra[@]}" "$example/$version.oil" "$example/model.oil" -o "$d/$version"
    done
    token=$(sed -n 's/.*"replay":"\([^"]*\)".*/\1/p' "$example/$fault.json")
    "$d/$fault" --replay "$token" || test "$?" = 1
    "$d/fixed" --replay "$token"
)
```

## Cancellation

Each actor has one listener and space for one queued callback.
Actions 0–3 register, enqueue, cancel and dispatch. Cancellation revokes a
queued callback, even if the actor registers again before dispatch.
A new listener can enqueue once the stale callback drains.

The [trace](cancellation/bug.json) shows actor 1 registering at tick 5,
queuing at tick 9 and cancelling at tick 13. At tick 18 the faulty version
dispatches the callback. The [reference](cancellation/model.oil) expects
the listener to stay cancelled. Each decimal digit of the observation
represents one actor, with actor 0 on the right. State 5 means delivered
and 4 means cancelled. The [repair](cancellation/fixed.oil) checks the
revocation flag before dispatch.

## Retry budgets

Set `example=retry` and keep `fault=bug` in the replay script. Action 0
sets the retry allowance to the actor ID. Action 1 runs an injected
[service](retry/model.oil) that fails its first N calls, where N is
the second actor ID. Action 2 clears the state. An allowance can be used
once. The model carries a `result` through a fold, skipping further
service calls after success. The reference computes the outcome directly.

The [trace](retry/bug.json) starts with two retries and four failures.
The faulty implementation makes only two calls. The [repair](retry/fixed.oil)
allows the initial call plus two retries. States 101–106 record success
and 201–205 record exhaustion. The last digit counts service calls. The
verifier covers all 36 pairs of allowances and failure counts in 0–5,
including success on the final available attempt.

## Resource release

Set `example=release` and choose `fault=duplicate` or `fault=leak`. Two
actors share one simulated resource. Actions 0–3 acquire it, finish
successfully, enter recovery and finish recovery. Only the owner may
change an active resource. The implementation counts each acquisition
and every invocation of the [close handler](release/handlers.oil).

Both faults reduce to the same three events. The actor acquires the
resource, encounters an error and completes recovery. The visible state
matches the reference in both cases. The invariant requires acquisitions
to equal closes plus the number of active resources. It detects
[two closes](release/duplicate.json) in raw state 10020 and
[no close](release/leak.json) in raw state 10000. The
[repair](release/fixed.oil) recovers first, then invokes one common
finalizer on both paths. Its final ledger is 10010.

## Inclusive deadlines

Set `example=deadline` and `fault=bug`. An application can use
[deadline/fixed.oil](deadline/fixed.oil) on its own. Its `deadline`
handler accepts an absolute cutoff, takes the current tick as an injected
`u64` service, and passes the cutoff through on success. It returns
`err(1)` after the deadline and `err(2)` for cutoffs too large to fit
a 63-bit result payload. The [clock example](deadline/clock.oil) also
checks the largest cutoff, a full-width tick and an upstream failure.

```oil
let gate = defer(deadline, cutoff);
let plan = and_then(gate, receipt);
run(plan, now)
```

In the [model](deadline/model.oil), action 0 starts an operation with
5, 10 or 15 ticks according to actor ID. Action 1 attempts to complete
it for the owner. Action 2 advances virtual time. The gate runs when
completion is attempted. On success, the receipt records unused ticks.
The reference compares elapsed time with the actor's allowance.

The [trace](deadline/bug.json) starts at tick 6 and finishes at tick 11.
The faulty gate rejects the completion at equality (state 7). The repair
accepts it with zero ticks remaining (state 4). This inclusive rule differs
from [lease expiry](../lease.oil), where the lease ends at the cutoff.

## Verification scope

[verify.sh](verify.sh) regenerates failures with seed 152 and compares
the JSON byte for byte. Both the original failing prefix and the reduced
schedule must fail on the faulty implementation and pass after repair.
Removing any single event and its delay from the reduced replay must clear
the failure. Each repaired model also completes 4,096 runs of 256 events.
Events run sequentially on virtual time. Passing these checks does not
prove every interleaving safe.
