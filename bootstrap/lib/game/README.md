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

## Verify

Run `bootstrap/lib/game/verify.sh` from the repository root. Bash and Python 3
are needed only for tests. Both targets are built and the host programs run.
Set `QEMU_AARCH64` on Linux x64 or `QEMU_X86_64` on Linux ARM64 to an
absolute emulator path to compare output images across seeds and execute
both targets. The clock oracle uses unbounded integer arithmetic.
