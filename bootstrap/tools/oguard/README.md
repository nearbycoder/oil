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
  or `continue`. For an exit inside a helper, `kind` is `call`, `callee`
  names the helper and the location points to its call in the binding's
  owner. When a deferred handler exits, the call is `run`. An outer
  binding that survives a jump may be reported at a later scope end.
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
does not discharge any result. Calling a pure callback evaluates its
arguments, then produces an unknown value.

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
that outcome. An immutable local keeps a known boolean or an option,
result or enum tag when all reachable outcomes agree. A provably empty
fold preserves the initializer's outcomes. Parameters, values extracted
from results and changing fold states start with unknown enum tags.
Options introduce no result obligation.

### Results with an optional value

On Linux, `result<option<T>,u64>` accepts a concrete `u64`, `bool` or
`bytes` in place of `T`. Each result binding needs one read on every
path. A `match` or `try` reads the outer result. The extracted option
and its copies need no further reads.

```oil
fn finish(note: result<option<bytes>,u64>, receipt: result) -> result needs { stdout } {
    let value = try note;
    match value { some(text) { write(text) } none {} };
    receipt
}
```

Both `ok(some("saved"))` and `ok(none)` reach the read of `receipt`.
An `err` skips it, so the report points to `receipt` and the earlier
`try`. Like `--must-use`, the worker can retain a known outer tag through
aliases and calls. Once a result is unpacked, it considers both `some`
and `none` possible, even for a literal `ok(none)`. Reading another
pending result only in the `none` arm can therefore produce a finding.

### Native arrays

The worker visits [array literal](../../tests/native-arrays/) elements
from left to right, even when the program uses only one slot.
[`array_with`](../../tests/array-with/) evaluates the whole receiver,
including the slot being replaced, before evaluating the replacement.
The index in `a[K]` or `array_with(a, K, value)` is a compile-time
constant. A visible function or callback named `array_with`, `array_get`
or `array_set` keeps its ordinary call semantics.

For example, `array_with([read(ticket), 0], 0, stop())[1]` reads
`ticket` before calling `stop`. In `array_with([stop(), 0], 0, read(ticket))[1]`,
an exit through `stop` skips the read. If `stop` never returns, the
diagnostic has a null `firstUse`.

Like the Linux seed, the worker gives an indexed read the full `u64`
range. A loop over `range([1][0])` can therefore trigger a conservative
finding if the loop body contains the only read of a result.

`array_get(a, i)` evaluates the whole array and then the runtime `u64`
index. It returns `ok(value)` for an in-bounds element and `err(i)`
otherwise.

`array_set(a, i, value)` evaluates the array, index and replacement once
in that order, even on a miss. For `[u64; N]` with one through seven
elements, the result is `result<[u64; N], u64>`. A hit gives `ok(copy)`
with only element `i` replaced. A miss gives `err(i)` with all 64 bits.
The original array stays unchanged. In `array_set([1], 9, read(ticket))`,
the read covers `ticket` even though the update fails.

A binding of either result needs a read on every path. The array
extracted by `match` or `try` carries no further obligation. Like the
compiler's `--must-use` check, the worker keeps both tags possible even
for a literal index. For example, `let a = try array_set([1], 0, 42);`
can still produce a finding for a pending result read only after the `try`.

### Arrays of optional values

For `[option<T>; N]`, use a concrete `u64`, `bool` or `bytes` and a
constant length from 1 through 4. A first `some` supplies the element type
for later `none` entries. An annotation can supply it for the first entry.
Each element takes two words, so `array_set` can return a copy of at most
three elements alongside the result tag. Constant indexing, `array_with`
and `array_get` work at all four lengths.

```oil
fn replace(i: u64) -> result<option<bool>, u64> {
    let original: [option<bool>; 2] = [none, some(false)];
    let update = array_set(original, i, none);
    let copy = try update;
    array_get(copy, i)
}
```

Here `try` reads `update` and propagates a miss with the full index.
On a hit the final read returns `ok(none)`. Reading `original[1]` still
gives `some(false)`. A binding of `array_get` or `array_set` needs a read
on every path, including paths through guards. The copy, its elements
and an option extracted from a successful read carry no such obligation.
Like `--must-use`, the worker leaves both option tags possible after a
projection or a nonempty option fold. An empty fold keeps the initial tag.

