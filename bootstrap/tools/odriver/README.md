# odriver

Run a locked, vendored [Oil.pack project](../opack/) offline on Linux x64
or ARM64. Install one freestanding executable. The project supplies
`Oil.pack`, `Oil.lock` and the declared sources. At use time the driver
needs only Linux. It runs no build scripts and uses no external compiler,
shell, language runtime, network, registry or cache.

## Build and try it

Run from the checkout root on either Linux host. Building the tool uses
Bash, Python 3, standard file utilities and the matching Linux seed.
Choose a new output path. The optional second argument to
[build.sh](build.sh) selects `linux-x64` or `linux-arm64`. The installed
driver builds for its own CPU.

```bash
set -eu
out=$(mktemp -d)
bootstrap/tools/odriver/build.sh "$out/odriver"
project=bootstrap/examples/project
"$out/odriver" check "$project"
"$out/odriver" test "$project"
"$out/odriver" build "$project" -o "$out/counter"
"$out/counter"
"$out/odriver" format "$project" src/main.oil > "$out/main.oil"
"$out/odriver" doc "$project" > "$out/API.md"
```

The [counter](../../examples/project/) has three passing tests. The built
application prints `Remaining stock: 12`. The same commands work if the
executable and project are copied away from the checkout.

## Commands

Supply the project directory explicitly, using `.` for the current
directory. Output paths are relative to the caller. The driver never
edits a project file in place.

| Command | Result |
| --- | --- |
| `odriver check DIR` | Print the Linux compiler's `oil.check.v1` JSON with `--json --all --must-use --strict-borrows` and project-relative paths. |
| `odriver build DIR -o NEW` | Check with `--must-use --strict-borrows`, then create a native ELF at a fresh path. |
| `odriver test DIR` | Check with the same safety flags, then run pure, non-private `fn test_*() -> bool` functions in a generated entry point. |
| `odriver test DIR -o NEW` | Create a freestanding test executable at a fresh path. Run it on the target to get the report and status. |
| `odriver format DIR` | Print all [ofmt](../ofmt/) outputs in resolved order, each preceded by a `// PATH` line. |
| `odriver format DIR SOURCE` | Print only the formatted text for that exact declared project-relative path, with LF endings and soft width 96. |
| `odriver doc DIR` | Print [odoc](../odoc/) Markdown with `--all`, including private declarations, comments and source locations. |
| `odriver lock DIR` | Print a candidate SHA-256 lock using [opack](../opack/)'s format. This is the only command that ignores the existing lock. |

Send formatting and lock output to new files. Redirecting stdout onto
an input can truncate it before the driver starts. Review a candidate
lock before replacing the committed file. For example, after an
intentional change, run `odriver lock . > Oil.lock.new` in the project
directory and compare it with `Oil.lock`.

Each locked command checks the exact manifest and ordered source hashes,
including entry names, separators and the final newline. A stale input
such as a changed vendor file reports
`odriver: package stock: Oil.lock mismatch: vendor/stock/order.oil`
on stderr. A leading `use extra;` must resolve to a declared sibling,
even if an unlisted file exists on disk. The resolver ignores unrelated
files. It rejects symlinks below the supplied directory. Use a trusted
lock and a stable tree because metadata checks and reads are separate
operations. Lock and input failures precede all output.

## Tests and status

The driver checks all declarations, including any application main. A
test-only library can omit main. An empty suite or an invalid test
signature fails before execution. Discovery skips private helpers, even
when a file-local name starts with `test_`. The test entry runs all tests
in compiler registration order. A completed run prints one line like

```json
{"schema":"oil.driver.tests.v1","tests":[{"name":"test_total","ok":true}],"passed":1,"failed":0,"ok":true}
```

Success exits 0. One or more false results exit 1. Usage errors, rejected
inputs, compiler diagnostics and I/O failures exit 2. Run trusted tests.
The driver provides no timeout or process isolation.

Direct execution uses Linux `memfd_create` and `execveat` to replace the
driver with the checked suite. Systems that prohibit anonymous execution
and user-mode emulators without host kernel support for the target ELF
can use the explicit runner. For example, with a Linux ARM64 driver on
an x64 host and QEMU installed, run

```bash
bootstrap/tools/odriver/build.sh "$out/odriver-arm64" linux-arm64
qemu-aarch64 "$out/odriver-arm64" test "$project" -o "$out/suite-arm64"
qemu-aarch64 "$out/suite-arm64"
```

## Implementation and limits

[prepare.py](prepare.py) groups trusted sources into separate Oil files
with private helpers. Only the temporary builder registers the Linux
[launch operation](launcher.oil). The compiler in the installed driver
has the standard project builtins and no filesystem import loader.

[pack.oil](pack.oil) stages the verified bytes in dependency order.
The driver clears opack's used scratch before transferring the snapshot
and keeps paths in unused import table space. The compiler and indexer
copy those bytes before reusing the staging area. Each file retains its
own lexical boundaries. Imports disappear only from the compiler token
stream. Private names in different files remain distinct. Keep
declarations complete within each file.

The [opack bounds](../opack/) apply, including 1,024 files, 3 MiB per source
and 4 MiB combined. Formatting allows 2 MiB each for one input and its
output. Documentation allows 2 MiB combined and 524,288 tokens. Both
tools check their own syntax and bounds independently of compilation.
The generated test entry shares the compiler's 29,998-byte model driver
scratch and token budget. Very large suites or long test names can
exceed it. This Linux implementation has no macOS or Windows launcher.

## Verify

Run `bootstrap/tools/odriver/verify.sh` from the checkout root. Set
`QEMU_AARCH64` on Linux x64 or `QEMU_X86_64` on ARM64 to exercise the
other CPU. The verifier builds both ELFs and runs with an empty PATH.
It compares reports and application bytes with the strict seed, formatting
with ofmt and documentation with odoc. It runs the counter and
[tiles](../../examples/tiles/), checks private names, passing and failing
suites, undeclared imports and lock errors, and builds a 4 MiB project.
Only native runs exercise the in-memory launcher. Both targets execute
the emitted suites when an emulator is configured.
