# Independent function diagnostics

Use `oil check --json --all app.oil` to find errors in several functions
in one check. The two flags may also follow the last source path.
A failure exits with status 2 and writes one `oil.check.v1` JSON line to
stdout. The `diagnostics` array contains at most one error per function.
Success returns the usual counts and an empty array. Checking never
creates an executable.

```oil
fn main() -> unit { let x = increment(7); }
fn increment(x: u8) -> u8 { x + 1 }
fn divide(n: u64) -> u64 { 12 / n }
```

Here `increment` can return 256 and `divide` can divide by zero. Both
errors are reported. When the checker encounters the call to the failed
`increment`, it skips the rest of `main` without reporting an unknown
function. This also applies to indirect callers and to handlers passed
to `defer`, `and_then` or `recover`.

## When checking continues

The checker indexes the functions and visits dependencies before their
callers. After one of the errors below, it discards the current body's
partial results and resumes at the next function in that order.

| Check | Recoverable messages |
| --- | --- |
| Expression start and local lookup | `expected expression`, `unknown binding` |
| Call target before argument parsing | `unknown function`, including misspelled record constructors with labels or updates |
| Ordinary call after argument parsing | `invalid arguments` for a wrong argument count, `missing effect` |
| Infix operands | `operator type mismatch`, `invalid comparison`, `expected u64`, `logical operator expects bool` for the right operand |
| Arithmetic | `possible division by zero` for division or remainder, `possible addition overflow`, `possible multiplication overflow`, `possible underflow` |
| Local annotation and expression statement | `binding type mismatch`, `binding outside declared range`, `unused expression` |
| Function result | `return type mismatch`, `return outside declared range` |

Other errors end the check and close the JSON array, preserving earlier
diagnostics. Examples include malformed headers, missing delimiters,
recursive calls, argument type mismatches and borrow errors. Indexing can
detect a later structural error before checking an earlier function body.
The first error can therefore differ from ordinary `check --json`.

The checker reports up to 32 diagnostics. Each imported file and each
reported error may need a path snapshot. With more than 2,016 imports,
the limit is 2,048 minus the number of imported files. For example,
2,047 imports leave room for one error.

Plain `check`, `check --json` and [`check --json --detail`](../call-diagnostics/)
keep their first-error behavior. Choose either `--all` or `--detail` after
`--json`.

## Run the tests

From the repository root, run `python3 bootstrap/tests/multi/verify.py`.
An optional directory argument selects staged compilers instead of
`bootstrap/seeds`. The [runner](verify.py) selects `oil-macos-arm64` on
Apple silicon and the matching `oil-linux-x64` or `oil-linux-arm64` on
Linux. Set `QEMU_AARCH64` on Linux x64 or `QEMU_X86_64` on Linux ARM64
to the other architecture's emulator to test both Linux compilers.

The suite checks byte positions across files, narrow returns, failed
handlers and a 4,096-edge call chain. It also checks the collection
limits, a terminal error after recovery, and the default modes.
