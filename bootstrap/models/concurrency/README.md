# Testing concurrency with Oil

A schedule can put a post between a waiter's check and its decision to
sleep. These [models](../README.md) make that boundary an explicit event.
Each example comes with a faulty transition, a repair, an independent
reference and a saved failure trace.

Run from the repository root on Linux x64 or ARM64. Pass example names
after the script to limit the run. Set `QEMU_AARCH64` to the user-mode
emulator on x64 to compile and run every check again with the ARM64 seed.

```sh
bootstrap/models/concurrency/verify.sh
bootstrap/models/concurrency/verify.sh wakeup
```

To reproduce a failure from the repository root, run this in Bash.
The faulty build deliberately exits 1. The repair must exit 0.

```bash
(
    set -eu
    cd bootstrap/models/concurrency
    case "$(uname -m)" in
        x86_64) oil=../../seeds/oil-linux-x64 ;;
        aarch64) oil=../../seeds/oil-linux-arm64 ;;
        *) exit 1 ;;
    esac
    example=wakeup
    d=$(mktemp -d)
    trap 'rm -rf "$d"' EXIT
    for variant in bug fixed; do
        "$oil" model "$example/$variant.oil" "$example/model.oil" -o "$d/$variant"
    done
    token=$(sed -n 's/.*"replay":"\([^"]*\)".*/\1/p' "$example/failure.json")
    "$d/bug" --replay "$token" || test "$?" = 1
    "$d/fixed" --replay "$token"
)
```

## How the checks work

[verify.sh](verify.sh) checks every generated failure against the saved
JSON, including its reduced trace. It replays both schedules on both
versions and drops each event in turn from the smaller one to confirm
single-event minimality. The repair runs 4,096 seeded schedules of 256
events and hand-written regression cases.

[explore.oil](explore.oil) independently searches faulty implementations
in increasing order of schedule length. It prints a shortest failing
replay for the specified delay choices. The normal model runner must
reproduce it and the repair must pass it. A shortest replay can be
smaller than the schedule found by removing individual events from
a seeded run. For example, [breaker](breaker/failure.json) shrinks to
five events. The exhaustive run finds a four-event failure.

Each `checks.txt` starts with three numbers giving the search depth,
number of delay choices starting at zero and expected minimum failure
length. The alphabet size is the product of actor, action and delay
counts. Each path number in that base encodes events least significant
digit first, with actor varying fastest, then action, then delay.
The repair runs every schedule at full depth. Every prefix must preserve
the invariant and match the reference. Each following test line specifies
a final observation and five-digit events (two actor digits, two action
digits, one delay).

All simulation and exploration runs in freestanding Oil. Bash and standard
Unix tools build the examples and compare reports. The scheduling model
uses sequential transitions and a virtual clock. Real threads, I/O and
interleavings within one event are outside the search.

## Lost wakeup

In [wakeup](wakeup/model.oil), action 0 checks a sticky permit, 1 commits
to sleep and 2 posts. The [failure](wakeup/failure.json) leaves a waiter
asleep with a posted permit. The [repair](wakeup/fixed.oil) checks again
when parking. A single waiter suffices because the post itself represents
the other side of the race. Multiple unconsumed posts coalesce.

## Ownership epochs

Two workers take turns owning one resource. Actions 0, 1 and 2 prepare
a write, hand over ownership and try to commit. In the [trace](fence/failure.json)
the original worker owns the resource again by commit time. The
[fix](fence/fixed.oil) checks the ticket against the complete ownership
epoch. The reference revokes outstanding writes on each transfer. A new
prepare replaces the single outstanding ticket.

## Fan-in and duplicate replies

Three workers each owe one reply. Action 0 delivers a result and 1 consumes
a complete batch. In [fanin](fanin/model.oil), a deferred handler uses a bit
set to guard the countdown. The invariant catches a duplicate consuming a
second slot before a false completion is published. Observations are the
source mask plus 10 for a published batch. A new batch assumes messages
belong to its own generation.

## Rate limiting

[Bucket](bucket/model.oil) admits a burst of three and replenishes one
permit every five virtual ticks. Action 0 requests a permit and 1 polls.
A poll must preserve the partial progress of a refill. The reference
tracks projected time to a full bucket. Observations encode that absolute
tick multiplied by 1,000 plus the number of accepted requests.
The exhaustive check covers all ten delays for each of four events.

