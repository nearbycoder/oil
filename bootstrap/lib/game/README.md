# Deterministic game simulation

Pass the desired Oil sources before the calling program to either
[Linux seed](../../README.md). The library reads no system clock or devices.
The caller supplies elapsed time and game state. Each file stands alone.

## Fixed steps

[clock.oil](clock.oil) is pure. Start with phase 0. For each display frame,
supply elapsed **nanoseconds**, a simulation frequency from 1 to 1,000,000,000 Hz,
and a maximum of 0 to 4,294,967,295 simulation steps. For example, this loop
counts ticks at 60 Hz with room for four catch-up steps per frame.

```oil
fn main() -> unit needs { stdout } {
    let total = fold i in range(1000) with state = 0 {
        let phase = game_clock_phase(state);
        match game_clock_frame(phase, 1000000, 60, 4) {
            ok(frame) {
                let ticks = wrap_add(state / 1000000000, game_clock_steps(frame));
                wrap_add(wrap_mul(ticks, 1000000000), game_clock_phase(frame))
            }
            err(code) { state }
        }
    };
    print(total / 1000000000)
}
```

The loop prints 60 after 1,000 one-millisecond frames. With
`game_clock_frame(phase, elapsed_ns, hz, budget)`, any u64 duration is
valid. On success, `game_clock_steps(frame)` is the update count and
`game_clock_phase(frame)` is the remaining fraction in billionths of a
tick. Carry just that fraction forward. `game_clock_late(frame)` is true
if the budget discarded excess whole steps. A zero budget still advances
the fraction. Pass zero elapsed time to freeze the clock.

`game_clock_wait_ns(phase, hz)` returns the smallest whole number of
nanoseconds until a step is due. Both operations return `err(1)` for an
invalid phase (one billion or greater), rate or budget. Use only successful
frame values with the three extractors.

## Reproducible random streams

[random.oil](random.oil) needs `native` for a single caller-owned cell per
stream. Use disjoint slots in the workspace `[0, 4194304)`. All four
functions return a result.

* `game_random_seed(slot, seed)` writes and returns the seed modulo
  2,147,483,647, mapping zero to one. Reading `cell(slot)` gives the exact
  state for later restoration via the same function.
* `game_random_jump(slot, draws)` advances by any u64 number of **raw**
  MINSTD draws and returns the resulting state. The recurrence is
  `state = (48271 * state) % 2147483647`. A jump takes 64 squarings
  even when skipping a long stretch of the stream.
* `game_random_below(slot, bound)` samples `[0, bound)` for bounds from
  1 through 2,147,483,646. Rejection removes the incomplete bucket at
  the end of the range, so a call can consume more than one raw draw.
* `game_random_shuffle(slot, start, count)` shuffles a contiguous span of
  full-width workspace cells in place with Fisher-Yates and returns count.
  An empty or single-element span consumes no randomness.

An invalid slot, uninitialized or out-of-range state, bad bound or invalid
shuffle span returns `err(1)`. A span containing the stream cell returns
`err(2)`. Errors leave memory unchanged. This generator is predictable
and intended for simulation only.

## Input between ticks

[input.oil](input.oil) is pure. Assign buttons to the low 21 bits of a mask.
Each controller starts with state 0. Supply the resulting state to the next
call, including across display frames where no simulation tick was due.

1. Feed snapshots to `game_input_sample(state, held)` or supply individual
   events with `game_input_event(state, mask, down)`. A mask may contain
   multiple buttons. Both return the new state in `ok`.
2. On the next simulation tick inspect `game_input_held(state)`,
   `game_input_pressed(state)` and `game_input_released(state)`. All are
   masks. A short tap can appear in both edge sets. Duplicate events add
   no edge. The sets preserve neither order nor multiplicity.
3. For the next tick use **the held mask alone** as state, even if the
   same display frame has several more simulation steps. This consumes
   all edges exactly once.

