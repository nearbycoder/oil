# Result reads on executed paths

Run from the repository root with Bash and Python 3 on Linux x64 or ARM64.

```sh
bootstrap/tests/result-paths/verify.sh
bootstrap/tests/result-paths/verify.sh --exact
```

The default run builds a temporary compiler from [oil.oil](../../oil.oil)
using the host seed. An optional directory argument selects existing stages
named `oil-linux-x64` and `oil-linux-arm64`. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to a user-mode emulator to run both compilers and
their respective programs. The default run reports two isolated probes
separately. **`--exact` exits 1 on the current compiler** and prints reduced
Oil programs for the outstanding discrepancies.

## What decides whether a read was missed

[programs.py](programs.py) generates functions with one result declaration
of interest, always called `ticket`. Every other result must be consumed.
[verify.py](verify.py) builds and runs every function **without** `--must-use`,
including those expected to fail the optional check. This complements the
[fragment interpreter](../obligations/) with evidence from the generated
executables. Only the Linux stage and build helpers are shared with other
suites.

* `B` starts one instance of the binding. A fold emits it on entry to
  each visit. A local emits it after the initializer returns. A parameter
  emits it on entry to the function.
* `R` records a direct read or a call taking the value. The helpers
  `saw`, `touch` and `forward` record argument reads before any subsequent
  argument can exit. Lowercase letters record branches and jumps.
* `=n` and `!n` record the final success and error payloads. Explicit exits
  run alone, with checks on stdout, stderr and exit status.

An instance ends no later than the next `B` or the end of the invocation.
Instances of this declaration never overlap. An executed `B` with no `R`
before that boundary witnesses a drop. For example, `BtRBt!5` means the
first fold visit read the accumulator. The second visit left the inner
loop and propagated an error before reading the fresh accumulator.

The runner first compares the entire trace to a separate prediction for
each input, including skipped work and which error won. It then derives
the obligation from the executed trace. This is bounded evidence. Inputs
cover the generated booleans, enum tags and payload flags, success and
error choices, and counts from zero to two. Scalar data and type
substitutions use fixed representatives. No arbitrary callees, unbounded
loops or recovery policies are inferred.

## Required agreement

The following counts matched on Linux x64 and QEMU ARM64.
Each row counts distinct function bodies. The 8,257 invocations per host
exclude the separate limitation probes and reduction attempts.

| Family | Accepted | Dropped | What varies |
| --- | ---: | ---: | --- |
| Chains | 22 | 22 | Parameter, generic copy, nested call or deferred service, binding position and reads around two fallible calls |
| Handoffs | 25 | 39 | Order record, failure enum, success substitution, direct return, copy, `try` and an earlier denial |
| Guards | 50 | 78 | Short circuit, interleaved guards, final wildcard and handling an arm's propagated error |
| Payloads | 7 | 14 | Copied boolean variants, agreeing and conflicting branches, reused match slots and callback arguments |
| Folds | 36 | 12 | Empty, fixed and bounded ranges, inner loop jumps, failure only on the second visit |
| Loops | 12 | 52 | Jumps from guards and bodies, fresh locals and re-evaluation of a bounded `while` counter |
| Reachability | 16 | 16 | Dead read versus dead declaration, each paired with a reachable action |
| Exits | 12 | 4 | Argument order around direct and wrapped `process_exit` and `fault_status`, including an abandoned initializer |
| Callees | 11 | 9 | Generic result forwarding, exits during callback argument evaluation, fresh bindings, dead calls and deferred handlers |
| Controls | 7 | 6 | The `Route.Sale(true)` guard and passing and failing cases for the original five probes |
| **Total** | **198** | **252** | **450 functions** |

The runner checks each batch with and without the trace writes. Ordinary
checking and `--strict-borrows` must pass. Adding `--must-use` to either
mode must give exactly the expected decisions and locate every
`discarded-result` at the declaration by file, line, column, byte and
combined byte. Batches fit the 32-diagnostic limit of `--json --all`.
All accepted functions built together must produce identical executable
bytes with both options off and both on.

Six invalid controls run separately. Unreachable code must still reject
an invalid result payload, generic argument, propagated error type,
guard type and jump crossing a fold. A bare result statement after a
failed `try` already fails ordinary checking with `unused expression`.
With `--must-use` the diagnostic moves to the discarded expression.

## Calls that can exit

Two former probes now require agreement. A known success passed through
two generic identity calls still reaches the read after `try`. A generic
handler called with `requirePass(issue(false))` receives `err` and exits
with status 23 and trace `B` before the only read. The companion
`requirePass(issue(true))` returns, producing `BR=1`.

In this smaller example the [checker](../must-use/) reports
`discarded-result` at `ticket`, just as it does with a direct
`process_exit(23)` in place of `stop()`.

```oil
fn stop()->unit needs{native}{process_exit(23)}
fn submit(ticket:result)->unit needs{native}{
    stop();
    match ticket{ok(v){}err(e){}}
}
fn main()->unit needs{native}{submit(err(7))}
```

## Isolated limitations and reduction

Only these two probes may disagree in the default run. An exact match
also passes, so improvements can remove individual discrepancies. A
different error, location or direction, a change between modes, or any
unexpected execution fails the run. The controls in the table must agree
even when the corresponding probe still differs.

| Probe | Observed | Runtime evidence |
| --- | --- | --- |
| Fold outcome | Extra rejection | A nonempty fold preserves its initial true value on every visit. |
| Loop index | Extra rejection | `range(2)` visits index 1, where the only read occurs. |

On a path disagreement the runner isolates the function, removes unused
helpers and tries to keep a single failing input for a missed drop or
trace mismatch. It retains all inputs for an extra rejection. It then
tries removing reads, simplifying identity calls and reducing constant
ranges until no such edit preserves the retained traces and discrepancy.
Every retained edit is rechecked and rerun. This is a greedy reduction
within the generated grammar. If an unexpected failure needs its batch,
the runner prints the original program.
