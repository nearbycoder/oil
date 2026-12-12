# Inclusive integer ranges

The Linux compiler accepts `u64[lo..=hi]` on parameters, return types
and `let` bindings. Both endpoints must be unsigned decimal literals
between 0 and 18,446,744,073,709,551,615. A single value such as
`u64[8..=8]` is valid. An empty interval is an error.

```oil
fn tick_ms(hz: u64[1..=100]) -> u64[10..=1000] {
    1000 / hz
}

fn ticks_per_second(input: u64) -> u64 {
    if input > 100 {
        0
    } else {
        if input == 0 { 0 } else { 1000 / tick_ms(input) }
    }
}
```

The checker proves each argument fits its parameter and the entire
return interval fits the declaration. In the example, the outer guard
limits `input` to 100 in the else arm. The inner guard excludes zero.
The declared result of `tick_ms` then proves the second division safe.
These checks happen at compile time. A constrained value has the same
representation and calling convention as any other `u64`.

* An annotated local must fit the declared bounds. It keeps any stronger
  facts from its initializer, so `let d: u64[0..=9] = 2;` allows `1 / d`.
* A call exposes the declared result interval. A plain `-> u64` gives
  callers the full interval, even if the body returns a single literal.
* A direct comparison between a variable and a literal narrows each
  `if` arm and the body of a `while`. Either operand order works for
  `<`, `<=`, `>`, `>=`, `==` and `!=`. The outer bounds are restored at
  the end of each arm. Excluding an interior point leaves the enclosing
  interval unchanged. Compound conditions are conservative.
* Exports, deferred handlers and model callbacks require unrestricted
  parameters. Writing the full interval explicitly is equivalent to
  plain `u64`. Handler inputs and services follow the same rule.
* A build can contain 8,192 restricted parameter and return annotations
  in total. Full intervals and local annotations consume no entries.
  The existing limit of 16 parameters per function still applies.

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
