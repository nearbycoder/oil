# oguard

Require every reachable result binding to be read on every modeled path
out of its scope. Run this opt-in gate on a complete Oil program. It leaves
the compiler and [olint](../olint/) defaults unchanged.

## Try it

From the repository root on Linux x64 or ARM64, run each example separately.

```bash
guard=bootstrap/tools/oguard/oguard
examples=bootstrap/tools/oguard/examples
"$guard" "$examples/conditional.oil"   # exits 1
"$guard" "$examples/early.oil"         # exits 1
"$guard" "$examples/handled.oil"       # exits 0
```

All three programs pass the seed checker and `olint --must-use`.
In [conditional.oil](examples/conditional.oil) a write of 256 into a byte
fails. When `verbose` is false the program skips the only match on `status`
and prints `saved`. [handled.oil](examples/handled.oil) checks the result
before deciding whether to print a receipt. It prints `failed` for 256 and
`saved` for 255.

In [early.oil](examples/early.oil), the caller already has both results.

```oil
fn finish(first: result, second: result) -> result {
    let count = try first;
    let more = try second;
    ok(sat_add(count, more))
}
```

If `first` fails, the first `try` skips the read of `second`. The diagnostic
points to the parameter, the skipped read and the earlier `try`. If the two
operations are independent, handle both outcomes before choosing which
error to return. If the second depends on the first, start it after the
first `try` succeeds.

## Checked input

```text
oguard [--json] [--] [files...]
```

JSON is the default. With no paths, supply a single program on stdin.
Use `--` before a filename starting with a dash. Pass files in compiler
order with a `main` function. The Bash driver copies each input once into
a private temporary directory under a numeric filename. It runs
`check --json --detail` on those files, builds the Oil analysis tool, and
analyzes those same bytes. It never runs the submitted program. Set `OIL`
to a trusted compiler path to use a locally rebuilt frontend.

Only explicit bundles are supported. The temporary directory contains
no sibling `.oil` files to resolve `use` imports. Supply an already combined
program for projects that use imports. Limits include 2,048 files, 2 MiB
combined with one LF between files, 524,288 tokens, the compiler's own
limits and 2,048 analysis frames. The Oil worker relies on compiler-checked
types, exhaustive matches, valid scopes and the ban on shadowing. Use the
driver for the gate.

## Report

| Exit | Meaning |
| --- | --- |
| 0 | Analysis succeeded with no findings, or `--help` succeeded |
| 1 | Analysis succeeded with one or more `unhandled-result` findings |
| 2 | Input, invocation, compiler, bootstrap or analysis error |

An `oil.guard.v1` analysis has `ok: true`. Require `passed: true` to pass
the gate. `tracked` counts reachable result bindings subject to the rule,
`discards` counts explicit exemptions and `count` is the length of
`diagnostics`. Each binding appears at most once, in source order.

* `binding` gives the name and `kind` is `local`, `parameter` or `accumulator`.
  The row locates its definition. `owner` locates the function name.
* `firstUse` locates the first reachable read in source order, or is
  `null` if none was found. It may occur on another branch.
* `exit` locates an uncovered exit. Its `kind` is `scope-end` for a closing
  brace or the token `try`, `process_exit`, `fault`, `fault_status`, `break`
  or `continue`. An outer binding that survives a jump may be reported at
  a later scope end.
* `file` indexes `files` from zero. Paths retain their original spellings
  and stdin has a null path. `byte` and exclusive `endByte` are file-local.
  `combinedByte` includes separators. Lines and byte columns start at one.

Driver errors use `oil.guard.v1` with `ok: false` and `error.code`.
Compiler rejections retain the seed's `oil.check.v1` diagnostic. Its
`file` is the zero-based input index as a string, including `"0"` for stdin.
Reader and walker errors retain the shared `oil.index.v1` error envelope.
If a compiler accepts a call absent from both the bundle and the worker's
builtin catalogue, the worker stops with `guard_unknown_call`. Unknown
match patterns and unresolved enum variants also stop analysis. Check the
compiler and tool versions together before interpreting a report.

## What counts

The worker uses the [oindex](../oindex/) scanner, declaration parser and
resolver and the [olint builtin catalogue](../olint/builtins.oil). It
tracks bare and typed result parameters, local bindings and fold states.
Result types flow through aliases, constructors, calls in the supplied
bundle, builtins, `run`, parentheses and checked control expressions.
Generic record labels and field names are separate from local bindings.
Record updates evaluate their supplied values and the base expression.
Pure callback parameters take precedence over a same-named function or
builtin, including `process_exit`. Passing or forwarding a callback name
does not discharge any result.

