# One offline project command

[`oproject`](oproject) is a **Bash process driver** for Linux x64, Linux
ARM64 and [Apple silicon](../../targets/macos/).
[opack](../opack/) handles packages, imports and SHA-256 in
Oil. [suite.oil](suite.oil) uses the [oindex](../oindex/) parser to
discover tests, generate an Oil entry point and report results. The
driver runs its helpers from a fresh temporary directory on every run.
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
The seed and test generator read only those copies. Files in different
packages or in the same directory can each declare their own
[`private fn`](../../tests/private-functions/) with the same name. A
sibling import does not expose the other file's private helpers.

Build publishes the completed image with the system `link` command in
the output directory.
Its parent must already exist and support hard links. Existing files,
directories and symlinks stay untouched.

## Require additional compiler checks

Pass safety flags to `check`, `build` and `test`. Each applies to one
invocation and defaults to off. The driver rejects duplicates and
rejects all safety flags on `lock`.

```bash
set -euo pipefail
oil=bootstrap/tools/oproject/oproject
project=bootstrap/examples/project
out=$(mktemp -d)
checks=(--must-use --strict-borrows)
"$oil" check "$project" "${checks[@]}"
"$oil" build "$project" "${checks[@]}" -o "$out/counter"
"$oil" test "$project" "${checks[@]}" --cache-dir "$out/cache" --only test_remaining
```

* [`--must-use`](../../tests/must-use/) requires a read of a result on
  each modeled path out of scope. A local named `_discard_REASON` marks
  an intentional discard. A read alone cannot establish correct error handling.
* [`--strict-borrows`](../../tests/exclusive/) rejects conflicting uses of
  a borrowed slice through known aliases. Independent descriptors can still
  refer to the same bytes.
* [`--checked`](../../tests/helper-lifetimes/) enables both checks and
  rejects tracked writes when the compiler cannot prove that they miss
  a live loan. This can reject a write that is disjoint at runtime.
  In the example, set `checks=(--checked)` to require this policy.

The compiler checks the entire resolved snapshot, including dependencies,
the original application entry point and unselected tests. It uses the
same options for the requested build, full or focused test runner, and
any diagnostic retry. Libraries without `main` include the generated test
entry in the initial check. These options apply to project code and generated
drivers. The packager and discovery helper build with their usual settings.

On a fresh check the driver first asks the same compiler to reject a small
invalid program for each requested rule with the chosen combination of
flags. A missing or unexpected diagnostic stops the command with status 2
at stage `check`. It never retries with fewer checks. A failed project
check prevents image publication and test execution.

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
`cache.hit` (boolean) for the exact snapshot. Each command gets a
separate entry. A check hit reuses the successful compiler report.
A build hit also copies the executable to a fresh inode before the usual
exclusive publication.
Test runs can reuse a compiled runner. The driver repeats discovery and
any baseline comparison on every invocation. If the guard passes, the
tests run again even after a previous failure. The driver never caches test
outcomes or compiler failures. The seed's own `check.reused` count stays unchanged.

Every request obtains a fresh snapshot. Locked requests verify the full
lock before looking up a project check or runner. Unlocked
requests ignore the lock and use a separate key. The key covers the
manifest digest, ordered paths and original bytes of every source across
all dependencies, host, target, command, lock policy, compiler checks, driver scripts,
seed executable and compiled packager. Test keys also cover the compiled
suite helper, replacement path, generated source and any `--only` names
in argument order. Focused and full runs have separate keys even when
they generate the same runner. A comment edit invalidates a whole
project entry. Changing only the output name or
adding `--json` preserves the key. Both the snapshot and standalone runner
keys distinguish all five policies. Adding either implied flag to
`--checked` or reordering the flags preserves both keys. A snapshot hit reuses the successful
check and its compiler probes for that mode and compiler.