## Backpressure

[Pressure](pressure/model.oil) uses four sequence numbers and a window of
two frames. Actor ID plus one selects the frame. Action 0 sends in order
when there is credit. Action 1 acknowledges every frame through that
number. The [failure](pressure/failure.json) counts the first frame twice.
The reference derives the window directly from the number sent and the
last cumulative acknowledgement. Those values form the two observed digits.

## Redelivery after restart

In [redelivery](redelivery/model.oil), action 0 applies the transfer
identified by the actor. Action 1 restarts the consumer. The persisted
balance and receipt mask change atomically. Replaying an ID after restart
must leave the balance unchanged. A typed deferred plan skips the commit
for a duplicate. This model assumes atomic storage and includes no disk I/O.

## Cancellation during a race

In [race](race/model.oil), action 0 completes the actor's task, 1 cancels
that task and 2 starts a new race after both workers have settled. The
first success wins. The [replay](race/failure.json) completes one worker
and cancels the other at the same tick. The order of events in the token
determines the winner, even when the clock does not move.

## Worker handoff

Three clients share a lock with one waiting slot in
[handoff](handoff/model.oil). Actions 0–3 request, release, accept and
cancel. The invariant rules out a grant in flight and an active owner at
the same time. A released lock stays reserved until the designated worker
accepts or cancels its grant. Extra requests are ignored while reserved.

## Cyclic barrier

All three workers must arrive before any may depart. In
[barrier](barrier/model.oil), action 0 arrives and 1 leaves. A worker
that has left must wait until the other two have cleared the barrier.
The [trace](barrier/failure.json) catches the last arrival leaving first
and then re-entering its own generation. The reference tracks departures
separately from arrivals.

## Out-of-order mailbox

Actor IDs 0–3 supply payloads 1–4 to a bounded [mailbox](mailbox/model.oil).
Action 0 receives a payload and 1 resets a complete stream. A single
arrival may unblock the entire buffer. The reference derives the longest
contiguous prefix directly from the received set. Observations encode the
set mask followed by four decimal places for the emitted stream.

## Bounded fairness

In [fairness](fairness/model.oil), an actor subscribes with action 0
and withdraws with 2. Action 1 asks the scheduler to grant one turn to
a ready subscriber. The reference checks that no available turn goes
unused. The invariant also requires a continuously ready client to be
served within three grants. The [failure](fairness/failure.json) meets
the first condition while violating the second. The bound counts grants,
so it assumes service opportunities continue to occur.

## Debounced delivery

In [debounce](debounce/model.oil), action 0 replaces the pending value
with the actor's tag. Action 1 checks whether six quiet ticks have elapsed.
Action 2 flushes immediately. An edit is processed in token order, so it
can also supersede a value whose timer has not been serviced yet.
[The repair](debounce/fixed.oil) rearms the timer on every edit. The
exhaustive run includes all ten possible delays for each of three events.

## Circuit breaker

[Breaker](breaker/model.oil) serializes access to a service. Action 0
attempts a call. Success (1) closes the circuit, while failure (2) starts
a three-tick cooldown. At the cutoff the first requester may probe.
Elapsed time alone must never admit another request while that probe is
in flight. Only the owner can report the result. The model has no probe
timeout, so an absent response blocks future calls.

## Broadcast retention

[Broadcast](broadcast/model.oil) tracks a two-message retention window
and two subscriber cursors. Action 0 publishes globally, 1 reads one
message for the actor and 2 skips to the current tail for that actor.
The reference uses independent backlog sizes. It blocks publication when
either reader still needs both slots. This check models retention and
backpressure, leaving payload ordering to the mailbox example.

## Consistent snapshots

[Snapshot](snapshot/model.oil) splits a two-field publication into a
first write (0) and a second write (1). A reader samples the first field
and version (2), then reads the second field and validates the version (3).
The [fault](snapshot/failure.json) accepts two identical odd versions
during a partially published update. The [repair](snapshot/fixed.oil)
also requires an even version. This example tests the protocol at explicit
event boundaries. It models neither hardware memory reordering nor the
memory barriers a threaded implementation would need.