A read discharges the binding on that path. Matching, trying, returning or
evaluating a result as an argument counts. Copying to a new local transfers
the obligation to that local. A local named `_discard_REASON` opts out when
the reason starts with a letter or digit. Parameters and fold states cannot
opt out. Names such as `ignored`, `_` and `_discard_` still require a read.

The worker models both arms of an `if` including an omitted `else`,
result, option and enum matches, short-circuit `&&` and `||`, and direct
calls to `process_exit`, `fault` and `fault_status`. At a join it unions
pending reads separately for each possible outcome, such as `some` and
`none`. A following match, condition or `try` sees only the paths reaching
that outcome. An immutable local keeps a known boolean or option or result
tag when all reachable outcomes agree. A provably empty fold preserves
the initializer's outcomes. Parameters, payloads and changing fold states
start with unknown tags. Options introduce no result obligation.

Enum guards run in order for each variant. For example, in
`Event.A(x) if valid(p) { ... }`, the read of `p` also covers the next
`Event.A` arm when the guard fails. An interleaved `Event.B` arm still
needs its own read. A guard such as `x && valid(p)` can skip the read,
leaving `p` pending on that path.

A final enum wildcard receives the unmentioned variants and the paths
where all guards for a variant failed. An unconditional arm closes that
variant. For example, both ways into the wildcard below have already
read `status`. Removing the `Event.B` arm would leave an uncovered exit.

```oil
enum Event { A(bool), B(bool) }
fn valid(r: result) -> bool { match r { ok(n) { true } err(e) { false } } }
fn handle(event: Event, status: result) -> unit {
    match event {
        Event.A(x) if valid(status) {}
        Event.B(y) if valid(status) {}
        _ {}
    }
}
```

The wildcard pattern binds no payload and reads no local. In
`match event { _ { use(_) } }` only the argument of `use` reads the
outer `_`. Nested matches have separate sets of pending variants.

A failed `try` skips to the end of the innermost block. Outer bindings
continue after that block.
Loop jumps leave only the scopes they cross. A loop body can run zero
times unless its condition or range proves otherwise. Direct range limits
can be literals, named unsigned constants or their immutable aliases.
The worker evaluates checked constant initializers once, including
arithmetic and references to earlier constants. It also recognizes
unsigned parameter ranges where a literal or named constant gives a
positive lower bound or a zero upper bound.
A result pending at entry can only be consumed during a visit, so one
body visit covers possible pending outer bindings. Iteration locals
start fresh.

This is a bounded intraprocedural check. It treats unknown conditions as
independent, so correlated conditions or guaranteed nonempty dynamic
ranges can produce findings. It makes no termination proof, follows no
callee exits and cannot verify what a callee does with an argument. A read
counts at evaluation time even if a later argument exits. An empty error
arm still reads its subject. Keep `olint --must-use` for swallowed-error
checks and review intentional discards.

### Comparison with the compiler

The Linux compiler's [`--must-use`](../../tests/must-use/) check runs
during `check` or `build`. The separate `oguard` report provides a first
read and an uncovered exit, and can report several bindings in one body.
The compiler's `--all` mode reports one issue per independent body.
Two other differences are covered by regression tests.

* Both checks narrow a direct enum constructor to the known variant.
  `oguard` also remembers the variant through immutable aliases. For
  named enum locals, the compiler considers every variant, including
  paths through a wildcard.
* The compiler can prove numeric bounds for expressions such as
  `range(1 + 1)`. The worker treats arithmetic in the loop header as
  unknown, so it can report a possible empty iteration there.

## Verification

Run [verify.sh](verify.sh) with Bash, Python 3 and Linux core utilities.
It checks and builds the worker with the host seed for both Linux targets,
compares the examples against lint and runs their executables, enumerates
256 branch combinations, and tests scopes, loops, short-circuiting,
locations, reader limits and failure statuses. The suite includes the
compiler's generic record, option, guarded match, wildcard and callback
examples, 192 constant expressions and [targeted result checks](tests/check.py).
It compares binding locations against `check --json --all --must-use`
for 280 wildcard cases, 96 immutable outcomes and nested matches,
transfers and shadowed names. A separate fixture pins the differences above.
A temporary build of
`bootstrap/oil.oil` checks record-update examples. Set `QEMU_AARCH64` on
x64 or `QEMU_X86_64` on ARM64 to also check programs with the other seed,
compare both target images byte for byte and require identical reports
from both executables.
