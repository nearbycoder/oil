# Checking for discarded results

Use `--must-use` with a compiler built from [oil.oil](../../oil.oil).
From the repository root on Linux x64, try these commands in order.
On ARM64, use the `oil-linux-arm64` seed for the first build.

```sh
d=$(mktemp -d)
bootstrap/seeds/oil-linux-x64 build bootstrap/oil.oil -o "$d/oil"
examples=bootstrap/tools/oguard/examples
"$d/oil" check "$examples/conditional.oil"
"$d/oil" check --must-use --json "$examples/conditional.oil"  # exits 2 at status
"$d/oil" build --must-use --map "$d/app.map" "$examples/handled.oil" -o "$d/app"
"$d/app"
```

In [conditional.oil](../../tools/oguard/examples/conditional.oil), a write of
256 into one byte fails. When `verbose` is false, the program skips the
match on `status` and prints `saved`. The optional check points to the
definition of `status`. The [handled version](../../tools/oguard/examples/handled.oil)
always matches before printing a receipt. It prints `failed` for 256 and
`saved` for 255.

## What the flag checks

* Every reachable `result` or `result<T,E>` parameter, local and fold
  accumulator needs a read on each modeled path out of its scope. This
  includes inferred results from builtins, forward calls, generic functions,
  `run` and control expressions. An `option<T>` or deferred plan alone
  creates no obligation.
* Matching, applying `try`, returning or evaluating a result argument
  counts as a read. A copy reads the original and creates a new obligation.
  Use a local such as `let _discard_best_effort_log = write_error("retry");`
  to document a deliberate discard. The first character after `_discard_`
  must be an ASCII letter or digit. Names like `_`, `ignored`, `_discard_`
  and `_discard__why` still require a read. Parameters and accumulators
  always require a read, regardless of their names.
* A result followed by a semicolon already fails the ordinary unused
  expression check. With the flag, the diagnostic points to the start of
  that expression. The ordinary expression rule still applies to unreachable
  statements.

The flag works before the sources on `check` and `build`, alongside
`--json`, `--json --detail`, `--json --all` or `--map FILE` as appropriate.
Check options can also follow the sources. Both Linux and macOS drivers
accept `--must-use` together with [`--strict-borrows`](../exclusive/).
On macOS, `--map` requires the optional ARM64 map driver.
A rejection exits 2. JSON
checks retain `oil.check.v1` and report `discarded-result` at the expression
or binding. [Collection mode](../multi/) keeps one diagnostic per independent
body, up to the existing limit. A failed result check happens before the
build opens the image or map. The flag adds no runtime instructions.

## Limits

The compiler tracks pending reads for each function. Branches, short
circuit operators and exhaustive matches join the paths that can reach
each outcome. A failed enum guard continues at the next arm of the same
variant. A failed `try` skips the rest of the innermost block. Loop jumps
leave only the scopes they cross.

`process_exit`, `fault` and `fault_status` end a path, including through
calls to other functions. For each checked body the compiler records
whether it can exit or return, keeping the two boolean, option or result
outcomes separate. It splits these possibilities by the first parameter
of one of those types. For example, a generic function that exits on
`err` and returns on `ok` can safely be called with a known success
before reading another result. With an unknown argument, a possible
exit requires a read before the call, and the returning path still
checks later bindings. [Executed examples](../result-paths/) cover both.

Arguments are evaluated left to right. A read in an earlier argument
counts even if a later argument exits. A deferred handler contributes its
exits only when `run` can invoke it. The compiler treats service values
as unknown and keeps the bypass path for conditional handlers whenever
the incoming tag allows it. Pure callback parameters cannot invoke the
three exit primitives. Their return values remain unknown.

An immutable `let` keeps a known boolean value or an option, result or enum
tag when every reachable path agrees. This includes aliases, parentheses
and nested `if` and `match` expressions. A fold with an upper bound of zero
returns its initializer unchanged.

For example, after `let a=Event.A(true); let b=a;`, the guard in
`Event.A(x) if x` always succeeds when matching `b`. If reachable branches
produce both `Event.A(true)` and `Event.A(false)`, the tag stays known
but the guard can fail and reach another arm for that tag or a wildcard.
All arms undergo type, effect and exhaustiveness checks. Different
reachable tags, enum-valued calls, parameters, extracted enum payloads
and changing accumulators leave the tag unknown.

The check considers a possible empty range unless the compiler proves
a positive lower bound. It checks one possible body visit with a fresh
fold state. An outer result can only lose its pending read during a visit.
There is no termination proof or iteration-by-iteration simulation.
The summary does not specialize on additional arguments or payloads.
Joined paths can lose correlations between pending reads and argument
values. These limits and ranges known to be nonempty only at runtime
can produce conservative rejections.

The analysis does not establish that a handler responds appropriately.
Even an empty error arm reads the subject.
[olint --must-use](../../tools/olint/) has separate swallowed-error
heuristics. [oguard](../../tools/oguard/) reports individual uncovered
exits and first reads for checked programs.

## Verification

Run `bootstrap/tests/must-use/verify.sh` with Bash and Python 3. It builds
temporary compilers, or accepts a directory of staged Linux compilers as
its first argument. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64
to run both hosts. The suite checks diagnostic locations, direct, transitive
and deferred exits, argument order, unused functions, 256 combinations
of branches and exits, typed results, guards, loops, slot limits, imports,
96 local outcome combinations, 192 enum outcomes, 128 enum alias cases,
default behavior, failure before output and byte-identical images and maps.
