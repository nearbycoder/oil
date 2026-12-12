# One offline project command

[`oproject`](oproject) is a **Bash process driver** for Linux x64, Linux
ARM64 and [Apple silicon](../../targets/macos/).
[opack](../opack/) handles packages, imports and SHA-256 in
Oil. [suite.oil](suite.oil) uses the [oindex](../oindex/) parser to
discover tests, generate an Oil entry point and report results. The
driver builds its helpers in a fresh temporary directory on every run.
It uses the system Bash and file utilities on Linux and macOS. It needs
no registry, language runtime, network connection or installed Oil compiler.

## Try it

From the repository root, run the [two-package example](../../examples/project/).

```bash
set -euo pipefail
project=bootstrap/examples/project
oil=bootstrap/tools/oproject/oproject
out=$(mktemp -d)
"$oil" check "$project" --json
"$oil" test "$project"
"$oil" build "$project" -o "$out/counter"
"$out/counter"
```

Three tests pass. The host executable prints `Remaining stock: 12`.
If you call the driver from the project directory, omit the directory
argument. Relative output paths start at the caller's working directory.
Use `./` before a path beginning with a dash.

## Commands

| Command | Behavior |
| --- | --- |
| `check [DIRECTORY]` | Check the application and report the native seed's counts and first diagnostic. |
| `build [DIRECTORY] -o FILE [--target TARGET]` | Check, then compile a new executable. The host platform is the default. |
| `test [DIRECTORY] [--timeout SECONDS] [--only NAME]...` | Run all pure tests on the host or select exact test names. |
| `test [DIRECTORY] [--timeout SECONDS] --baseline FILE` | Require previous test identities before running the full suite. |
| `lock [DIRECTORY]` | Print a candidate lock to stdout using the existing opack format. |

