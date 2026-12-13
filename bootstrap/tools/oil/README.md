# One Oil command for Linux

From a Linux x64 or ARM64 checkout, [oil](oil) creates projects, runs
checked builds, installs pinned local dependencies and makes a runnable
`.tar.gz`. Use Python 3.8+, Bash, standard file utilities and an executable
temporary filesystem. The application itself is a freestanding Oil ELF.

## Create and ship a CLI

Run in Bash from the repository root. Keep the Git revision with the
compiler hashes, target and flags from `info`.

```bash
set -eu
oil="$PWD/bootstrap/tools/oil/oil"
work=$(mktemp -d)
git rev-parse HEAD
"$oil" info
"$oil" new "$work/hello" --template cli
"$oil" check "$work/hello"
"$oil" test "$work/hello"
"$oil" run "$work/hello" -- Ada
"$oil" package "$work/hello" -o "$work/hello.tar.gz" --smoke -- Ada
mkdir "$work/unpacked"
tar -xzf "$work/hello.tar.gz" -C "$work/unpacked"
"$work/unpacked/bin/app" Ada
```

Expect two passing tests. Both runs print `Hello, Ada!`. The executable
is named for the root package in `Oil.pack`. All three templates use
`app`. Try `--template api` for a loopback HTTP health endpoint, or
`--template desktop` for a Crude X11 counter. Pass `-- --preview` to the
desktop app to write one binary PPM frame without a display.

## Develop

Each invocation verifies the host seed against
[SHA256SUMS](../../SHA256SUMS). Project commands build [odriver](../odriver/)
or [opack](../opack/) in a fresh temporary directory. No persistent tool
installation, package cache or network access is required. The Linux
compiler and project driver apply [`--checked`](../../tests/helper-lifetimes/)
to application code and tests. Explicit `--checked` is accepted too.

| Command | Result |
| --- | --- |
| `oil info` | JSON with host target, flags and SHA-256 of the seed and compiler source |
| `oil new DIR [--template cli\|api\|desktop]` | New locked project, defaulting to CLI |
| `oil check [DIR]` | Compiler JSON with `--json --all` |
| `oil build [DIR] -o NEW [--target TARGET]` | Native or cross-compiled ELF |
| `oil run [DIR] [-- ARGS...]` | Start the app and return its status |
| `oil test [DIR] [-o NEW]` | Run the suite or create a test executable |
| `oil dev [DIR] [-- ARGS...]` | Test changes to root sources and restart on success |
| `oil format [DIR [SOURCE]]` | Print formatted text for all files or one declared relative path |
| `oil doc [DIR]` | Print Markdown for the project |
| `oil graph [DIR]` | Verified dependency and import graph as JSON |
| `oil lock [DIR]` | Print a candidate lock to stdout |

Optional directories default to `.`. The project commands use the exact
manifest and source hashes in `Oil.lock`. After intentional edits, stop
`dev`, redirect `oil lock DIR` to a fresh file, review the difference,
replace the lock and run `oil test DIR`. For a standalone program, supply
one or more ordered source paths to `check`, `build` or `run` in place of
a directory. That form uses the seed directly and skips project locks.

## Distribute

`oil package DIR -o NEW.tar.gz [--target TARGET] [--smoke [-- ARGS...]]`
stages the declared files, rechecks their locked graph, builds and runs the
target's full test suite, then builds the app from the same snapshot. A
passing, nonempty suite is required. Add `--smoke` for a short-lived command
that must exit zero with the supplied arguments. It runs in an empty
directory with stdin and stdout connected to `/dev/null`. Omit this option
for servers and interactive apps. Package, publish and add limit each test
run and each smoke run to 30 seconds. Only use trusted inputs.

The default target is the host. `build` cross-compiles directly. To
`package` for the other Linux CPU, set `QEMU_AARCH64` for `linux-arm64` or
`QEMU_X86_64` for `linux-x64` to the user-mode emulator executable. This
runs the target driver and tests under emulation.

An `oil.package.receipt.v1` JSON line gives the archive hash, size, target,
entry point and passed count. Compare the SHA-256 with a trusted receipt
before extraction. The archive contains

- `bin/ROOT`, the executable, and `tests.json`, the target suite's report.
- `Oil.lock` for provenance and regular `LICENSE` files alongside declared
  sources or in their parent directories up through the project root.
- `manifest.json` (`oil.package.v1`) with the compiler, driver and seed
  hashes, target, flags, smoke status, and sizes and hashes of every
  other file.

The archive excludes source text and unrelated files. Supply any extra
app resources and required notices separately. Sorted entries and fixed
metadata make builds repeatable for identical inputs and tools. The
output parent must support hard links. Publication leaves existing paths
untouched.

## Install an exact local dependency

Use a trusted, local directory as an offline registry. This example adds
a small tested library to the CLI above.

```bash
mkdir "$work/math"
printf 'root math\npackage math\n  source double.oil\n' > "$work/math/Oil.pack"
cat > "$work/math/double.oil" <<'OIL'
fn double(n: u64) -> u64 { wrap_add(n, n) }
fn test_double() -> bool { double(21) == 42 }
OIL
"$oil" lock "$work/math" > "$work/math/Oil.lock"
"$oil" publish "$work/math" --registry "$work/store" --version 1.0.0 > "$work/release.json"
pin=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["sha256"])' < "$work/release.json")
"$oil" add "$work/hello" math@1.0.0 --registry "$work/store" --sha256 "$pin"
"$oil" graph "$work/hello"
"$oil" test "$work/hello"
```

`publish` accepts one locked package with tests, no dependencies and no
`main`. The name must start with a letter, digit or underscore and follow
the [package grammar](../opack/). Use three decimal version components,
each up to nine digits with no leading zeros. Successful publication
creates `STORE/NAME/X.Y.Z` once. Save the returned `oil.publish.v1`
receipt. Its SHA-256 binds the release name, exact lock and licenses.

`add` checks the release and digest, stages the combined project and runs
the checked suite before changing the application. It installs under a
fresh `vendor/NAME/`, adds a dependency and version pin to `Oil.pack`,
and replaces `Oil.lock` last. Review and commit all three together.
Subsequent builds work without the registry. The ordinary lock covers
the manifest and sources. License files are checked at installation and
hashed again in the distribution manifest.

Use a stable local tree with a single writer. Installation involves
separate renames. After an interruption, compare with version control
and restore the previous manifest, lock and vendor tree together. Existing
packages or versions must be changed explicitly. There is no automatic
upgrade, version solving, or download.

## Verify

Run `bootstrap/tools/oil/verify.sh` from the checkout root. Set the other
CPU's QEMU variable to exercise both targets. The verifier works in fresh
directories, compares executables with direct checked seed builds, runs
the packaged CLI, HTTP server and headless desktop preview, and checks
archive reproducibility. Native checks include dev shutdown, dependency
installation, digest and lock mismatches, rejected code, failed tests and
a failing smoke command.