If the installed seed lacks option arrays, run this from the repository
root on Linux x64 or ARM64 to use a compiler built from this checkout.

```bash
out=$(mktemp -d)
case "$(uname -m)" in
    x86_64) seed=bootstrap/seeds/oil-linux-x64 ;;
    aarch64) seed=bootstrap/seeds/oil-linux-arm64 ;;
esac
"$seed" build bootstrap/oil.oil -o "$out/oil"
echo 'fn main()->unit{let lost=array_set([some(false)],0,none);}' |
    OIL="$out/oil" bootstrap/tools/oguard/oguard  # exits 1
```

### Calls that can exit

The worker checks every function, including unused private helpers.
It resolves direct calls in the file containing the call name and visits
callees before callers, including forward references. Each function
records the possible returns and exits for each outcome of its first
boolean, option or result parameter. This information passes through
wrapper functions.

```oil
fn finish(cancel: bool, ticket: result) -> result needs { native } {
    gate(cancel);
    ticket
}
private fn gate(cancel: bool) -> unit needs { native } {
    if cancel { process_exit(27) }
}
```

Here `ticket` has a reachable read on the last line of `finish`'s body.
The report points to `gate` because cancellation skips that read.
Calling `gate(false)` would always reach the read. Calling `gate(true)`
would leave `firstUse` null and make any later bindings unreachable.
Another file's `private fn gate` has its own return and exit behavior.

### Deferred handlers

`defer` evaluates its input immediately. Building, extending or copying
a plan leaves its handlers idle. At `run`, the worker evaluates the plan
and services from left to right, then applies the handlers' possible
returns and exits to the reads still pending.

```oil
fn stop(n: u64, code: u64) -> result needs { native } {
    process_exit(code);
    ok(n)
}
fn finish(ticket: result) -> result needs { native } {
    let plan = defer(stop, 7);
    let _discard_attempt = run(plan, 23);
    ticket
}
```

Here the report points to `run` and gives `ticket` a null `firstUse`.
The handler never returns, so the discard binding never comes into scope.
Moving the read before `run` covers the exit.

`and_then` replaces only an `ok` outcome and `recover` replaces only an
`err`. The opposite outcome skips the step and can reach a later read.
Earlier exits remain possible through the whole chain. Like the compiler,
the worker treats service values and recovery payloads as unknown, even
for literal arguments. This can leave both an exit and a later read
reachable in the analysis when a particular execution takes only one.

### Matches and loops

Enum guards run in order for each variant. For example, in
`Event.A(x) if valid(p) { ... }`, the read of `p` also covers the next
`Event.A` arm when the guard fails. An interleaved `Event.B` arm still
needs its own read. A guard such as `x && valid(p)` can skip the read,
leaving `p` pending on that path.

For a known variant, the worker also keeps a known boolean payload through
parentheses, immutable copies and joins. For example, after
`let event = if b { Event.A(true) } else { Event.A(false) };`, only
`Event.A` is possible. The guard `Event.A(x) if x` can still fail. If
both branches return `Event.A(true)`, the guard always succeeds. Only
branches that reach the join count. Different tags or an enum returned
by a function leave the variant unknown.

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
continue after that block. Loop jumps leave only the scopes they cross.
A loop can run zero times unless its condition or range proves otherwise.
For [collection loops](../../tests/native-iteration/), the pass visits
the source before introducing the names. It conservatively keeps a path
that skips the body even for a nonempty fixed array.
The worker tracks range limits through literals, unsigned constants,
unsigned parameter bounds with literal or named endpoints, and immutable
copies. It evaluates checked constant initializers once, including
arithmetic and references to earlier constants.

```oil
fn handle(ticket: result) -> unit {
    for i in range(2) {
        if i == 1 {
            let paid = fold j in range(2) with b = true { b };
            if paid { match ticket { ok(x) {} err(e) {} } }
        }
    }
}
```

