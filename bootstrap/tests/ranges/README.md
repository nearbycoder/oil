# Inclusive integer ranges

The Linux compiler accepts inclusive bounds on unsigned parameters,
returns, record fields and local bindings. Both endpoints are checked
[constant expressions](../const/) and must fit the declared width
(`u8`, `u16`, `u32` or `u64`). A single value such as `u8[8..=8]` is
valid. Empty intervals fail. A `const` declaration uses `u64` with optional
bounds.

```oil
const SECOND_MS: u64 = 1000;
const MAX_HZ: u64 = 100;

fn tick_ms(hz: u8[1..=MAX_HZ]) -> u16[SECOND_MS / MAX_HZ..=SECOND_MS] {
    SECOND_MS / hz
}

fn ticks_per_second(input: u64) -> u64 {
    if input > MAX_HZ {
        0
    } else {
        if input == 0 { 0 } else { SECOND_MS / tick_ms(input) }
    }
}

fn main() -> unit needs { stdout } {
    print(ticks_per_second(25))
}
```

This prints `25`. The two guards prove that `input` is between 1 and
100 when passed to `tick_ms`. Its return type guarantees at least 10,
so the second division is safe. [Narrow integers](../narrow/) use one
full word and checked `u64` arithmetic. No conversion truncates the input.

* An annotated local must fit the declared bounds. It keeps any stronger
  facts from its initializer, so `let d: u64[0..=9] = 2;` allows `1 / d`.
* A call exposes the declared result interval. A plain `-> u64` gives
  callers the full interval, even if the body returns a single literal.
* A direct comparison with a literal or named constant can narrow the
  range in each `if` arm, a `while` body or a [guarded enum arm](../match-guards/).
  A failed guard gives no proof to later arms. Either operand order works for
  `<`, `<=`, `>`, `>=`, `==` and `!=`. The outer bounds are restored at
  the end of each arm. Excluding an interior point leaves the enclosing
  interval unchanged. Compound conditions are conservative.
* Exports, deferred handlers and model callbacks require unrestricted
  parameters. Writing the full interval explicitly is equivalent to
  plain `u64`. Handler inputs and services follow the same rule.
* A build can contain 8,192 restricted parameters and returns in total,
  including narrow widths. Full `u64` intervals, fields, constants and
  local annotations consume no entries.

Run `bootstrap/tests/ranges/verify.sh` from the repository root with
Python 3. The script builds [timing.oil](timing.oil) and generated cases
for both Linux targets and runs the host binaries. Set `QEMU_AARCH64`
on x64 or `QEMU_X86_64` on ARM64 to the emulator's absolute path to run
the other target too and compare the two seeds' output images.
Pass a host compiler path as the first argument to test a local build.

The tests check the comparison arms against an integer oracle, exercise
both machine endpoints, fill the range table and check rejection beyond
its capacity. They also verify diagnostic locations and that a rejected
build leaves the destination absent.
