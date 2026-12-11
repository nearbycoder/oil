# Deterministic models in Oil

Two actors read the same counter and each commits an increment. A stale
write leaves the counter at 1. The reference expects 2. Oil can find this
interleaving, remove unrelated events, and replay it against a fix.

The design draws on [Tear](https://github.com/anomalyco/tear). The
self-hosted compiler generates a standalone Linux test executable. It
needs no packages, interpreter, system clock or external scheduler.

## Reproduce a lost update

Start in the repository root on Linux x64 or ARM64. Build into an empty
directory because Oil creates output files exclusively.

```sh
cd bootstrap
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
oil="./seeds/oil-$target"
d=$(mktemp -d)
"$oil" check models/bug.oil models/counter.oil
"$oil" model models/bug.oil models/counter.oil -o "$d/bug" --target "$target"
"$oil" model models/fixed.oil models/counter.oil -o "$d/fixed" --target "$target"
"$d/bug" --seed 42
```

The last command deliberately exits 1. The first failure occurs eight
actions into run two. The runner reduces that failing prefix to four
actions. Each actor reads zero before either commits. The second commit
overwrites the first increment.

Replay the exact events on both builds. The first command with
`--replay` exits 1 and the corrected version exits 0.

```sh
token=oil1.Counter.01009000050101000017
"$d/bug" --replay "$token"
"$d/fixed" --replay "$token"
"$d/fixed" --seed 42 --runs 100 --steps 32
```

The final command checks 3,200 transitions. Keep the token as a regression
case. Unlike a seed, it fixes the actual events and their timing even
when the generator changes.

## Declare a model

Write the implementation as a pure transition function. Write a simpler
reference and an invariant separately. Put the declaration last in the
combined source, with its fields in the order shown. The same
[model](counter.oil) works with both the [bug](bug.oil) and the
[repair](fixed.oil).

```oil
model Counter {
    initial 0;
    actions 2;
    actors 2;
    step update;
    reference expected;
    observe visible;
    invariant valid;
}
```

* `initial` is the implementation's starting u64. Each run resets it.
  The reference starts at `observe(initial)`. Omit `observe` for identity.
* `actions` and `actors` are counts from 1 through 100. IDs start at 0.
  Each event selects an actor and an action and advances time by 0 to 9
  ticks. Time starts at 0 for each run.
* `step(state, action, actor, now) -> u64` and
  `reference(state, action, actor, now) -> u64` take four u64 values.
  Each receives its own previous state and the same event. The time
  argument is the absolute virtual time after the advance.
* `observe(state) -> u64` projects implementation state into reference
  state. The counter hides private snapshots of the two reads.
* `invariant(state) -> bool` checks the raw implementation state at
  initialization and after every event. A false result takes priority
  over a simultaneous mismatch between observed and expected state.

The compiler checks each callback's signature and rejects capabilities.
Represent I/O outcomes, retries or dropped deliveries as explicit actions.
Split a logical operation into multiple events wherever another actor
could intervene. The runner schedules these events sequentially. It cannot
intercept arbitrary system calls or explore hidden thread interleavings.
The search is bounded and a passing run leaves unvisited schedules possible.

`oil check` validates the model and generated runner. `oil model` selects
the runner even if an application declares `main`. Ordinary `oil build`
requires `main` and omits the generated test harness. The compiler accepts
one final model per build, with a name of up to 64 ASCII identifier bytes.
These commands use the self-hosted compiler. The Rust frontend, web
playground and Wasm backend do not yet parse this declaration.

## Test a timeout without sleeping

[Lease](lease.oil) supplies the simulated clock to a deferred Oil handler.
Play three attempts to acquire a ten-tick lease. Actor 0 gets the lease at
tick 0, actor 1 is denied at tick 9, and actor 2 gets it at tick 10.

```sh
"$oil" model models/lease.oil -o "$d/lease" --target "$target"
"$d/lease" --replay oil1.Lease.000000100902001
```

## Agent and CI contract

* Use `--seed N` (default 1, unsigned 64-bit), `--runs N` (default 100,
  range 1–4096) and `--steps N` (default 32, range 1–256). Each option can
  appear once. SplitMix64 draws actor, action and delay in order by
  reducing successive words modulo their respective bounds. Its stream
  continues between runs.
* Alternatively, pass only `--replay TOKEN`. A token begins with
  `oil1.ModelName.` followed by five decimal digits per event. Two encode
  the actor, two encode the action and one encodes the delay. An empty
  suffix tests initialization alone. A replay stops at the first failure
  and never shrinks. Change the model name when the event meanings change.
* Exit 0 means the checks passed. Exit 1 means an invariant or comparison
  failed. Both write one JSON object with schema `oil.model.v1` to stdout.
  Invalid options and invalid tokens exit 2 with a diagnostic on stderr.
* `runs` counts runs started. `checkedSteps` counts events through the
  first failure, excluding replay and shrink attempts. Seeds and u64
  states are decimal strings so JavaScript preserves every bit.
* Generated failures include `originalReplay`, `replay`, `trace`,
  `failure` and `shrinkComplete`. Each trace starts with the initial state.
  Its remaining entries include actor, action, virtual time, raw state,
  observed state and expected state. Store `replay` with the test.
* The shrinker attempts up to 512 individual deletions. Each deletion
  removes the event's delay as well. After a successful deletion, it
  restarts at the beginning and discards events beyond the new failure.
  It preserves the failure category (`invariant` or `mismatch`).
  `shrinkComplete: true` means no single remaining event can be removed
  while preserving that category. A shorter sequence may still exist.

Run `bootstrap/verify.sh` from the project root to exercise the compiler
and the [model suite](verify.sh). For a separate generator and counter
implementation, run `python3 bootstrap/models/verify_counter.py`. This
optional test checks JSON, original and reduced traces, deletion of each
remaining event, replay on the repair and both examples at maximum budget.