Every full traversal reaches index 1. The worker recognizes a direct
`if` statement comparing the enclosing `for` index for equality with a
literal or named constant in either order. The constant must be below
the range's lower bound. This proof covers only bindings from outside
the loop. Each visit creates fresh locals. Empty ranges, `break`,
`continue` and exiting calls keep their own pending reads.

Here `paid` stays true because every completed visit starting with
`true` returns `true`. A repeated fold still checks both accumulator
values for reads and exits inside the body. With at most one visit,
the worker can use the initializer directly. A possible empty fold
keeps the initializer's outcomes and pending reads.

The analysis does not prove termination or specialize on additional
parameters. Joins can lose correlations between arguments and pending
reads. A read counts at evaluation time even if a later argument exits.
An empty error arm still reads its subject. Keep `olint --must-use` for
swallowed-error checks and review intentional discards.

### Comparison with the compiler

The Linux compiler's [`--must-use`](../../tests/must-use/) check runs
during `check` or `build`. The separate `oguard` report provides a first
read and an uncovered exit, and can report several bindings in one body.
The compiler's `--all` mode reports one issue per independent body.
The compiler can prove numeric bounds for expressions such as
`range(1 + 1)` where the worker can report an extra finding. Compound
index guards, aliases of the index and folds that depend on iteration
parity can also lead to conservative findings.

## Verification

Run [verify.sh](verify.sh) with Bash, Python 3 and Linux core utilities.
It checks and builds the worker with the host seed for both Linux targets,
compares the examples against lint and runs their executables, enumerates
256 branch combinations, and tests scopes, loops, short-circuiting,
locations, reader limits and failure statuses. The suite includes the
compiler's generic record, option, guarded match, wildcard and callback
examples, 192 constant expressions and [targeted result checks](tests/check.py).
It builds temporary compilers from `bootstrap/oil.oil` and compares binding
locations against `check --json --all --must-use` for 280 wildcard cases,
96 immutable outcomes, 128 enum joins, nested matches, transfers and
shadowed names. A limit test binds a known boolean payload in the last
of 64 live slots while matching the eighth variant.
It checks deferred inputs, service evaluation, typed recovery, private
handlers in both file orders and both paths of a multi-file program with
a forwarded callback. It runs the driver on [window.oil](../../tests/native-arrays/window.oil)
and [copy.oil](../../tests/array-with/copy.oil) and compares array findings
with the same seed's `--must-use` locations. The suite checks evaluation
order in 24 cases and covers branches, fold states, shadowed names and
conservative loop bounds.
With the rebuilt compilers it checks 32 combinations of conditional
`array_get` reads and result tags, all seven `array_set` widths, typed
parameters, folds, `try` exits and driver rejections for invalid types,
widths and missing effects. For each operation the suite checks 64
evaluation orders, callback and function shadowing, private helpers in
both file orders and a runtime trace through a hit and a miss.
For results with optional values it runs 36 programs, including those
that fail `--must-use`, on all three outcomes. It compares observed reads
with both checkers across nested matches, aliases, `try` and helper exits.
Separate controls cover the unknown inner tag and invalid programs.
For arrays of options it checks all supported lengths and payloads,
128 evaluation orders, private helpers in both file orders and callback
shadowing. Twelve programs trace a guarded read before or after a checked
update's `try`. The traces distinguish zero, false and empty bytes from
absence and exercise a miss at the largest `u64` index.
Hidden calls and callback references must fail at
the compiler check. Set `QEMU_AARCH64` on
x64 or `QEMU_X86_64` on ARM64 to also check programs with the other seed,
compare both target images byte for byte and require identical reports
from both executables.

The verifier compares predicted reads and compiler binding locations
with and without trace writes. On Linux x64 and QEMU ARM64 the loop
proofs raised agreement from 452 to all 456
[result-paths](../../tests/result-paths/) bodies. All 254 drops were
found, including three exits through `run`. The worker also matched all
233 [boolean folds](../../tests/fold-truth/) with 140 drops and all
58 [index programs](../../tests/index-reads/) with 39 drops.

Run `bootstrap/tests/result-paths/verify.sh --exact` separately from
the repository root to execute the probes. Each of the three deferred
exits produced `B` and exit status 23. Reading first produced `BR` with
the same status.
