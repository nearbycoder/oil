# Run affected tests with otest

Use `otest` while editing a locked project with deterministic, independent
tests. The first request runs the entire suite. Later requests check all
sources and run only tests affected by the edit. Use `--full` for a fresh
execution of every test before shipping.

## Try an edit

Use Bash, Python 3.8+ and a matching host seed in a checkout on Linux x64,
Linux ARM64 or Apple silicon. Use trusted projects and a private state
directory outside the project. Tests execute on your machine without a
sandbox.

From the repository root, try the two-package counter on a disposable copy.

```bash
set -eu
work=$(mktemp -d)
app="$work/counter"
cp -R bootstrap/examples/project "$app"
test_command=(bootstrap/tools/otest/otest "$app" --state-dir "$work/state" --checked)
"${test_command[@]}"
"${test_command[@]}"

python3 - "$app/src/receipt.oil" <<'PY'
from pathlib import Path
import sys
file = Path(sys.argv[1])
file.write_text(file.read_text().replace("Receipt(true, left)", "Receipt(true, wrap_add(left, 0))"))
PY
bootstrap/tools/oproject/oproject lock "$app" > "$work/Oil.lock"
diff -u "$app/Oil.lock" "$work/Oil.lock" || test "$?" = 1
```

The first run executes three tests. The repeat checks the same snapshot
and skips all three. Review the lock diff. Only the hash of
`src/receipt.oil` should have changed. Continue in the same shell.

```bash
cp "$work/Oil.lock" "$app/Oil.lock"
"${test_command[@]}"
"${test_command[@]}" --full
```

The edit runs `test_shortfall` and `test_remaining`. Both call `receipt`.
The stock package's `test_exact_stock` has no dependency on that function.
The final request runs all three again.

## Command and report

```text
otest PROJECT --state-dir DIR [--timeout SECONDS] [--checked] [--full]
```

Each accepted invocation writes one `oil.otest.v1` JSON object. Check both
`ok` and the process status. Read `error` and the nested diagnostics on
failure. Exit 1 means a lost test, failed assertion, invalid test signature
or empty suite. Exit 2 covers usage, input, state, compiler, timeout and
driver failures. Invalid arguments print usage on stderr.

| Field | Meaning |
| --- | --- |
| `before`, `snapshot` | Last passing and current [oinvalidate](../oinvalidate/) snapshot digests when available |
| `compiler`, `policy`, `toolsSha256` | Host target, compiler hash and flags, check mode, timeout, index flags and digest of participating tools |
| `tests`, `added`, `removed` | Test identities in discovery order, each `package::path::name` |
| `selected`, `reused` | Tests selected for execution and those covered by earlier successes |
| `mode`, `reason` | `full`, `focused` or `skip` and the selection reason. Mode is null if planning failed. |
| `check` | Fresh whole-project compiler report when available |
| `execution` | Original [oproject](../oproject/) report or null if the driver did not run |

`execution.suite` contains only the tests in that execution. A focused
run passes repeated `--only NAME` arguments to `oproject`. A skip builds
no test runner. Neither is a fresh full-suite baseline. For a baseline
usable by `oproject test --baseline`, save the successful `execution`
object from a full run.

## Checks, state and recovery

- Every request captures a locked [opack](../opack/) snapshot. The private
  ordered sources checked by oinvalidate are also used for execution.
  Keep the checkout and project stable during capture. The 2 MiB index
  bound and native compiler limits apply. Libraries can omit `main`.
  Removing an existing application's `main` fails the check.
- The index checks with `--must-use --strict-borrows`. These are also the
  default runner flags. With `--checked`, a second whole-project check
  uses the stronger policy, including on skips, and the driver checks and
  builds with `--checked`. Once it succeeds, keep passing `--checked` with
  this state directory. The timeout defaults to five seconds. Choose 1
  to 86,400 whole seconds for the selected native suite. It excludes
  compilation and analysis.
- The comparison follows references in both the last passing graph and
  the current one. A changed test body or dependency selects that test,
  as does adding a test. Comments and position changes alone allow reuse.
  Private helpers participate in the graph. Only shared `test_*` functions
  count as tests. A rename, move between files or packages, removal or
  conversion to private fails the membership guard even with `--full`.
  To accept an intentional removal, review the change and start a new
  state directory.
- Compiler, target, helper, check policy or timeout changes require a full
  run. References to `main` also require a full run because the generated
  runner replaces the entry point. A compiler or test failure, stale lock,
  timeout or interruption during a run preserves the required identities
  and forces a full run on retry. Only success publishes a reusable graph.
- Use one owner-only directory per project path. Its `otest.json` contains
  a checksummed declaration graph, including identifiers, signatures and
  constants. Writers serialize with an advisory directory lock. Atomic file
  replacement protects against interrupted writes. The checksum detects
  accidental changes. Keep the directory trusted. Losing it loses the
  membership guard.
- Selection depends on the resolved source graph. It cannot establish
  machine-code equivalence or predict nondeterminism, the resource needs
  of a combined suite or whether a weakened assertion still tests the
  intended behavior. A smaller selection can cost more than a clean run
  on a small project.

Run `bootstrap/tools/otest/verify.sh` from the repository root. It compares
focused and full execution, traces compiler invocations and checks failure
and recovery paths. When available, it also exercises both sizes of the
[frozen edit fixtures](../../../bench/agent/edit-oracle/).
