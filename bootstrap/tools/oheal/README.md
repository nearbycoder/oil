# Diagnose and repair a locked application

[`oheal`](oheal) diagnoses the first compiler error in an offline Oil
project. For a supported argument mismatch it can produce a unified diff
of the repaired sources and `Oil.lock`. It works on private copies and
runs the full candidate suite before publishing the patch. It never runs
the application's entry point.

## Try it

Run from the repository root. This example uses Git and jq. Break one
call in a disposable copy of the [two-package counter](../../examples/project/).
Lock the broken bytes deliberately so the diagnostic and repair refer to
the same revision.

```bash
set -euo pipefail
work=$(mktemp -d)
heal=bootstrap/tools/oheal/oheal
project=bootstrap/tools/oproject/oproject
cp -R bootstrap/examples/project "$work/app"
sed 's/order(2, 7)/order("2", "7")/' "$work/app/src/receipt.oil" > "$work/changed"
mv "$work/changed" "$work/app/src/receipt.oil"
"$project" lock "$work/app" > "$work/app/Oil.lock"

"$heal" diagnose "$work/app" > "$work/diagnosis.json"
jq '.diagnosis.remaining.diagnostics' "$work/diagnosis.json"
snapshot=$(jq -er 'select(.status == "repairable") | .snapshot' "$work/diagnosis.json")
"$heal" repair "$work/app" --snapshot "$snapshot" -o "$work/fix.diff" > "$work/report.json"
jq '{status, edits: .fix.patch, membership, patchSha256}' "$work/report.json"

cp -R "$work/app" "$work/review"
git -C "$work/review" apply --check "$work/fix.diff"
git -C "$work/review" apply "$work/fix.diff"
"$project" test "$work/review" --locked --timeout 5
```

The call to `order` in `src/receipt.oil` uses parameters declared in
`vendor/stock/order.oil`. Two unquotes restore `order(2, 7)`. All three
tests pass on the repaired snapshot. The broken copy stays unchanged.

## Require result and borrow checks

Choose either flag or both when diagnosing, then repeat the same flags
when repairing. This example uses the [locked mixer](../../examples/agent-cycle/project/)
and checks the applied patch against the full passing report from the repair.

```bash
set -euo pipefail
work=$(mktemp -d)
heal=bootstrap/tools/oheal/oheal
app=bootstrap/examples/agent-cycle/project
checks=(--must-use --strict-borrows)
"$heal" diagnose "$app" "${checks[@]}" > "$work/diagnosis.json"
snapshot=$(jq -er 'select(.status == "repairable") | .snapshot' "$work/diagnosis.json")
"$heal" repair "$app" --snapshot "$snapshot" "${checks[@]}" -o "$work/fix.diff" > "$work/report.json"
jq '{checks, before: .before.checks, after: .after.checks, membership}' "$work/report.json"
jq -e '.after' "$work/report.json" > "$work/baseline.json"
cp -R "$app" "$work/review"
git -C "$work/review" apply "$work/fix.diff"
bootstrap/tools/oproject/oproject test "$work/review" --locked "${checks[@]}" \
    --baseline "$work/baseline.json" --timeout 5
```

Two edits restore `volume_byte(42, true)`. All three tests pass. The
compiler also checks `preview`, which reads a write result with `try`
before borrowing the packet. Removing `try` in a relocked copy leaves
a discarded result. Starting a borrow before the write creates a borrow
conflict. Either change stops the repair after the two edits with status
`unsupported` and the diagnostic in `remaining`. No diff is published.

* [`--must-use`](../../tests/must-use/) requires a read of a result on
  every modeled path out of scope. It cannot prove correct error handling.
* [`--strict-borrows`](../../tests/exclusive/) checks conflicts through
  tracked slice aliases. Independently constructed views can still overlap.

## Keep tests across revisions

By default, oheal compares the repaired suite with the locked input.
If an earlier edit dropped a test before you locked that input, both
copies can have the same smaller suite. To catch this, save a passing
full `oproject test` report from a good revision, or extract `.after`
from a successful repair as above. Use the same report on both commands.

```bash
checks=(--must-use --strict-borrows --baseline "$work/baseline.json")
"$heal" diagnose "$app" "${checks[@]}" > "$work/next.json"
snapshot=$(jq -er 'select(.status == "repairable") | .snapshot' "$work/next.json")
"$heal" repair "$app" "${checks[@]}" --snapshot "$snapshot" -o "$work/next.diff"
```

The `baseline` comparison checks the locked input's declarations without
executing tests. Each previous test must still be runnable under the same
name in the same file. Making one private, moving it or replacing it
with a different test fails at stage `baseline`, even when the total count
stays the same. Look in `baseline.missing` for the lost names. New tests
in `baseline.added` are allowed. The repair must retain and pass all of
them too. The separate `membership` comparison below still requires an
exact match between the input and candidate.

