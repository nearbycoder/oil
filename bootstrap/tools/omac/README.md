# omac

Build and run locked Oil projects offline on Apple silicon. The installed
`omac` executable contains the [Mac compiler](../../targets/macos/),
[opack](../opack/) resolver, starters and a test generator. It emits
ad hoc signed ARM64 Mach-O files and relocatable objects. You can copy
the driver away from the checkout. Freestanding projects need no separate
compiler, SDK, shell, network or cache.

## Start a native Mac app

The [Mac app guide](../../../docs/mac-apps.md) covers both the 0.4.2
download and source builds. The older 0.4.1 driver supports `cli` and `peek`.
On Apple silicon with Command Line Tools, run from the checkout root
in a native shell with a fresh `Focus` path.

```sh
export PATH="$PWD/bootstrap/tools/omac:$PATH"
export OMAC_REVISION="$(git rev-parse HEAD)"
omac doctor
omac new Focus --template mac-app --menu-bar --crude
omac dev Focus --checked
```

Press Space to start. Command-Q exits. Omit either optional flag for
a simpler window. The starter's [portable model](mac-app/src/timer.oil)
is shared by two locked targets. Use `omac test Focus --checked` for the
model and `omac check Focus --appkit --checked` for the UI. Only the SDK
commands require macOS developer tools and system Python 3.9+.

## Start a project on a Mac

From the checkout root in a native Apple silicon shell, verify the seeds
and build the driver. Building it once requires Bash, Python 3.8+ and
ordinary file utilities. Use a new output path.

```sh
set -eu
(cd bootstrap && shasum -a 256 -c SHA256SUMS)
out=$(mktemp -d)
bootstrap/tools/omac/build.sh "$out/omac"
codesign --verify --strict "$out/omac"
"$out/omac" new "$out/hello" --template cli
"$out/omac" check "$out/hello" --checked
"$out/omac" test "$out/hello" --checked
"$out/omac" run "$out/hello" -- Ada
"$out/omac" build "$out/hello" --checked -o "$out/greet"
"$out/greet"
```

The starter has two tests. The run prints `Hello, Ada!` and the saved
program prints `Hello, world!`. The project contains `Oil.pack`,
`src/main.oil` and `Oil.lock`. Creation requires a fresh directory under
an existing, trusted parent. A failed write can leave a partial project.

## Commands

Use an explicit directory, including `.` for the current one. Output
paths are relative to the caller. The target is always `macos-arm64`.