The Linux seeds accept both `linux-x64` and `linux-arm64`. For example,
run `"$oil" build "$project" -o "$out/counter-arm" --target linux-arm64`
on Linux x64 to produce an ARM64 ELF. The Apple silicon seed supports
`macos-arm64` and emits an ad hoc signed Mach-O. The same target choices
apply to [opack/build.sh](../opack/build.sh), which takes an output path
and a required target. Both drivers reject unsupported host and target
pairs. For Linux to macOS cross-compilation, use the separate
[Mach-O compiler](../../targets/macos/#build-a-sample).

Check, build and test accept `--locked` (the default) or `--unlocked`.
Each prints JSON. The optional `--json` flag makes that choice explicit.
All three commands validate the manifest, source paths, import graph and
size limits even with `--unlocked`. A lock mismatch stops the operation
before the compiler reads project code. For an intentional edit, use
the following from the project directory with `oproject` on PATH.

```bash
set -euo pipefail
oproject check --unlocked
oproject test --unlocked
oproject lock > Oil.lock.new
mv -- Oil.lock.new Oil.lock
oproject test
```

Review and commit the source and lock together. A lock covers the exact
manifest and source bytes. It excludes the compiler and build target.
Use a trusted lock, a stable project tree and an executable temporary
filesystem. When compiling, the driver unpacks one
[snapshot](../opack/#commands-and-locks) into a private directory,
preserving relative paths and original bytes.
The seed and test generator read only those copies. Build publishes the
completed image with the system `link` command in the output directory.
Its parent must already exist and support hard links. Existing files,
directories and symlinks stay untouched.

## Reuse previous compilations

Check, build and test accept `--cache-dir DIR`. Omit the flag to disable
persistent caching, the default. Relative cache paths start at the caller's
working directory. Try two builds with the same cache and fresh output names.

```bash
set -euo pipefail
oil=bootstrap/tools/oproject/oproject
project=bootstrap/examples/project
out=$(mktemp -d)
cache=$out/cache
"$oil" build "$project" --cache-dir "$cache" -o "$out/first"
"$oil" build "$project" --cache-dir "$cache" -o "$out/second"
cmp "$out/first" "$out/second"
"$oil" test "$project" --cache-dir "$cache"
"$oil" test "$project" --cache-dir "$cache"
```

After lookup, the JSON report includes `cache.key` (SHA-256) and
`cache.hit` (boolean). Each command gets a separate entry. A check hit
reuses the successful compiler report. A build hit also copies the
executable to a fresh inode before the usual exclusive publication.
A test hit reuses the compiled runner. The driver repeats discovery and
any baseline comparison on every invocation. If the guard passes, the
tests run again even after a previous failure. The driver never caches test
outcomes or compiler failures. The seed's own `check.reused` count stays unchanged.

Every request rebuilds the Oil helpers it needs and obtains a fresh
snapshot. Locked requests verify the full lock before lookup. Unlocked
requests ignore the lock and use a separate key. The key covers the
manifest digest, ordered paths and original bytes of every source across
all dependencies, host, target, command, lock policy, driver scripts,
seed executable and compiled packager. Test keys also cover the compiled
suite helper, replacement path, generated source and any `--only` names
in argument order. Focused and full runs have separate keys even when
they generate the same runner. A comment edit invalidates a whole
project entry. Changing only the output name or
adding `--json` preserves the key.

Use a **trusted local directory** outside the project and keep the
toolchain and cache path stable. The driver creates `DIR/oproject-v1`
with mode 0700 and requires that directory to belong to the current
user. Reserve it for cache entries. Concurrent writers may duplicate work
and publish complete entries by atomic rename without lock files. The
driver checks a private copy against a digest covering its key and bytes,
then rebuilds on a checksum mismatch. SHA-256 detects accidental damage.
Anyone who can rewrite entries and digests can supply executable code.
Avoid shared or downloaded caches. Entries persist without eviction.
Remove `DIR/oproject-v1` between runs to clear them.

### Local timings

These Linux x64 measurements are median milliseconds for 11 locked
invocations after one warmup, including process startup. Each cold run
used a new directory and each hit reused it with a fresh output path.
The larger project declared [oil.oil](../../oil.oil) as its only source.

| Project and command | Cache disabled | Cold | Hit |
| --- | ---: | ---: | ---: |
| Two-package example, check | 8.9 | 13.8 | 11.1 |
| Two-package example, build | 11.0 | 16.9 | 13.8 |
| Two-package example, test | 14.6 | 21.1 | 18.4 |
| Compiler, check | 24.4 | 31.0 | 15.4 |
| Compiler, build | 36.9 | 44.7 | 17.2 |

Hashing and copying can cost more than recompiling a small project.
The cache and build reports use the system `sha256sum` on Linux and
`shasum -a 256` on macOS. Times vary with machine, filesystem and tool versions.

## Tests

Write top-level functions such as the following in any declared source.

```oil
fn test_exact_stock() -> bool {
    match order(9, 9) {
        Order.Filled(left) { left == 0 }
        Order.Short(missing) { false }
    }
}
```

Discovery uses resolved file order and declaration order within each
file. A test's name starts with `test_`. It takes no arguments, returns
`bool` and declares no effects. Invalid signatures produce failed rows
without calling the functions. False results also leave later tests
enabled. An empty suite fails. Only `test` supports a library without
`main`. For an application the seed checks the original program first.
The driver then substitutes a generated `main` in the temporary copy,
compiles the runner and restores the original for reporting. The
application entry point never runs. Keep its declaration in one file
and avoid calling it from other functions, since the replacement can
change their effect requirements or introduce recursion.

The test runner writes one result byte per test. The Oil reporter checks
the entire byte stream against the original declarations before producing
JSON. Run only trusted projects. Native execution has no sandbox and
defaults to an unlimited runtime.

For unattended runs, `oproject test --timeout 10` gives the **whole native
suite** ten seconds of wall time. Pass a decimal integer from 1 to 86400
without leading zeros. The limit starts after compilation or cache lookup.
It applies equally to fresh and cached runners and leaves the cache key
unchanged. The driver uses Bash and `mkfifo` on both Linux and macOS.
If time expires, it stops the runner, discards incomplete results and
exits 2. The JSON report includes `stage` set to `"test"`, `ok` set to
`false`, `timedOut` set to `true` and the numeric `timeoutSeconds` limit.
There is no `suite` field on timeout.

Use the seed's separate `model` workflow for simulation drivers.

### Run specific tests

Repeat `--only NAME` to select exact, case-sensitive function names across
all reachable packages. For example, run these two tests from the repository
root.

```bash
bootstrap/tools/oproject/oproject test bootstrap/examples/project \
    --only test_remaining --only test_exact_stock
```

The report lists `test_exact_stock` first because its file comes first in
discovery order. Each selected test runs once, even if requested twice.
The runner calls only the selected tests. The compiler still checks the
project, and selected tests with invalid signatures still fail with `E080`.
Rows keep their original files and source positions.

Supply a complete `test_` identifier with each flag. An empty or malformed
name is a usage error (status 2). If **any** name is absent, discovery
reports the first missing name and exits 1 before cache lookup or execution.
There is no prefix or wildcard matching.

Completed focused runs set `suite.partial` to `true` and count only the
selected tests, even when every test was named. Omit `--only` to run the
full suite and save a baseline. The driver rejects `--only` together with
`--baseline` and rejects focused reports as baseline inputs.

### Keep previously passing tests

Save a successful test report **before** editing. Keep it outside the
candidate's control. Pass its path relative to the caller's working
directory or use an absolute path. Run this example from the repository root.

```bash
set -euo pipefail
oil=bootstrap/tools/oproject/oproject
project=bootstrap/examples/project
out=$(mktemp -d)
"$oil" test "$project" --timeout 10 > "$out/before.json"
# After editing the project, check the candidate against the saved suite.
"$oil" test "$project" --unlocked --baseline "$out/before.json" --timeout 10
```

`--baseline FILE` requires every previous test to remain runnable in the
same project-relative file under the same name. Moving a declaration within
its file or reordering tests is fine. Renaming a test, moving it between
files or giving it an invalid signature loses its old identity. New runnable
tests are allowed and run with the rest. A successful guarded report can
serve as the next baseline, making those additions required too. The guard
compares identities only. It cannot detect a weakened test body or verify
the provenance of the saved report.

The [guard](baseline.oil) uses Oil's [JSON reader](../../lib/json/) and
the same snapshot and discovery rules as the test generator. It accepts one
successful `oil.project.v1` test report with a nonempty `oil.test.v1` suite,
consistent counts, unique names and passing rows. It accepts reports from
any supported host and either lock mode. The file must be regular and fit
within 8 MiB, 300,000 JSON tokens and 16 nesting levels. A missing, empty,
malformed, oversized or failed report stops the command at stage
`baseline` with status 2. The guard never runs the test executable on
rejection, including on a cache hit.

After comparison, the report includes `baseline.ok`, the `required` and
`discovered` counts of runnable tests, and `missing` and `added` arrays.
Each array lists file and name pairs in its own suite's discovery order.
For example, renaming `test_remaining` to `remaining` in the
[review example](../../../docs/agent-review.md) and regenerating the lock
produces this `baseline` object.

```json
{"ok":false,"required":3,"discovered":2,"missing":[{"name":"test_remaining","file":"src/main.oil"}],"added":[]}
```

Missing tests stop the command at stage `baseline` with status 1 and no
`suite`. On success the normal check, execution and timeout rules apply.
The comparison stays in the report even if a later stage fails.
`--baseline` leaves the compilation cache key and timeout budget unchanged.

## Reading reports

Every check, build or test request writes one `oil.project.v1` object to
stdout. Check `ok` and the process status before using the data. The
envelope includes `command`, `locked` (requested policy), `target` and
`stage`. Bootstrap and system errors can also write to stderr.

| Status | Meaning |
| --- | --- |
| 0 | Successful operation |
| 1 | Unknown selected tests, missing required tests, failed tests, invalid signatures or an empty suite |
| 2 | Usage, input, lock, discovery, compiler, execution or I/O failure |

- A completed check or build includes `check`, the unchanged
  [oil.check.v1](../../README.md#diagnostics-for-agents) report. On a
  cross-build, `checkTarget` identifies the host used for its size budgets.
  `target` identifies the output platform. A rejected project includes the same
  diagnostic object at stage `check`.
- A successful build also includes `artifact.bytes` and `artifact.sha256`
  (lowercase hex). They describe the exact executable published at `-o FILE`,
  including on a cache hit. For a cross-build, `check.imageBytes` still
  describes the host image and can differ from `artifact.bytes`.
- A completed test includes `suite` with schema `oil.test.v1`, counts
  `passed` and `failed`, `tests` and `diagnostics`. Each row carries
  `name`, project-relative `file`, zero-based identifier `byte`, one-based
  `line` and byte `column`, and `ok`. A failing row includes a diagnostic
  with code `E080` for invalid signatures or `E081` for false. An empty
  suite reports `E082` in `diagnostics`.
- On infrastructure or input failures, inspect `stage` and `message`.
  The stages are `usage`, `bootstrap`, `pack`, `cache`, `discover`, `baseline`, `check`, `build`,
  `test-build` and `test`. A discovery error can include an `index`
  object with [oil.index.v1](../oindex/#reading-the-response) coordinates.
  Diagnostics at `test-build` can point into generated code.

Check and build follow [opack's bounds](../opack/#bounds-and-verification)
and the native compiler limits. Test discovery additionally uses the
indexer's 2 MiB and 524,288-token limits. Generated code also consumes
compiler space.

## Verification

Run [`bootstrap/tools/oproject/verify.sh`](verify.sh) from the repository
root on Linux or an Apple silicon Mac. In a temporary directory the suite
checks the example, regenerates its lock, runs the tests, builds and
executes the application. It compares each supported image with a direct
seed build, checks reported lengths and SHA-256 digests against published
bytes and verifies ELF headers on Linux or signatures on macOS.
The tests also exercise stale locks, duplicate builds, dangling symlinks,
directory targets, unsupported cross-builds, byte locations, invalid and
effectful tests, corrupted result streams and the discovery limit.
Selection cases check missing names, original row positions, skipped
execution, cache separation and rejection of partial baselines.
Baseline cases cover lost, renamed, moved, skipped and added tests,
invalid reports and a runner that records whether it started.
Timeout cases exercise a looping test on cold and warm runs, interruption
and child cleanup. Cache cases cover cold and warm builds, invalidation across the package
graph and toolchain, damaged or misplaced entries, concurrent builds and
a test runner that changes its output between runs.
An integration case uses [odoc](../odoc/) coordinates for an oindex rename
across the vendor and application, checks lock invalidation, recompiles
and tests the edits, compares executable bytes, then verifies that
[olint](../olint/) and the seed catch a removed match arm.

Verification needs Python 3. macOS uses `shasum` and `codesign`. Linux
uses `sha256sum`. On Linux set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on
ARM64 to a user-mode emulator for execution on the second CPU and
comparisons between the two seeds.