For menu navigation keep one age per repeating button, starting at 0.
Call `game_input_age(previous, state, button)` once per tick **before**
consuming edges. Its success value is zero when up and one on a fresh
press. Otherwise it increments up to 2^63 − 1. A release followed by a
press restarts the age. `game_input_repeat(age, delay, period)` fires on
age 1, then on age 1 + delay and every period ticks thereafter. Either
timing parameter set to zero disables repeats. Use the pressed mask
directly to respond to taps that ended before the tick.

States fit 63 bits. The sample, event and age operations return `err(1)`
for oversized states or masks. Age requires exactly one button bit.

## Continuous rectangle collisions

[sweep.oil](sweep.oil) is pure. `game_sweep(x, y, w, h, end_x, end_y,
bx, by, bw, bh)` moves one axis-aligned rectangle linearly from its
minimum corner (x, y) to (end_x, end_y), testing against a stationary
rectangle at (bx, by). Each input fits 30 bits. All four dimensions must
be positive. Invalid fields return `err(1)`.

On success `ok(0)` means no collision. For any other `ok(hit)`,
`game_hit_num(hit) / game_hit_den(hit)` is the exact time of first contact
as a fraction of this step. The fraction need not be reduced. Keep both
integers to avoid truncating a fractional step. `game_hit_axes(hit)`
describes the contact.

| Value | Meaning |
|---|---|
| 1 | Entry on X |
| 2 | Entry on Y |
| 3 | Both axes enter at the same instant |
| 4 | Interiors already overlap at time zero |

A touching start counts only when moving into the obstacle. Entry exactly
at the destination counts. Sliding along an edge and grazing a corner
without entering are misses. To select the earliest obstacle, initialize
the best hit to 0 and replace it whenever
`game_hit_before(candidate, best)` is true. Exact ties retain the first
obstacle. This tests one linear translation without rotation or resizing.
The caller chooses how to resolve overlap or respond to contact.

## Tile navigation

[nav.oil](nav.oil) computes shortest four-way routes to the nearest goal.
`game_nav_cells(width, height)` is a pure storage planner. Reserve its
success value in consecutive workspace cells starting at `start`. Both
dimensions must be positive. There are three cells per tile, so at most
1,398,101 tiles fit when starting at zero. All other calls need `native`.

For N tiles, fill the first N cells in row-major order with 0 (floor),
1 (wall) or 2 (goal). Tile indices are relative to `start` and range
from 0 through N − 1. Leave the following 2N cells for distances and
queue storage.

* `game_nav_build(start, width, height)` checks the map and returns the
  number of reachable tiles, including goals. No goals gives zero.
  This takes linear time. Rebuild after any map change and keep both
  dimensions fixed between rebuilds.
* `game_nav_distance(start, width, height, tile)` returns the minimum
  number of steps to a goal. `game_nav_step` with the same arguments
  returns the next tile on a shortest path or the tile itself on a goal.
  Both queries take constant time and require a successful build.
* `game_nav_move(start, width, height, tile, direction)` tests one manual
  move and returns its destination. It reads only the original map and
  works before building. Directions 0 through 3 mean north, east, south,
  west. This is also the order used to break shortest-path ties.

Results use `err(1)` for invalid dimensions or workspace bounds, `err(2)`
for invalid map values, tile indices or directions, and `err(3)` for
blocked moves and unreachable routes. A failed build leaves the workspace
untouched.

## Verify

Run `bootstrap/lib/game/verify.sh` from the repository root. Bash and Python 3
are needed only for tests. Both targets are built and the host programs run.
Set `QEMU_AARCH64` on Linux x64 or `QEMU_X86_64` on Linux ARM64 to an
absolute emulator path to compare output images across seeds and execute
both targets. The clock oracle uses unbounded integer arithmetic. Random streams are checked against
modular exponentiation, including the seed-1 state after 10,000 draws.
Input tests track simultaneous transitions with independent Python sets.
Sweeps are compared with exact intersections of open time intervals.
Navigation tests compare the shared field to a fresh search from every tile.
