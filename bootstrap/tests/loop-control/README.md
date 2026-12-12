# Early exits from loops

In the self-hosted Linux and macOS compilers, `break` exits the nearest
enclosing `while` or `for` body. `continue` skips the rest of that
iteration. Both work inside nested `if` and `match` arms.

```oil
fn main() -> unit needs { stdout } {
    for i in range(10) {
        if i == 4 { break };
        if i % 2 == 0 { continue };
        print(i)
    }
}
```

This prints 1 and 3. A range evaluates its limit once, including when
the limit is zero. A `continue` increments the index once and tests it
against that limit. In a `while`, it re-evaluates the entire condition.
A `break` does neither. Both transfers use jumps and leave the stack at
the loop's entry depth.

Use these words as unit statements. A semicolon is optional immediately
before `}`. Calls and references to existing bindings named `break` or
`continue` retain their meaning. Code after a jump still undergoes type,
range and effect checking.

A jump cannot cross a `fold`, including its limit or initializer. A loop
inside the fold can still use both statements. A jump also cannot
abandon a saved operand, an earlier call argument or the input to
`run`. For example, `let x = 1 + if flag { break; 0 } else { 2 };`
would leave the left operand on the stack. Move the test before the
addition. [nested.oil](nested.oil) shows cases with balanced stacks.

## Verification

Run from the repository root with Python 3 on Linux x64, Linux ARM64
or Apple silicon.

```sh
bootstrap/tests/loop-control/verify.sh
```

An optional argument selects a directory of rebuilt seeds. Each Linux
compiler builds both Linux targets. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to the other architecture's emulator to execute
both compilers and compare the images for each target byte for byte.
On Apple silicon the runner uses `oil-macos-arm64` directly.

The suite compares both loop forms against a Python reference for 216
combinations of limit, skipped index and stopping index. It checks
effect order, nested jumps, forward calls and millions of iterations
with a 256 KiB stack. Rejected programs must report the offending byte
in JSON and fail to build without creating the output file.