Supply a regular file of at most 8 MiB. A symlink to the file is rejected.
Relative paths start at the caller's working directory.
The snapshot binds the report's exact bytes,
including formatting, independently of its path. Omitting or replacing
the report requires a fresh diagnosis. The report must satisfy
[oproject's baseline rules](../oproject/), including retention of its
compiler checks. Focused and failing reports cannot serve as baselines.

## Interface

```text
oheal diagnose PROJECT [--must-use] [--strict-borrows] [--baseline FILE]
oheal repair PROJECT --snapshot SHA256 -o NEW_PATCH [--must-use] [--strict-borrows] [--baseline FILE] [--max-edits N] [--timeout SECONDS]
```

* `diagnose` checks a locked project without running tests. A successful
  diagnosis reports `clean`, `unsupported` or `repairable`. The last status
  means the first error has a supported repair. More errors can follow.
* `repair` repeats the diagnosis. Supply the **top-level** lowercase
  `snapshot` from the same host. It binds the manifest digest, ordered
  project-relative paths, exact locked source bytes, seed, compiled
  helpers, the oheal and oproject drivers, the requested compiler
  checks and any supplied baseline. It is independent of the project
  directory. A comment-only change and relock invalidates the token.
* Both checks are off by default. Each flag can appear once in either
  order. Adding, dropping or switching checks requires a fresh diagnosis.
  Reordering flags, changing the edit budget or setting a different
  timeout leaves the snapshot unchanged.
* The default budget is eight edits. Choose 0 through 64. A budget of
  zero permits no changes. Each native test executable gets five seconds
  by default. Choose 1 through 86,400 whole seconds. There is no compiler
  or whole-command deadline.
* Use a fresh output name in an existing directory outside the project.
  The driver stages the diff beside the destination and publishes it with
  an exclusive hard link. It refuses existing paths, including dangling
  symlinks. Put redirected reports outside the project too.

Each invocation except `--help` emits one `oil.heal.v1` JSON object to
stdout. Tool errors may also appear on stderr. Check the exit code and
`ok` before consuming the report.

| Exit | Status | Result |
| --- | --- | --- |
| 0 | `clean`, `unsupported`, `repairable` | Diagnosis completed. No patch. |
| 0 | `repaired` | Repair published at stage `publish`. |
| 1 | `clean`, `unsupported`, `budget` | No complete nonempty repair. No patch. |
| 2 | `rejected` | Usage, input, stale snapshot, test, verification or system failure. No patch. |

`diagnosis` is [ofix](../ofix/)'s zero-budget report. Its nested status
`budget` identifies an available edit. Read `diagnosis.remaining` for
the original detailed compiler diagnostic. On a stopped repair,
`remaining` describes the first error in the intermediate copy. Its byte
offsets reflect earlier quote removals, including those in dependencies.
For a budget stop, unsupported repair or a rejected proposal or step,
`appliedEdits` counts completed edits in the private copy and `reason`
gives the helper's reason code, such as `edit_limit` or
`decimal_out_of_range`. If the helper refuses a call before it can
produce a diagnosis, look for a fresh detailed check in `remaining`.
For example, an earlier array parameter with a computed length such as
`[u64; 1+1]` causes `declaration_mismatch`.
The command still exits 2. No partial edit list is published.

When either compiler flag is present, top-level `checks.mustUse` and
`checks.strictBorrows` record the requested policy. The driver omits
`checks` when both flags are absent. On a published flagged repair the nested
project reports must match both choices exactly. `before.checks.verified`
is false because compilation failed. `after.checks.verified` must be true
and the full suite must pass. `fix.checks` still counts compiler passes.

A published repair includes the original `before` compiler rejection,
the passing `after` test report, the `membership` comparison, the SHA-256
of the exact diff in `patchSha256` and the full `fix` report. Its edit
spans are zero-based, file-local, half-open byte ranges against the
original sources. The edits are sorted for replay in descending byte
order per file. The diff also updates the lock.

## Checks and limits

1. [opack](../opack/) checks the exact lock, package graph, imports and
   paths. The driver unpacks only that snapshot, verifies the private copy
   against the original and rejects symlink components below the project
   root and multiply linked input files.
2. Diagnosis and every intermediate check use the requested flags over
   the complete ordered source list. Both locked [oproject](../oproject/)
   test invocations use those flags too. The project driver probes each
   rule with an invalid program before checking the project and uses the
   same flags for the test build. A missing compiler capability stops the
   repair. The original locked test command must stop **at compilation**.
   [gate.oil](gate.oil) requires the
   ordinary invalid-arguments diagnostic. Its entire check report must
   match a fresh seed check. The detailed checker must independently yield
   a repairable `call.type`. An actual failed test, timeout or discovery
   failure stops the operation.
3. The driver calls the existing [orepair](../orepair/) proposer and
   [ofix guard](../ofix/guard.oil) directly to retain the checked copies.
   Only bare quoted booleans and canonical in-range unsigned decimals
   qualify. Earlier signed integers, scalar options and
   [callbacks](../../tests/callbacks/) stay in place. For example, given
   `i: i64, f: fn(u64) -> u64, n: u64`, `call(-1, inc, "0")` can become
   `call(-1, inc, 0)`. For `v: option<u64>, flag: bool`, `show(some(42), "true")`
   can become `show(some(42), true)`.
   A [result with an optional success](../../tests/result-options/)
   also counts once. For `r: result<option<bool>, u64>, n: u8`,
   `take(ok(some(false)), "42")` can become `take(ok(some(false)), 42)`.
   The option can also hold `u64` or `bytes`. The error must be `u64`.
   An earlier [record with an optional field](../../tests/generic-options/)
   counts once. For `b: Box<bool>, flag: bool`, only the last argument of
   `show(Box(some(false)), "true")` changes. Generic functions qualify
   when earlier record arguments bind every type parameter and the
   target explicitly declares an eligible scalar type.
   Earlier `[u64; N]` arrays and `result<[u64; N], u64>` values also
   stay intact. The [shared scanner](../orepair/#supported-repairs-and-limits)
   accepts single-digit lengths from 1 through 8 for arrays and 1 through
   7 for checked results. For `r: result<[u64; 2], u64>, n: u8`,
   `check_copy(array_set([1,2], 0, 42), "42")` can become
   `check_copy(array_set([1,2], 0, 42), 42)`.
   Each step checks the snapshot, file, parameter and literal,
   removes exactly two quotes and rechecks the whole program. The guard
   independently replays the journal against the originals. The new
   locked opack snapshot must have the same manifest digest and match the
   replay's digest over **all** ordered paths and contents.
4. Only a successful full locked candidate test run qualifies. A prior
   baseline may predate the broken input. There is no passing original
   report for a program that cannot compile.
   The driver runs [oproject's baseline comparison](../oproject/baseline.oil)
   in reverse, taking the real candidate report as the baseline and
   discovering tests in the original under the same policy. Both
   directions must match.
   `missing` means a candidate test was absent from the original.
   `added` means the candidate dropped an original test. Empty, partial,
   invalid and failing suites are rejected. Save `after` for future
   `oproject test --baseline` runs. They must retain all checks from that
   report, even when a runner is already cached.
5. The driver verifies both private snapshots and repeats replay after
   testing. It rechecks the live input and any supplied baseline before
   publication. Review the diff, especially edits in tests or vendored
   code. Membership protects
   names and files. Passing tests cannot establish intended behavior.

Use trusted, stable project and toolchain directories and an executable
`TMPDIR` outside the project. There is no checkout lock or OS sandbox.
Test execution uses the existing native pure-test runner. Recheck the
snapshot before applying if another writer could have changed the tree.
There is no unlocked, focused, cached or in-place mode. Repair never
reads or populates oproject caches and rejects cached reports from its
own test runs. A prior full report used as a baseline may include cache
metadata.

Requires Bash, local file utilities, SHA-256, `diff`, `link` and the
checked-in seed. Host selection follows oproject on Linux x64, Linux
ARM64 and Apple silicon. Applications need a `main` and a nonempty suite.
The existing compiler, opack, ofix and test-discovery bounds apply,
including 1,024 project sources, 3 MiB per framed repair snapshot, 2 MiB
combined for discovery and 524,288 scanner tokens. The report gate accepts
up to 8 MiB, 300,000 JSON tokens and 16 levels per child report.

## Verification

Run [verify.sh](verify.sh) with Python 3 and Git. Set `QEMU_AARCH64`
on Linux x64 or `QEMU_X86_64` on Linux ARM64 to a user-mode emulator for
the other CPU. The tests compare gate builds from both seeds and run
the complete workflow with guest compiler, helpers and test executable
via temporary launchers. They compare public ofix reports, replay diffs
on fresh projects and exercise drift in paths, lock, diagnostics, suite
membership, results and candidate bytes. The mixer exercises all four
policies, stale tokens, violations exposed by the edits and baseline
downgrades on warm caches. A copy of [tiles](../../examples/tiles/)
exercises two file-local `edge` helpers across three packages, a failed
root test after a transitive edit, and a dropped test hidden by a new one.
The array project checks a hit and a miss, retains both tests across
two scalar edits and refuses publication if the saved rule changes
after the candidate tests pass.
The generic record and optional success projects check present and absent
options, nested repairs and refusal after a saved argument index changes.
The latter also exercises the error arm and catches a test made private
even when a new test keeps the count unchanged.
Tests also simulate a compiler that ignores a flag, change the checks
reported by each locked run and inject violations in a dependency before
candidate testing.
All tool substitutions and project mutations are confined to temporary
directories.
