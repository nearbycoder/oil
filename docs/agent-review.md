# Designing Oil for agents that ship code

**Optimize for the cost of a correct, verified change.** Keep descriptive
source in version control. Give the agent a smaller, compiler-generated view
of the task and a way to issue checked edits against it. In one test, a
successful edit silently turned a timestamp into a duration.

This review covers the self-hosted Linux compiler, reference compiler,
project tools, libraries, target generators and tests. The experiments
use the [integrated compiler](https://github.com/nearbycoder/oil/tree/e3054759d8b0ba52b401adb38fde8b24b86e8359)
and the [saved agent tasks and probes](../bench/agent/). Findings describe
specific tested paths. The [language matrix](language-gaps.md) tracks
broader language and platform support.

## What changed during the review

* **Discovery.** The [Linux guide](../llms.txt) now starts with the seed and
  links to [103 checked builtin signatures](../bootstrap/agent/builtins.json).
  The [reference guide](../llms-reference.txt) is separate. The reference
  compiler identifies its profile in `describe`. Verification asks the
  Linux checker to accept every signature and reject 126 missing-effect
  cases. This checks the call contracts, without executing those builtins.
* **Test execution.** The indexer and linter now keep project tests and
  their helpers reachable. [oproject](../bootstrap/tools/oproject/) accepts
  `test PROJECT --timeout 10` to stop a looping suite and report a structured
  timeout, including on cache hits. It limits the whole test executable.
  Compilation, individual cases and model runs still need separate budgets.
  A forcibly killed driver can leave a scratch directory behind.
* **Regression evidence.** Eight fresh agent contexts tried four tasks,
  once per guide. With the old guide, one first draft passed. Three needed
  a second check after guessing an API or pattern. With the revised guide
  all four first drafts checked, built and produced the expected outputs.
  The [replay](../bench/agent/replay.py) preserves the actual failures and
  accepted programs. We revised the guide after seeing the first attempts.
  This is a targeted retest with no held-out tasks.

## Priority 0 · Stop silent regressions

The [reproduction script](../bench/agent/probes.py) runs these examples
in a temporary directory. An agent working from compiler status alone
would have missed every issue in the table.

| Accepted change or operation | Observed result | Acceptance test for the fix |
|---|---|---|
| Swap the two `u64` declarations in [Sample](../bootstrap/examples/telemetry/events.oil) and leave its positional constructor alone | One request with time 100 and duration 14 changed the report from `101,1,0,14,14` to `101,1,0,100,100`. | Field-labeled construction keeps the report identical after reordering. A stale positional call must fail migration. |
| Bind the result of storing 256 into one byte and continue | The process printed `saved` and exited 0. An unused-binding warning helps, but an empty error branch also type-checks. | Require every result to be consumed, propagated or explicitly discarded with a reason. An injected write failure must never emit the success receipt. |
| Read a borrowed view before and after a write through its source | The same view read 0 and then 42. Read-only access through one descriptor gives no stability guarantee. | Offer an immutable loan that excludes writes through every alias, or require a copy when the underlying region cannot be tracked. |
| Use `try` on a failing write while holding an [exclusive loan](../bootstrap/lib/owned/) | The write returned error 5 and skipped `own_end`. Releasing the owner then returned error 6. | Generate scoped cleanup and test release exactly once on success, error, loop transfer and cancellation. |
| Rename `test_remaining` to `remaining` and regenerate the lock | Both locked suites passed. The second ran two tests instead of three. | Return a diff of stable test IDs. Unplanned removals or skipped required cases block acceptance even when all remaining tests pass. |

Start with labeled construction, for example
`Sample(time: time, elapsed: elapsed, success: success)` **as proposed syntax**.
Resolve labels at check time and preserve the current binary layout.
Migrate using the original declaration before reordering. For frequently
confused inputs, distinct types for timestamps and durations also catch
swapped values *at the call site*. Supply a typed record update operation
so an agent can change one field without reconstructing all its neighbors.

## Priority 1 · Make the compiler a reliable editing partner

### Discover the actual program

Seven of [25 checker probes](language-gaps.md#two-compilers-different-contracts)
differed between the reference compiler and the seeds. A bare Linux seed
has no `serve`, `describe` or stdin source check. In one sample of 25 simple
calls accepted by the reference checker, only 12 checked on the seed without
libraries. An agent needs answers from the compiler that will ship the image.

Have each compiler expose a versioned profile with the compiler digest,
target, ABI, language features, bounds, builtins, parameter names and
effects. Include examples of error meanings, units, aliasing, whether I/O
can be partial and which values are initialized. For example, the argument
types of `packed_read` alone cannot distinguish an offset from a capacity.
Keep the static catalogue for offline use and reject a mismatched digest.

Resolve the exact project snapshot once for checking, indexing, editing
and tests. In the stock example, looking up the impact of `order` with
only the main file gave zero matches. Using the resolved file list gave
five. Distinguish incomplete coverage from an empty result. Report local
bindings, actual field identities, transitive callers, effect changes and
affected tests. Give package-private symbols distinct identities across
modules. Permit edits to application files while continuing to verify
locked dependencies.

### Repair errors without guessing

On Linux, passing the wrong number of arguments to `limit` and passing
text for its boolean both gave `invalid arguments` at byte 58. The reference
compiler distinguished the cases and located the wrong value at byte 66.
With `😀é` earlier on the line, both identified byte 40 but reported columns
41 and 37. An unclosed function in an imported file was blamed on the next
file. The [diagnostic probes](../bench/agent/probes.py) exercise all three.

Add an opt-in diagnostic schema with stable codes, file digest, half-open
UTF-8 byte ranges, expected and actual types, parameter names, related
declarations and machine-applicable fixes with preconditions. Keep an EOF
boundary for every module. Return multiple independent diagnostics within
a budget, suppress cascading guesses and flag truncation. Test that an
agent can repair a three-error, multi-file input in one edit without
touching valid code. Retain the existing first-error contract for clients.

### Make edits conditional and small

The following is an **interface proposal**. None of the operation names
below is a command in the current seed.

1. Resolve a task against a locked snapshot. Return the selected function,
   types, contracts, relevant callers, tests and short local handles. List
   what was omitted so the model can request more context. Distinguish
   compiler facts from untrusted comments and dependency text. Source
   text should never grant new tool permissions.
2. Resolve typed edits to those handles. Keep the long hashes and source
   maps inside the tool. A compact request might look like this.

   ```json
   {"snapshot":"s3","edit":"renameField","record":"r7","field":"elapsed","to":"duration_ms","allowNewEffects":[]}
   ```

3. Verify the snapshot, symbol identities and old bytes before changing
   any file. Reject stale equal-length edits and conflicting agent patches.
   Expand the request into an atomic candidate, recheck dependents, and
   return the affected symbols, API changes, capability delta and test plan.
4. Execute the plan in isolation. Return a receipt with source and binary
   digests, compiler, actual target, tests run and omitted, failures,
   replay inputs, resource use and measured performance. Only publish a
   candidate that passes the agreed checks. Preserve the original on failure.

Use ordinary Oil expressions for new logic and structured operations for
renames, signature changes and exhaustive cases. A full serialized syntax
tree needlessly repeats structure for many edits. Benchmark both interfaces
on the same unseen tasks before making either the default.

## Priority 2 · Spend fewer tokens and compiler cycles

We measured [four source forms](../bench/agent/README.md#source-representation)
over four programs, with 31 timed builds per form per program on Linux x64.
Removing comments and redundant whitespace retained function names and
reduced the total from 109,703 to 84,781 model-token estimates using
`o200k_base`. The compiler and disk walker dominate that sum. Automatic
short names cost 85,562 tokens. Hash-based names cost 112,415.

The compiler's own median build went from 7.620 ms to 7.021 ms with
compaction and 6.835 ms with short names. The smallest program moved
only from 0.493 to 0.491 ms. Every corresponding executable was
byte-identical. These tests give no evidence of faster application code.
They exclude generating the compact view, restoring edits, retries and
model inference. Token counts are proxies. Agent correctness under
compaction remains unmeasured.

* First omit unrelated declarations and generated tables. Expose literal
  machine instructions and large data by typed, content-addressed references,
  expandable on demand. Keep contracts, invariants and relevant examples.
* Offer reversible whitespace compaction with byte maps. Keep meaningful
  names visible. Store opaque identities in the tool, outside the prompt.
* Cache resolved declarations by profile, target and dependency digests.
  Compare a warm edit with a clean rebuild for diagnostics and output.
  The [current project cache](../bootstrap/tools/oproject/#local-timings)
  can cost more than rebuilding a small app. Measure total edit latency.
* Keep compiler work independent of source presentation. The
  [integrated compiler study](../bench/order-followup/#integrated-compiler)
  found lower build medians on 16 workloads. One paired interval included
  zero. Continue tracking regressions on both declaration orders.

## Priority 3 · Expand what can be verified

* **State and data.** Replace manual workspace offsets such as those in
  [telemetry](../bootstrap/examples/telemetry/main.oil) with typed regions,
  bounded collections and named state. Extend generics to nominal payloads
  and support typed successes in deferred plans. Add signed and fractional
  operations with defined overflow, rounding and conversion behavior.
* **Authority.** Restrict filesystem operations to granted paths and
  distinguish reading, creating and removing data. Separate memory access
  from process termination. Reject unapproved effects in transitive callees
  and enforce execution limits outside the generated program.
* **Portable output.** Report the actual target image size separately from
  the host check. Make the Wasm result ABI explicit. Test maximum-width
  errors through the host boundary. Extend the [portable corpus](../bootstrap/tests/portable/)
  to cover every advertised profile and count unsupported cases separately.
  Windows execution here used Wine and Linux ARM64 used QEMU.
* **Behavior.** Report the failed assertion, inputs, expected and actual
  values. Run model replays, failure injection, independent output checks
  and mutation tests alongside pure tests. Include resource exhaustion,
  interrupted writes and wrong units. A finite suite cannot prove every
  runtime outcome.

## Release criterion

Freeze a held-out task set before tuning. Include new programs, debugging,
cross-package edits, migrations and performance work. Randomize the
representation, use fresh contexts and equal budgets, repeat each task
across models and keep the evaluation tests outside the agent's edit scope.
Track first-check and first-behavior success separately. Count false
successes, dropped tests, retries, total input and output tokens, elapsed
time, p95 check latency, runtime and peak memory. Report failed tasks
alongside cost per verified success. Reject a faster format if it silently
changes behavior, expands permissions or loses required tests on the suite.
