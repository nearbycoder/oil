# odriver

Create, check, test and run a vendored [Oil.pack project](../opack/)
offline on Linux x64 or ARM64. Install one freestanding executable. It
needs no external compiler, shell, language runtime, network, registry or
cache. A running app can use the resources declared by its own effects.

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
"$out/odriver" new "$out/hello" --template cli
"$out/odriver" check "$out/hello" --checked
"$out/odriver" test "$out/hello"
"$out/odriver" run "$out/hello" -- Ada
"$out/odriver" build "$out/hello" -o "$out/greet"
"$out/greet"
```

The CLI has two passing tests. It prints `Hello, Ada!` with the argument
and `Hello, world!` without one. The same commands work if you copy just
the driver away from the checkout.

## Templates

Use a **new directory** under an existing, trusted parent. The driver
creates the directory with mode 0700, subject to umask, and refuses
existing paths, including symlinks. It writes `Oil.pack`, `src/main.oil`,
any vendored sources and license, and finally a matching `Oil.lock`.
The directory argument is limited to 4,064 bytes. An interruption or
write failure can leave a partial directory. Inspect it and retry with
a fresh path.

| Template | What to try |
| --- | --- |
| [cli](templates/cli.oil) | Supply an optional name after `--`. Edit the greeting and tests in `src/main.oil`. |
| [api](templates/api.oil) | Run and open the printed `http://127.0.0.1:PORT/health` URL. GET returns `{"ok":true}`. HEAD omits the body. The server handles one request per connection on a kernel-assigned IPv4 loopback port. Ctrl-C stops it. |
| [desktop](templates/desktop.oil) | Run on a local 24-bit X11 or Xwayland display with `DISPLAY=:N`. Click or press Space to advance the counter and Q to quit. Pass `-- --preview` to render one 360 × 228 binary PPM frame without a display. |

```bash
"$out/odriver" new "$out/ui" --template desktop
"$out/odriver" run "$out/ui" -- --preview > "$out/counter.ppm"
"$out/odriver" new "$out/service" --template api
"$out/odriver" dev "$out/service" --checked
```

