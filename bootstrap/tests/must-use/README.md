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

The compiler tracks pending reads within one function. Branches, short
circuit operators and exhaustive matches join the paths that can reach
each outcome. A failed enum guard continues at the next arm of the same
variant. A failed `try` skips the rest of the innermost block. Direct
`process_exit`, `fault` and `fault_status` calls end a path. Loop jumps
leave only the scopes they cross.

An immutable `let` keeps a known boolean value or an option, result or enum
tag when every reachable path agrees. This includes aliases, parentheses
and nested `if` and `match` expressions. A fold with an upper bound of zero
returns its initializer unchanged.

For example, after `let a=Event.A(true); let b=a;`, a match on `b` only
tracks pending reads through the `Event.A` arms. A failed guard can still
reach another arm for the same tag or a final wildcard. All arms undergo
type, effect and exhaustiveness checks. Different reachable tags, calls,
parameters, extracted payloads and changing accumulators leave the enum
tag unknown, so the check considers every variant.

The check considers a possible empty range unless the compiler proves
a positive lower bound. It checks one possible body visit with a fresh
fold state. An outer result can only lose its pending read during a visit.
There is no termination proof or iteration-by-iteration simulation.
Unknown conditions are independent, so correlated tests or ranges known
to be nonempty only at runtime can produce a finding.

A read counts when the argument is evaluated, even if a later argument
exits. The analysis does not follow calls or establish that a handler
responds appropriately. Even an empty error arm reads the subject.
[olint --must-use](../../tools/olint/) has separate swallowed-error
heuristics. [oguard](../../tools/oguard/) reports individual uncovered
exits and first reads for checked programs.

## Verification

Run `bootstrap/tests/must-use/verify.sh` with Bash and Python 3. It builds
temporary compilers, or accepts a directory of staged Linux compilers as
its first argument. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64
to run both hosts. The suite checks diagnostic locations, 256 combinations
of branches and exits, typed results, guards, loops, slot limits, imports,
96 local outcome combinations, 192 enum outcomes, 128 enum alias cases,
default behavior, failure before output and byte-identical images and maps.
