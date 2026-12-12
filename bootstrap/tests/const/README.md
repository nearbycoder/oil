# Checked unsigned constants

Place constants after any `use` directives and before functions in each
module. They can alternate with records and enums. The [frame example](protocol/frame.oil)
uses constants for both a field range and a checked return type.

```oil
const WORD: u64 = 4;
const HEADER: u64 = 2 * WORD;
const LIMIT: u64[HEADER..=1024] = 256 * WORD;

fn payload(n: u64[HEADER..=LIMIT]) -> u64[0..=LIMIT - HEADER] {
    n - HEADER
}
```

* Initializers and inclusive `u64` range endpoints accept unsigned decimal
  literals, earlier constants, parentheses and binary operators. From
  lowest to highest precedence the groups are `|`, `^`, `&`, `+ -`, and
  `* / %`. Operators in a group associate left. Division truncates.
* Every intermediate must fit in 0 through 18,446,744,073,709,551,615.
  The checker rejects overflow, underflow, zero divisors and out-of-range
  declarations even for unused constants. Calls (including wrapping and
  saturating intrinsics), effects, locals, comparisons and control flow
  are unavailable in constant expressions. Model configuration integers
  still require decimal literals.
* The compiler visits dependencies before their importers and processes
  each imported path once. It checks constants and nominal types in that
  order, then checks functions against the complete set. A self-reference
  or forward reference in a constant initializer fails at the name.
* Names are case-sensitive identifiers. Constants share the module
  namespace with functions, builtins, records and enums. Literal names,
  control flow and special forms such as `ok` and `run` are unavailable.
  Parameters, type parameters and local bindings cannot shadow constants.
  Field labels and qualified variant names remain independent.
* A read has the exact value of its initializer, including when the
  declaration specifies a wider range. It works like a literal in
  arithmetic, direct comparison guards and loop limits. No initialization
  code, local slot or runtime storage is needed. As with record types,
  declarations contribute tokens and source bytes while the JSON `count`
  continues to count functions.
* A build accepts up to 2,048 constants across all modules. An expression
  can have up to 512 pending operators and opening parentheses combined.
  Each reference reads a previously computed value. Long chains of
  declarations do not consume additional nesting depth. The existing
  source, token and signature range limits still apply.

## Verification

From the repository root on Linux, run `bootstrap/tests/const/verify.sh`
with Python 3. The script builds both compilers from the current
[Oil source](../../oil.oil) into a temporary directory. To use existing
local builds, pass a directory containing `oil-linux-x64` and
`oil-linux-arm64` as the first argument.

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the other target's
emulator to exercise both compilers and compare their output per target.
The tests check all operator pairs against Python integers, exercise table
and nesting limits, and compare executables with literal-only versions.
They also check source locations in imported files and confirm that a
rejected build leaves the destination absent.