The API includes [Oil's HTTP library](../../lib/http/) and its MIT
license. It accepts up to 16 fields and 4,096 bytes of metadata. Use
it with trusted local clients. A slow client can hold the single
connection open. There is no authentication or TLS.

The desktop app includes Crude's [surface, text and X11 modules](templates/crude/)
and [MIT license](templates/crude/LICENSE), vendored without changes from
[Crude 86bfe459](https://github.com/nearbycoder/crude/tree/86bfe459d29524b936d1e89183e8d5fc1273478c).
No separate checkout is needed. For displays that require authentication,
follow Crude's Linux window instructions and pass `-- --cookie` to
`odriver run`. The app reads a 32-digit hex cookie from stdin on startup.
Keep the applicable `vendor/LICENSE` with distributed copies.

## Commands

Supply the project directory explicitly, using `.` for the current
directory. Output paths are relative to the caller. The driver never
edits a project file in place.

| Command | Result |
| --- | --- |
| `odriver new DIR --template NAME` | Create a locked `cli`, `api` or `desktop` project. |
| `odriver check DIR [--checked]` | Print the Linux compiler's `oil.check.v1` JSON with `--json --all` and project-relative paths. |
| `odriver build DIR [--checked] -o NEW` | Check the project and create a native ELF at a fresh path. |
| `odriver run DIR [--checked] [-- ARGS...]` | Check, build in memory and replace the driver with the application. |
| `odriver dev DIR [--checked] [-- ARGS...]` | Watch for edits, build, test and restart the application on success. |
| `odriver test DIR [--checked]` | Check and run pure, non-private `fn test_*() -> bool` functions in a generated entry point. |
| `odriver test DIR [--checked] -o NEW` | Create a freestanding test executable at a fresh path. Run it on the target to get the report and status. |
| `odriver format DIR` | Print all [ofmt](../ofmt/) outputs in resolved order, each preceded by a `// PATH` line. |
| `odriver format DIR SOURCE` | Print only the formatted text for that exact declared project-relative path, with LF endings and soft width 96. |
| `odriver doc DIR` | Print [odoc](../odoc/) Markdown with `--all`, including private declarations, comments and source locations. |
| `odriver lock DIR` | Print a candidate SHA-256 lock using [opack](../opack/)'s format. This command ignores the existing lock. |

All compilation defaults to `--must-use --strict-borrows`. Add
[`--checked`](../../tests/helper-lifetimes/) directly after DIR to also
reject tracked writes the compiler cannot prove disjoint from a live
loan. This applies to both the app and test entry during development.
Applications inherit the caller's working directory, standard streams
and environment. Only arguments after `--` reach the app.

## Develop and update a lock

Start `odriver dev DIR` with a trusted, up-to-date lock and at least one
test. The supervisor verifies the full lock at startup. Then it polls
the manifest, lock and declared sources roughly every 100 ms. Edit the
**root package's declared sources** while it runs. Each change starts
a fresh worker. A newer save cancels an unfinished worker. The compiler
and test runner use the same snapshot. The previous application keeps
running if checking, building or testing fails. After a passing suite
the supervisor stops the previous process and launches the new image.
It waits for the next edit after an application exits. It cannot restore
runtime state or roll back a failure that occurs after launch.

Test reports, compiler diagnostics and application output share stdout.
Watch status and package errors go to stderr. Ctrl-C stops and reaps
the worker and app, and exits 130. The supervisor also handles HUP,
QUIT and TERM, exiting with 128 plus the signal number. It uses SIGKILL
for child shutdown, including restarts. Avoid relying on exit handlers
to save state. No executable files or cache entries are written by dev.

The starting manifest, lock and dependency hashes stay pinned throughout
the session. Changing one rejects the candidate. Stop dev before changing
dependencies, adding files or replacing the lock. After editing, generate
a candidate in a **new** file, review its diff, then replace the old lock
and rerun the locked tests. Redirecting stdout onto an input can truncate
it before the driver starts.

```bash
cd "$out/service"
"$out/odriver" lock . > "$out/candidate.lock"
diff -u Oil.lock "$out/candidate.lock" || test "$?" -eq 1
```

After reviewing and accepting the changes, run

```bash
mv "$out/candidate.lock" Oil.lock
"$out/odriver" test . --checked
```

Each locked command checks the exact manifest and ordered source hashes,
including entry names, separators and the final newline. A stale input
such as a changed vendor file reports
`odriver: package stock: Oil.lock mismatch: vendor/stock/order.oil`
on stderr. A leading `use extra;` must resolve to a declared sibling,
even if an unlisted file exists on disk. The resolver ignores unrelated
files. It rejects symlinks below the supplied directory. Use a trusted
tree because metadata checks and reads are separate operations. Save
files atomically where possible. Polling can miss transient edits or
changes that leave file metadata identical.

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
inputs, compiler diagnostics and I/O failures exit 2. Once launched,
`run` returns the application's own status. Run trusted tests and apps.
The driver provides no test timeout or sandbox.

Direct execution uses Linux `memfd_create` and `execveat`. Systems that
prohibit anonymous execution and user-mode emulators without host kernel
support for the target ELF can use `build` and `test -o`. For example,
with a Linux ARM64 driver on an x64 host and QEMU installed, run

```bash
project=bootstrap/examples/project
bootstrap/tools/odriver/build.sh "$out/odriver-arm64" linux-arm64
qemu-aarch64 "$out/odriver-arm64" test "$project" -o "$out/suite-arm64"
qemu-aarch64 "$out/suite-arm64"
```

## Implementation and limits

[prepare.py](prepare.py) groups trusted sources into separate Oil files
with private helpers and embeds the templates and locks. Only the
temporary builder registers the [Linux driver operations](launcher.oil).
The compiler in the installed driver has the standard project builtins
and no filesystem import loader.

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
with ofmt and documentation with odoc. Both targets exercise template
creation, checked diagnostics, built applications, loopback HTTP and
headless desktop pixels. Both test a checked refusal and shutdown in
dev. Only native runs exercise in-memory execution, live restarts,
recovery from failed edits and SIGTERM during a hanging test.
The verifier also runs the counter and [tiles](../../examples/tiles/),
checks private names, passing and failing suites, undeclared imports
and lock errors, and builds a 4 MiB project.
