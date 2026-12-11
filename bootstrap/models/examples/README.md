# Replaying a full queue and a late reply

Run both regressions from the repository root on Linux x64 or ARM64.
The script uses Bash, standard Unix utilities and the checked-in Oil seed.
It builds in a temporary directory and removes the executables on exit.

```sh
bootstrap/models/examples/verify.sh
```

## Reproduce an example

Run this block in Bash from the repository root. Keep either or both
`reproduce` calls. The first two runner commands for each example deliberately
exit 1 with a JSON mismatch. Both commands on the fix should exit 0.

```bash
(
    set -eu
    cd bootstrap/models/examples
    case "$(uname -m)" in
        x86_64) target=linux-x64 ;;
        aarch64) target=linux-arm64 ;;
        *) exit 1 ;;
    esac
    oil="../../seeds/oil-$target"
    d=$(mktemp -d)
    trap 'rm -rf "$d"' EXIT

    reproduce() {
        local example=$1 version token
        for version in bug fixed; do
            "$oil" model "$example/$version.oil" "$example/model.oil" \
                -o "$d/$example-$version" --target "$target"
        done
        token=$(cat "$example/reduced.token")
        "$d/$example-bug" --seed 152 || test "$?" = 1
        "$d/$example-bug" --replay "$token" || test "$?" = 1
        "$d/$example-fixed" --replay "$token"
        "$d/$example-fixed" --seed 152
    }

    reproduce queue
    reproduce timeout
)
```

Use `original.token` in place of `reduced.token` to replay the whole
failing prefix. Each event has two digits for the actor, two for the
action and one for the delay in ticks. Replay uses those events directly.
Only a generated failure invokes the shrinker.

## BoundedQueue

Three actors share a three-slot ring. Action 0 pushes the actor's tag
(`actor + 1`) unless the queue is full. Action 1 pops the oldest item
unless the queue is empty. The [model](queue/model.oil) checks that the
occupied slots form a contiguous run from the head. It compares their
read order with a list encoded as decimal digits, oldest first.

Seed 152 reduces 31 events to [four](queue/reduced.token). At tick 6,
actors 0, 1 and 2 push in that order. At tick 11, actor 2 pops. The
[bug](queue/bug.oil) sees equal head and tail indices and leaves `123`
in the ring. A full ring also has equal indices. The [fix](queue/fixed.oil)
checks the count and leaves `23`, matching the reference.

## RequestTimeout

Two clients share one request slot. Action 0 submits if the slot is free,
action 1 delivers a reply for that actor and action 2 polls. Only a reply
for the pending client can complete a request. Expiration runs before
each action, so a new request can start at the previous deadline.
The [model](timeout/model.oil) stores an absolute deadline and checks it
against elapsed time since submission. The invariant checks client tags,
terminal states and the range of deadlines.

Seed 152 reduces 26 events to [three](timeout/reduced.token). Actor 1
submits at tick 3, polls at tick 12 and receives a reply at tick 13.
The request is valid for ten ticks, including tick 3 through tick 12.
The [bug](timeout/bug.oil) accepts the reply at the deadline (state `4`).
The [fix](timeout/fixed.oil) expires the request first (state `6`).

## What verification covers

[verify.sh](verify.sh) compares two seeded failures byte for byte, checks
both saved tokens on both builds and compares the reduced trace with its
replay. Removing any one event and its delay from either reduced token
makes that bug pass. The script also exercises wraparound, full and empty
operations, replies before and after expiry, and slot reuse at the deadline.
Each fix runs the original search (100 runs of 32 steps) and a larger
search (4,096 runs of 256 steps).

These are bounded checks. Events run sequentially, producer tags can
repeat and replies identify clients without request IDs. Time advances
only at events, by 0–9 virtual ticks each. The [runner](../README.md)
tries up to 512 single-event deletions. A reduced trace may have a
shorter alternative, and passing schedules leave other behaviors untested.