Cached builds reuse the compiled `opack` helper across projects and edits.
The driver copies the compiler and any complete set of candidate helpers
into a private workspace in one `cp` invocation. The compiler keeps its
`oil-HOST` basename on both hits and misses. Before packing, the driver
checks the private executables against `pack-hashes`. This covers the
host, pinned seed, compiled packager, driver scripts, packager build
script and all of its Oil inputs. If a symlinked
packager uses a different seed, both seeds are covered.
The first successful compilation can populate the helper cache. A helper
hit still requires a fresh snapshot, lock verification in locked mode and
a full compiler check on every changed snapshot. A failed check saves
neither a project entry nor a newly compiled build helper.

For `build --cache-dir`, the driver appends the build context and the
verified or freshly computed helper hashes to the private
[snapshot](../opack/#commands-and-locks) after packaging succeeds. It
hashes that file once for the build key. The empty path at the end of the
snapshot stops unpacking before the suffix. The suffix contains no NULs,
so a truncated snapshot still fails. Check and test keep their separate
key formats. Updating the driver invalidates previous cache keys.

Cached tests verify `opack` and `suite` together against their own
`helpers` file, which also covers the suite sources. A build needs no
suite files. Missing or mismatched helpers trigger a fresh build. Only
self-contained helpers can be reused. Check, lock and uncached commands
build their helpers as usual.

Use a **trusted local directory** outside the project and keep the
toolchain and cache path stable. The driver creates `DIR/oproject-v1`
with mode 0700 and requires that directory to belong to the current
user. Reserve it for cache entries. Concurrent writers may duplicate work
and publish complete entries by atomic rename without lock files. The
driver checks a private copy against a digest covering its key and bytes,
then rebuilds on a checksum mismatch. SHA-256 detects accidental damage.
Anyone who can rewrite entries and digests can supply executable code.
Avoid shared or downloaded caches. Project entries persist without eviction.
Remove `DIR/oproject-v1` between runs to clear them.

### Reuse a focused test runner after an edit

Full and focused tests can both reuse a runner across edits. Use
`--only` and `--cache-dir` together to see both keys in the report.
This example edits a disposable copy of the locked project. The
changed function shares a source file with the selected test.

```bash
set -euo pipefail
oil=bootstrap/tools/oproject/oproject
out=$(mktemp -d)
cp -R bootstrap/examples/project "$out/app"
args=(test "$out/app" --only test_remaining --cache-dir "$out/cache")
"$oil" "${args[@]}"
printf '\nfn unrelated()->bool{true}\n' >> "$out/app/src/main.oil"
"$oil" lock "$out/app" > "$out/app/Oil.lock"
"$oil" "${args[@]}"
"$oil" "${args[@]}"
```

| Invocation | `cache.hit` | `cache.runner.hit` | Work performed after discovery |
| --- | --- | --- | --- |
| First | false | false | Check the whole project, compile the focused runner and execute it |
| After the edit and lock refresh | false | true | Check the whole project and execute the saved runner |
| Same inputs again | true | true | Execute the saved runner |

The two entries are independent. The first holds the full compiler check.
Every changed snapshot must pass that check before the runner lookup,
including edits to unselected functions and the application entry point.
On an unchanged snapshot with a damaged image, `cache.hit` can be true
while `cache.runner.hit` is false and the driver rebuilds the image. Test
locations always come from the current snapshot. The helper saves the
names, locations and runnable flags in a private file during discovery.
The reporter checks the complete result stream against these rows without
parsing the project a second time. These rows last only for this invocation.

For a full suite, every current test is a root of the same dependency
walk. Adding, removing or renaming a test changes the standalone input.
Changes to helpers outside every test's dependencies can skip the runner
build. Full reports keep the original baseline-compatible `cache` object.
Its `hit` field describes the exact snapshot check. The separate runner
lookup is internal for these reports.

For runnable selections, the suite helper keeps the selected declarations,
their dependencies and a generated `main`. Starting from each selected
test, the helper follows every identifier matching a declaration visible
from that file, including forward calls, callback names, nominal types and
references in imported constant expressions. Local names that match
visible declarations can pull in extra code. The helper copies whole
declarations byte for byte. Comments inside retained declarations affect
the key.

If any file declares a `private fn`, the runner keeps each retained
declaration in its original file. The compiler receives the same paths
in resolved order, including empty files when all their declarations
were dropped. This lets a focused run reuse its runner after an edit to
an unrelated helper with the same name in another file. With only shared
declarations the helper can group types before functions in a single file.

`cache.runner.key` covers the exact source bytes and file boundaries
passed to the seed, the ordered `--only` arguments, entry path, manifest
digest, resolved path list, lock policy, compiler checks, host, target,
driver scripts, compiler and both compiled helpers. A hit skips just that
build. The driver checks the cached image's
digest, runs a private copy and validates its output on every invocation.
The compiler still checks libraries with the usual generated test entry.

With a model, a declaration spanning files, no tests, an invalid selected signature
or another mention of the application's `main` identifier, the driver
keeps the whole-project runner and omits `cache.runner`. This preserves
diagnostics such as an unselected caller losing access to `main` when the
test entry requires `stdout`. Omitting `--cache-dir` also keeps the usual
whole-project test build. The helper reserves room for the generated
driver and declaration separators within the 4 MiB source limit. For
applications the driver also keeps the whole project if the checked
image exceeds 8 MiB on Linux or 512 KiB on macOS. The latter also falls
back above 10,000 token slots to leave space for string relocations.
Libraries already include the generated driver in their check.

### Directory creation during edits

When unpacking a snapshot, the driver runs `mkdir -p` only if the
source's parent is missing from the fresh private tree. It still
writes every file in resolved order with its original bytes. A guarded
test unpacks even on a hit because discovery and comparison run every
time. A build hit skips unpacking.

These counts are **source directory `mkdir` processes per unpack** on
Linux x64 with Bash 5.3.20. They exclude workspace and cache creation.

| Locked inputs | At `6166a08f` | With the directory check |
| --- | ---: | ---: |
| [Stock counter](../../examples/project/) | 3 | 2 |
| [Tiles](../../examples/tiles/) | 3 | 1 |
| Counter with an empty file in `vendor/` | 4 | 2 |
| Same four files plus 28 helpers alternating between `src/` and `vendor/stock/` | 32 | 2 |
| Four files at the project root | 0 | 0 |

Three runs per fixture gave identical counts. Each driver had its own
cache. Both used `--must-use --strict-borrows` for builds and guarded
tests on the original inputs, a repeat, a stale lock, a relocked edit,
its repeat and a revert. The entry edit changed the counter output
from 12 to 13 or the tile count from 3 to 2. Cache hits agreed and
reports matched after removing the driver-specific keys. Published
images matched direct seed builds byte for byte and printed the
expected output.
Stale locks and build hits made zero source directory calls in both
drivers. Projects with a different missing parent for every file still
start the same number of processes and pay an extra directory check.
These counts do not measure elapsed time.

The `snapshot_directories` case in [verify.py](verify.py) traces the
four-file example with a temporary `mkdir` wrapper. Its first source
creates `vendor/stock`, the second creates `src`, the third uses
`vendor` and the last returns to `src`. For the larger case, append
`extra0.oil` through `extra27.oil` in alternating directories, starting
in `src/`. File number N contains `fn extraN()->u64{N}` followed by LF.

### Local timings

The [image measurement study](../../../bench/agent/project-edits-tail/)
compares 96 Linux x64 rounds per edit against `3225f800`. Replacing the
waiting shell for the final byte count saved 0.110 ms by paired median
on first cached builds after valid edits (415 wins in 768 pairs, 95%
interval 0.019–0.197 ms). Each individual edit interval included zero.
Clean builds also avoid a shell for the image checksum. They saved
0.316 ms and still beat first cached builds by 4.226 ms.

The [compiler and helper copy study](../../../bench/agent/project-edits-driver/)
compares 96 Linux x64 rounds per edit against `bdf6d0c0`. Combining two
copy commands saved 0.420 ms by paired median on first cached builds
after valid edits. Clean builds still won 754 of 768 pairs, with a
4.506 ms median advantage. Cold builds measured 0.095 ms slower with
the change, with a 95% interval from −0.126 to +0.232 ms.

The [build key comparison](../../../bench/agent/project-edits-next/) pairs
96 Linux x64 rounds per edit against `558679fc`. For eight valid edits
the first cached build saved 0.62–0.80 ms by paired median. Clean builds
still beat those requests by 4.17–4.81 ms. Eight invalid edits reproduced
the direct compiler diagnostics on every request, including repeats.
All cold intervals included zero. Three clean cases measured slower
despite running identical code.

The [earlier locked build comparison](../../../bench/agent/project-edits/) pairs
clean, empty-cache, first-after-edit and repeated builds with the parent
driver. After an imported constant changed in Protocol, the first cached
build took 28.26 ms versus 30.58 ms on the parent. A clean build took
23.79 ms and a warm hit took 15.61 ms with the updated driver. These
are medians of 24 Linux x64 rounds with the same seed. Every accepted
image matched a direct build and ran with the expected output.

#### Test timings

Run `python3 -B bootstrap/tools/oproject/benchmark.py --edits --rounds 15`
to pair a clean command with the first cached request after each edit.
One warmup round populates the cache. Each measured round changes an
unused helper, then the test assertion. The two changes have distinct
snapshots and the script alternates command order between rounds. It
compares the complete reports after removing cache metadata and excludes
the lock refresh from timing.

These median milliseconds are from a shared Linux x64 host pinned to
logical CPU 12. Each fixture has one test. Tiny calls one helper and
leaves one unused. Narrow calls one and leaves 8,191 unused. Wide calls
8,191 and leaves 4,095 unused. Delta is the median of paired cached
minus clean times. Small differences are sensitive to host load.

| Project | Run | Unused edit, clean | Cached | Delta | Assertion edit, clean | Cached | Delta |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Tiny | Full | 11.6 | 15.8 | +4.3 | 11.5 | 16.9 | +5.6 |
| Tiny | Focused | 11.2 | 15.9 | +4.7 | 11.5 | 16.8 | +5.2 |
| Narrow | Full | 47.9 | 46.8 | −0.7 | 47.8 | 48.1 | +0.1 |
| Narrow | Focused | 47.6 | 46.6 | −0.9 | 47.7 | 47.8 | 0.0 |
| Wide | Full | 69.1 | 69.1 | −0.5 | 69.4 | 76.3 | +7.0 |
| Wide | Focused | 68.7 | 68.6 | −0.1 | 69.0 | 75.7 | +6.8 |

In a separate 15-round comparison with the cached driver at
`f308e0c5`, the wide full suite went from 99.9 to 68.9 ms after the
unused edit and from 98.6 to 77.1 ms after the assertion edit. Both
drivers used the same seed and separate continuing caches. The current
clean command also benefits from reading the saved discovery rows.
Fewer compiler invocations did not consistently beat a clean command.

#### Earlier measurements

The following historical Linux x64 measurements predate full-suite runner
and helper reuse. They are median milliseconds for 11 locked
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

Run `python3 bootstrap/tools/oproject/benchmark.py` for a separate
focused-test benchmark. These earlier Linux x64 medians in milliseconds cover
11 rounds after one warmup. Each round changes one unrelated function
and refreshes the lock outside the timed commands. Cold starts with an
empty cache. Edited reuses the preceding round's runner while checking
the changed project. Warm repeats the same snapshot. The script checks
all four suite reports for equality and verifies both hit flags.

| Synthetic application | Cache disabled | Cold | Edited | Warm |
| --- | ---: | ---: | ---: | ---: |
| Tiny, 1 selected helper and 1 unrelated helper | 14.7 | 28.0 | 26.6 | 25.3 |
| Narrow, 1 selected helper and 8,191 unrelated helpers | 88.4 | 87.3 | 86.4 | 72.9 |
| Wide, 8,191 selected helpers and 4,095 unrelated helpers | 137.7 | 149.8 | 132.2 | 105.3 |

Each test calls one balanced tree of helpers. A second tree is unused.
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
file. A test is a shared function whose name starts with `test_`.
An ordinary `fn` or `export fn` qualifies. A `private fn test_*` can be
called from its own file but is never selected, reported or counted in a
baseline. A runnable test takes no arguments, returns `bool` and
declares no effects. Invalid signatures produce failed rows
without calling the functions. False results also leave later tests
enabled. An empty suite fails. Only `test` supports a library without
`main`. For an application the seed checks the original program first.
The driver then substitutes a generated `main` in the temporary copy,
compiles the runner and restores the original. The
application entry point never runs. Eligible [cached tests](#reuse-a-focused-test-runner-after-an-edit)
build the standalone runner instead. Keep the entry declaration in one file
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
reports the first missing name and exits 1 before looking up a project
check or running tests.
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
serve as the next baseline, making those additions required too.

If the saved run used `--must-use` or `--strict-borrows`, repeat each
saved flag or use `--checked`. A `--checked` baseline requires
`--checked` on the guarded run. Omitting a required check stops at stage
`baseline` with status 2, even on a cache hit. You can add checks to
an existing baseline, including a report saved before these flags were
available. The guard cannot detect a weakened test body or verify the
provenance of the saved report.

The [guard](baseline.oil) uses Oil's [JSON reader](../../lib/json/).
On every guarded request, including a cache hit, the suite helper parses
the current snapshot once. It writes the runner sources and private
`.rows` file, then compares the same in-memory declarations with the
baseline. The reporter reads those rows after execution. Neither the rows
nor the comparison persist across requests. The guard accepts one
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

Requests with any safety flag include a `checks` object. For example,
a successful run with both flags includes
`"checks":{"mustUse":true,"strictBorrows":true,"verified":true}`.
With `--checked`, the first two booleans are true and the object includes
`"checked":true`. Only that mode adds the field. `verified` becomes
true after a successful check, publication of a build or preparation of
the test executable, respectively. This includes reuse from matching
cache entries. A failed baseline, rejected project or failed runner build
leaves it false. A failing or timed-out test can still have `verified`
set to true. Use the outer `ok` for the command outcome and `cache.hit`
and `cache.runner.hit` to identify reused work. Unflagged reports retain
their original shape.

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
execution, cache separation and rejection of partial baselines. A temporary
seed wrapper records checks, helper builds, runner builds and executions across edits.
Full-suite cases compare cached and clean reports and application bytes
after body, signature, imported constant, test membership and policy
changes. They also exercise damaged helpers and helper source changes.
Build cases reconstruct the key from the original inputs, trace packager
reuse, check emitted bytes and stdout across a transitive constant change
and a test rename, and verify repeated compiler rejection with empty and
populated caches. They also cover truncated snapshots, missing or damaged
helpers and a packager built by a separate seed.
A three-package project compares clean, newly checked and warm runs
after swapping a helper's parameters, redirecting a transitive call,
reordering or repeating imports and adding a shared dependency. It checks
test identities, order, locations and outcomes in both full and focused
runs, and traces which edits require a new runner on each available host.
Locked multi-file cases check same-named private callbacks and generic
helpers, private test exclusion, cross-file rejection, dependency
membership, path restrictions and cache invalidation when a declaration
moves between files. They run on each available host or emulator.
Other cases cover transitive and callback changes, independent repair of
both cache entries, concurrent runner publication and fresh locations.
Baseline cases cover lost, renamed, moved, skipped and added tests,
invalid reports and a runner that records whether it started. They trace
one discovery call per guarded request and one results call after a
completed run, including on a cache hit.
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

The compiler mode tests trace actual compiler arguments, compare fresh
reports with cold and warm cache runs, and exercise rejected edits in a
dependency, diagnostic retries, missing compiler support and baseline
downgrades. With QEMU the local Bash driver also selects the second CPU
in a temporary toolchain. The second seed, packager, suite helper and test
programs run under emulation. Small launch scripts handle foreign ELF
execution for helpers and cached runners. Published build images are
compared directly with ordinary seed output for each target.