| Command | Behavior |
| --- | --- |
| `omac new DIR --template NAME` | Create `cli`, `peek` or `mac-app` in a fresh directory. Only `mac-app` accepts `--menu-bar` and `--crude`. |
| `omac lock DIR [--appkit]` | Print a candidate SHA-256 lock, ignoring the old lock. |
| `omac check DIR [--appkit] [--checked]` | Print the Mac compiler's `oil.check.v1` JSON with `--json --all` and project-relative source paths. |
| `omac object DIR [--appkit] [--checked] -o NEW.o` | Write a relocatable ARM64 Mach-O object for Apple's linker. |
| `omac api --appkit` | Print the supported Oil signatures and event numbers as JSON. |
| `omac runtime --appkit` | Print the matching Objective-C host for a manual link. |
| `omac doctor` | Check Apple silicon and the SDK, test a new model and link the window. |
| `omac dev DIR --checked` | Run tests, build a checked app and launch it. |
| `omac profile DIR --press ID` | Measure a hidden window before and after activating a button. |
| `omac bundle DIR --release [--dmg]` | Test and package a local app, optionally with a disk image. See the [distribution options](../../../docs/mac-apps.md#distribution). |
| `omac build DIR [--checked] -o NEW` | Write a new signed application. |
| `omac run DIR [--checked] [-- ARGS...]` | Build and launch the application on Apple silicon. |
| `omac test DIR [--checked]` | Build and run the test suite on Apple silicon. |
| `omac test DIR [--checked] -o NEW` | Write a signed, freestanding test runner for later execution. |

The compiler verifies the manifest and every source against
`Oil.lock`. With `--appkit` it reads `App.pack` and `App.lock` instead.
Direct compilation enables `--must-use --strict-borrows`. Add
[`--checked`](../../tests/helper-lifetimes/) after the directory to reject
tracked writes when the compiler cannot prove they miss a live loan.
The SDK commands always use `--checked` and verify both targets.

Edit the project in a trusted, stable directory. To update the lock,
write a fresh candidate and review the diff before replacing anything.

```sh
"$out/omac" lock "$out/hello" > "$out/candidate.lock"
diff -u "$out/hello/Oil.lock" "$out/candidate.lock" || test "$?" -eq 1
```

After accepting the changed inputs, replace the lock and rerun the suite.

```sh
mv "$out/candidate.lock" "$out/hello/Oil.lock"
"$out/omac" test "$out/hello" --checked
```

Use [oproject](../oproject/) for unlocked checks while editing, test
baselines, selected tests, timeouts or caching.

## Read files and stdin in one project

The locked [Peek example](peek/) reports the first byte of each file.
Each `-` reads the next byte of the original stdin stream. On Apple
silicon, use the driver built above to create a copy.

```sh
project="$out/peek"
"$out/omac" new "$project" --template peek
"$out/omac" test "$project" --checked
printf 'BC' | "$out/omac" run "$project" --checked -- - "$project/Oil.pack" -
```

Expect two passing tests and byte values 66, 114 and 67. The
[input module](peek/src/input.oil) uses a generic enum to distinguish a
zero byte from EOF. Its `on_exit` call restores stdin after a read or a
failed open. The [CLI](peek/src/main.oil) interpolates the path and byte
into each line, continues after a missing file and exits 1 if any input
failed.

## Cross-build on Linux

The same build script creates the Apple silicon driver on Linux x64 or
ARM64. With `--cross` it creates a Linux executable that creates and
checks locked projects and writes Mac programs and test runners. The two drivers
produce identical signed bytes for the same checked project.

```sh
set -eu
(cd bootstrap && sha256sum -c SHA256SUMS)
out=$(mktemp -d)
bootstrap/tools/omac/build.sh "$out/omac"
bootstrap/tools/omac/build.sh --cross "$out/omac-cross"
project=bootstrap/examples/project
"$out/omac-cross" lock "$project" > "$out/candidate.lock"
cmp "$out/candidate.lock" "$project/Oil.lock"
"$out/omac-cross" check "$project" --checked
"$out/omac-cross" build "$project" --checked -o "$out/counter"
"$out/omac-cross" test "$project" --checked -o "$out/tests"
sha256sum "$out/omac" "$out/counter" "$out/tests"
```

Transfer the three Mach-O files to a trusted Apple silicon Mac. Verify
the digests and executable permissions there. The counter prints
`Remaining stock: 12` and the runner reports three passes. The Linux
driver can create all starters with `new`, check the AppKit target and
emit the same object and runtime. Direct `run` and `test` without `-o`
require Apple silicon. Link AppKit on the Mac.

## Packages, tests and process status

The [opack format](../opack/#project-format) defines package order,
dependencies and sibling imports. The driver hashes the original bytes,
including comments, import directives, line endings and the manifest.
Every import must resolve to a declared file. Symlinks below the supplied
directory are rejected. Metadata checks and reads are separate operations.
Use trusted sources and keep concurrent writers out of the project.

The compiler reads one verified snapshot in dependency order. It retains
each file's boundaries and private functions. The [tiles example](../../examples/tiles/)
uses two different private functions named `edge`. Both remain local.
A test suite runs all non-private, pure `fn test_*() -> bool` functions.
The compiler checks the entire project, including any application main.
Test-only libraries may omit main. An empty suite or invalid signature
fails before execution. One false test does not stop subsequent tests.

A completed run prints a single JSON report.

```json
{"schema":"oil.driver.tests.v1","tests":[{"name":"test_one","ok":true}],"passed":1,"failed":0,"ok":true}
```

Success exits 0. Failed tests exit 1. Usage, package, compilation and
launch errors exit 2. Package and usage errors go to stderr. Compiler
diagnostics go to stdout as JSON. A launched application receives the
caller's working directory, environment and standard streams. Only
arguments following `--` are visible through `argc` and `arg`. Its exit
status is forwarded. Signal termination reports 128 plus the signal.

Run trusted code. There is no timeout or sandbox. Direct launches need a
writable, executable temporary directory. The driver creates a private
directory under `TMPDIR` (default `/tmp`), writes the same signed program
as `-o`, and removes it after waiting for the child. Interruption can
leave temporary files. The [temporary builder](launcher.oil) adds
directory operations and Darwin's [spawn and wait system calls](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/syscalls.master)
only to the driver. Projects keep the standard [Darwin runtime](../../targets/macos/#source-subset).
The raw system call interface can change across OS versions.

The [opack bounds](../opack/) include 1,024 files, 3 MiB per source and
4 MiB total with separators. The generated test entry shares the
compiler's token budget and uses at most 29,998 bytes of reserved source
space. The signed program has the Mac compiler's usual 1 MiB limit for
header, instructions and constant data. Models are unavailable on macOS.

## Verify

Run `bootstrap/tools/omac/verify.sh` from the checkout root. On a Mac,
the verifier checks signatures with `codesign` and runs the native driver,
applications and test suites. The [full Mac verification](../../targets/macos/#verification)
includes this workflow and stages its sources in the portable test bundle.
Set `OMAC_TEST_UI=1` and `OMAC_TEST_PACKAGE=1` in a graphical Mac session
for native controls and disk image checks. See the [test matrix](../../../docs/mac-apps.md#verification)
for the optional disposable Sparkle upgrade.

On Linux the verifier compares signed files with the Darwin cross-compiler.
On x64, set `QEMU_AARCH64` to an absolute qemu-aarch64 path to also run
the ARM64 checks. They rebuild the driver with the Mac seed, compare every
byte, launch compiled apps and tests, and exercise failed launches. The
[adapter](adapter.py) translates the process operations to Linux and
executes the signed child's instructions through the Darwin test harness.
Only native verification checks the actual macOS loader and system calls.

To try a trusted Mac build from Linux, use the same adapter with a
finite command. It captures the output until the program exits.

```sh
python3 -IB bootstrap/tools/omac/adapter.py "$out/omac" check bootstrap/tools/omac/peek --checked
python3 -IB bootstrap/tools/omac/adapter.py "$out/omac" test bootstrap/tools/omac/peek --checked
printf 'AB' | python3 -IB bootstrap/tools/omac/adapter.py "$out/omac" run bootstrap/tools/omac/peek --checked -- - bootstrap/tools/omac/peek/Oil.pack -
```
