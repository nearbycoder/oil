# Self-hosting Oil on Apple silicon

The [macOS seed](../../seeds/oil-macos-arm64) builds programs and its own
compiler directly on Apple silicon. Oil emits ARM64 instructions, Mach-O
load commands, symbols, SHA-256 hashes and an embedded ad hoc signature.
Building an executable requires no SDK, external linker or signing tool.
The same sources also build a cross-compiler on Linux x64 or ARM64.

## Native Mac apps

For a resizable window, menu bar popover, floating panel or Crude view,
follow [Build a native Mac app](../../../docs/mac-apps.md). The development
version of [omac](../../tools/omac/) adds a separate
[object writer](object.oil) and [typed AppKit interface](appkit/).
Linux x64, Linux ARM64 and Apple silicon can emit a relocatable
`MH_OBJECT`. Link AppKit with the macOS SDK on Apple silicon. Freestanding
executables still use the existing signed Mach-O backend. The published
0.4.1 seed and driver retain their original command sets.

## Start a locked project

The [omac project driver](../../tools/omac/) combines this compiler with
Oil's offline package resolver and test generator in one executable.
From the checkout root on Apple silicon, use Bash and Python 3.8+ for
the initial build.

```sh
set -eu
(cd bootstrap && shasum -a 256 -c SHA256SUMS)
out=$(mktemp -d)
bootstrap/tools/omac/build.sh "$out/omac"
"$out/omac" new "$out/hello" --template cli
"$out/omac" check "$out/hello" --checked
"$out/omac" test "$out/hello" --checked
"$out/omac" run "$out/hello" -- Ada
"$out/omac" build "$out/hello" --checked -o "$out/greet"
```

Expect two passing tests and `Hello, Ada!`. The installed driver works
without the checkout. It verifies `Oil.lock` and keeps private functions
local to their files. See [cross-building on Linux](../../tools/omac/#cross-build-on-linux)
for signed applications and test runners. The [Peek project](../../tools/omac/peek/)
uses generic enums, interpolated output and `on_exit` to read files
while preserving the caller's input stream.

## Build a sample

From the repository root on an Apple silicon Mac, verify the checked-in
hashes and compile a program into a fresh directory.

```sh
(cd bootstrap && shasum -a 256 -c SHA256SUMS)
tmp=$(mktemp -d)
bootstrap/seeds/oil-macos-arm64 build bootstrap/targets/macos/hello.oil -o "$tmp/hello"
"$tmp/hello"
```

To rebuild the compiler from Oil source on macOS or Linux, run these
commands from the repository root. The output programs target macOS.

```sh
cd bootstrap/targets/macos
tmp=$(mktemp -d)
build="$tmp/compiler"
./rebuild.sh "$build"
cmp "$build/oil-macos" ../../seeds/oil-macos-arm64
compiler="$build/oil-macos"
if [ -x "$build/oil-cross" ]; then compiler="$build/oil-cross"; fi
"$compiler" hello.oil -o "$build/hello"
"$compiler" args.oil -o "$build/args"
"$compiler" ../../tests/input/environment.oil -o "$build/environment"
"$compiler" ../../tests/targets/pixels.oil -o "$build/pixels"
"$compiler" ../../tests/capture/main.oil -o "$build/capture"
"$compiler" ../../../examples/modules/main.oil -o "$build/modules"
"$compiler" mirror.oil -o "$build/mirror"
"$compiler" stream.oil -o "$build/stream"
"$compiler" packed-stream.oil -o "$build/packed-stream"
"$compiler" check --json --detail counts.oil wc.oil
"$compiler" build wc.oil counts.oil -o "$build/wc"
```

[The preparation step](prepare.oil) selects complete declarations from
the trusted [bootstrap source](../../oil.oil). This shares the lexer,
type and effect checker, diagnostics, and ARM64 expression and control
flow emitter. [The target driver](macho.oil) adds position-independent
literals, Darwin I/O, an executable container and signing. Both Linux
seeds produce the same Mach-O bytes for a given input. The compiler
refuses to replace existing files.

`check` applies the target's type, effect and addressing checks without
writing an executable. Add `--json` before or after the input paths to
obtain the bootstrap `oil.check.v1` response, including source locations
on failure. A successful check reports the combined source bytes, user token
count, occupied slots including target builtins, and the size of the signed
Mach-O image. Success returns 0 and errors return 2.

## Optional source maps

The default rebuild still reproduces the checked-in Apple silicon seed.
Use `rebuild.sh --maps` to add the [map driver](maps.oil) to the compiler.
This compiler accepts the same build and check commands and adds
`build --map FILE sources... -o EXE`. A mapped build produces the same
signed executable as an ordinary build. Both destination paths must be new.

From the repository root on Apple silicon, build the compiler and the
[freestanding address reader](../../tools/oaddr/) in a fresh directory.

```sh
tmp=$(mktemp -d)
bootstrap/targets/macos/rebuild.sh --maps "$tmp/compiler"
compiler="$tmp/compiler/oil-macos"
bootstrap/tools/oaddr/build.sh "$tmp/oaddr" macos-arm64
"$compiler" build --map "$tmp/hello.map" bootstrap/targets/macos/hello.oil -o "$tmp/hello"
"$tmp/oaddr" --image "$tmp/hello" --lines "$tmp/hello.map"
pc=$("$tmp/oaddr" --lines "$tmp/hello.map" | awk 'NR == 2 { print $1 }')
"$tmp/oaddr" --image "$tmp/hello" "$tmp/hello.map" "$pc"
```

On Linux run the same rebuild, select `compiler="$tmp/compiler/oil-cross"`
and build the reader with `linux-x64` or `linux-arm64` for the host.
To cross-build the reader for Apple silicon, use
`OIL_SEED="$compiler" bootstrap/tools/oaddr/build.sh "$tmp/oaddr-mac" macos-arm64`.

The default addresses use the preferred `__TEXT` base of `0x100000000`.
For a running process or crash report, pass the image's actual load
address with `--load-address BASE`. For instruction file offsets pass
`--load-address 0`. The last function ends exactly at the start of
`__const`. Neither the runtime nor the rest of the signed image has
source locations. With `--image`, the reader reconstructs the Oil
container and checks every byte, including the UUID and signature.

Run `python3 -B bootstrap/targets/macos/verify_maps.py` from the repository
root for the focused verification. On Apple silicon this also runs the
native compiler, reader and samples and checks signatures with `codesign`.
The full verification below includes these checks.

## Rebuild the Linux compilers on a Mac

The same Apple silicon seed can compile the complete Linux driver
without selecting Darwin declarations. The result is a signed Mac
executable that writes ELF files. From the repository root, run

```sh
cd bootstrap
tmp=$(mktemp -d)
./seeds/oil-macos-arm64 build oil.oil -o "$tmp/linux-cross"
for target in linux-x64 linux-arm64; do
    "$tmp/linux-cross" build oil.oil -o "$tmp/$target" --target "$target"
    cmp "seeds/oil-$target" "$tmp/$target"
done
```

Both comparisons passed on Apple silicon. The Mac never executes either
Linux image. Use the generated cross-compiler with other Linux programs
by supplying their source paths in place of `oil.oil` inside the loop.

## Source subset

The shared frontend checks [generic result payloads](../../tests/parametric/),
[record variants](../../tests/variants/), [loop exits](../../tests/loop-control/),
[typed recovery](../../tests/typed-effects/) and [read-only slice borrows](../../tests/borrows/).

`file_info_at` reads one path byte per cell. The rebuilt compiler also
supports `packed_file_info_at`, which reads from a byte offset in the
32 MiB packed workspace. Both accept up to 4,095 bytes before the NUL
and write the same 16 cells as `file_info`. The destination may overlap
the path. Neither call consumes snapshot space or modifies the destination
on failure. An invalid span, a non-byte cell or a missing NUL before the
workspace ends returns `err(22)`. A full 4,096 bytes without a NUL returns
Darwin `err(63)`. The OS can also reject shorter paths.

[Hello](hello.oil) writes text and unsigned integers. [Args](args.oil)
prints each argument on its own line, then returns the argument count.
[Mirror](mirror.oil) copies up to 4,096 bytes from stdin, including NULs.
[Stream](stream.oil) copies binary input until EOF in bounded pages.
[Packed stream](packed-stream.oil) transfers binary data directly between
the OS and a packed 64 KiB buffer. The [word counter](wc.oil) uses
[a second source file](counts.oil) to count lines, ASCII-delimited words
and bytes across page boundaries. Functions may call later definitions
in the same file or another input file. Recursive cycles fail compilation.
Both build forms and `check` support [sibling imports](../../tests/imports).
For example, `use math;` at the start of a source file includes
`math.oil` from its directory. Repeated imports share one definition.

User-defined functions, typed bindings, guarded division, result matching,
loops, folds and conditionals share the bootstrap language rules.
[Records and enums](../../README.md#records-and-tagged-values) work
within the native program. Each `result` carries a separate tag and a
64-bit value. The native suite includes an exhaustive enum match and
returns `18446744073709551615` from a function that accepts a record.

| Builtins | Required effects |
| --- | --- |
| `write`, `print` for `bytes`, `u64` and `i64` | `stdout` |
| `write_error(text)` for diagnostics without an added newline | `stderr` |
| `write_cells(start, count)` with 0 to 4,096 low bytes | `native, stdout` |
| `emit_byte` | `native, stdout` |
| `capture_begin(start, capacity)`, `capture_end()` | `native, stdout` |
| `read_cells(start, count)` with 1 to 4,096 bytes, returning `ok(n)` or `err(errno)` | `native, stdin` |
| `read_byte` with EOF sentinel 256 | `native, stdin` |
| `file_info(path, start, follow)` and `file_info_at(path_start, start, follow)` for 16 metadata cells | `native, fs` |
| `packed_file_info_at(path_byte, output_cell, follow)` for a packed path and 16 metadata cells | `native, fs` |
| `file_read(path, start, capacity)`, `file_write_new(path, start, count)` | `native, fs` |
| `redirect(path, mode)` | `native, fs` |
| `redirect_input(path)` | `native, fs` |
| `stdin_save()`, `stdin_restore()`, `stdin_seek(offset, origin)` | `native, fs, stdin` |
| `argc`, `arg` excluding the executable name | `args` |
| `env(name)`, `has_env(name)` from the initial environment | `env` |
| `bytes_to_cells`, `bytes_from_cells`, `bytes_remaining` | `native` |
| `packed_read` with short reads and EOF | `native, stdin` |
| `packed_write` with interrupted and short writes retried | `native, stdout` |
| `packed_find`, `packed_find2`, `packed_find_special`, `packed_find_pair` | `native` |
| `packed_mask`, `packed_pair_mask`, `packed_count`, `packed_remove`, `yield_cpu` | `native` |
| `packed_get`, `packed_word`, `packed_put_word`, `packed_set`, `packed_copy` | `native` |
| `packed_slice`, `subslice`, `slice_valid`, `slice_len` | None |
| `slice_get`, `slice_put` | `native` |
| `cell`, `put_cell`, [`cell_i64`, `put_cell_i64`](../../README.md#signed-workspace-cells) with indices 0 through 4,194,303 | `native` |
| `pixel_capacity()` returns 16,777,216 | None |
| `pixel_load(index)`, `pixel_store(index, value)` for unsigned 32-bit pixels | `native` |
| `fault(message, value)` writes to stderr and exits with status 2 | `native` |
| `fault_status(message, value, code)` writes to stderr and exits with `code & 255` | `native` |
| `process_exit` with the low eight bits of the status | `native` |
| `is_arm64`, `len`, `equal`, `byte_or`, wrapping and saturating arithmetic, bit counts | None |

Environment calls scan the `envp` vector supplied at startup. A match
requires a nonempty, case-sensitive key without `=`. A missing or invalid
key produces empty bytes and false. An empty value produces empty bytes
and true. Lookup uses no snapshot space. To test this separately on a
Mac, run the [environment example](../../tests/input/environment.oil)
with `OIL_TEST_A='a=b' OIL_TEST_EMPTY='' "$build/environment"`. Expect
`present=a=b`, `present=`, then two `absent=` lines.

The packed byte view aliases the same 32 MiB of cells in little-endian
order. Unaligned word loads and overlapping byte copies are supported.
All memory operations check the full span before accessing it. Search and
mask operations follow the [bootstrap packed byte rules](../../README.md#packed-workspace-bytes).
`packed_count` compares 16 bytes at a time using ARM64 NEON instructions.
`packed_remove` compacts bytes selected by a disjoint 256-byte table.
`yield_cpu` emits the ARM64 YIELD hint. It may have no effect and makes
no scheduling or readiness guarantee.

[Checked slices](../../slices.oil) view the packed bytes without copying.
A child must fit within its parent. Empty views at the end are valid.
Statically impossible workspace ranges fail compilation. Other invalid
ranges yield invalid slices with length zero. Access returns `ok(byte)`,
`err(22)` for invalid views, or `err(34)` for an out-of-range index or
byte. Failed stores leave memory unchanged. The verification script runs
the [Linux slice tests' byte oracle](../../tests/slices.py) against this
target as well.

`bytes_to_cells(text, start, capacity)` copies one unsigned byte per cell
without the string terminator. It returns `ok(length)` on success.
The entire capacity must fit in the 4,194,304 cells. An invalid span
returns `err(22)` and excess text returns `err(27)`. Both errors leave
the destination unchanged. Empty text fits at the end with capacity zero.

`bytes_from_cells(start, count)` copies cells with values 1 through 255
into an immutable string. An 8 MiB arena holds all snapshots for the life
of the program. Each snapshot consumes its length plus one terminator.
Use `bytes_remaining()` to check capacity. A bad value, an out-of-bounds
source range or exhausted arena ends the program with status 2.

`capture_begin(start, capacity)` returns `ok(0)` for a valid destination
in the cell workspace. Until `capture_end()`, all stdout operations write
to a private buffer, including newlines, NUL bytes and packed output.
Stderr and fault diagnostics still go to the terminal or pipe. End
resumes normal output and returns `ok(length)` after copying one byte
per cell. Overflow gives `err(27)` and leaves the destination unchanged.
Begin rejects an invalid span with `err(22)` and a nested capture with
`err(16)`. End without a capture gives `err(9)`. The buffer reserves
4 MiB plus a 24-byte header in zero-fill space after the snapshot arena.

`stdin_save()` keeps one duplicate of the current input descriptor.
`redirect_input(path)` replaces stdin only after opening the file.
`stdin_restore()` resumes the saved input at its shared position and
closes the duplicate. Each returns `ok(0)` on success. A second save
gives `err(16)` and restoring an empty slot gives `err(9)`.
`stdin_seek(offset, origin)` returns the new absolute byte position.
Use origin 0 for the start, 1 for the current position and 2 for EOF.
Offsets above 2^63 − 1 or invalid origins give `err(22)`. Seeking on
a pipe gives `err(29)`.

Emitting a pixel load or store reserves a separate, initially zeroed
64 MiB array after the capture buffer. Its contents occupy no file
space. Calling only `pixel_capacity()` keeps the smaller memory layout.
Loads and stores return the unsigned value. An index at or above
16,777,216 or a store above 4,294,967,295 exits with status 2.
The [pixel example](../../tests/targets/pixels.oil) checks every
slot, reads in reverse order and checks that the snapshot and cell
workspace survive. Running `"$build/pixels"` should print `A` then `16777216`.

`write_error(text)` returns `ok(byte_count)` or `err(errno)`. It shares
the `packed_write` retry loop for interrupted calls and short writes.
Zero progress on a nonempty write gives `err(5)`. Other failures report
the Darwin errno, which may differ from Linux. Earlier bytes may have
already been written.

Both fault calls emit the message, one space, the unsigned decimal
value and a newline. They unwind directly to the system entry point,
even for status zero. Diagnostic write failure forces status 2.

Normal return yields zero. The combined source limit is 4 MiB.
Instructions, header and literal data must fit in 1 MiB for ARM64
PC-relative addressing. [Source preparation](prepare.oil) bounds byte,
halfword, word and template writes before emission. Both Darwin targets
use this check. ARM64 also checks the combined size at relocation.
At most 14,999 user string references fit beside
the runtime empty string. Unsupported builtins, model drivers and source
errors fail compilation before creating the destination.

## Executable format

[The writer](image.oil) emits an ARM64 position-independent executable
with a macOS 11 minimum version, 16 KiB text alignment, a guard region,
read-execute text, zero-filled writable workspace and read-only link-edit
data. The runtime uses Darwin's ARM64 [system calls](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/syscalls.master)
and [file descriptor flags](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/fcntl.h), handles
short writes and retries interrupted calls. Unrecoverable byte I/O
failures return 2. The OS supplies standard process startup through dyld
and libSystem. The image imports no functions. Darwin's raw syscall interface may change across releases.

[The digest implementation](sha256.oil) signs every 4 KiB chunk preceding
the signature, including the final short chunk of link-edit data. The
CodeDirectory contains SHA-256 hashes, an executable segment descriptor
and the identifier `oil.macos.arm64`. For reproducible crash identifiers,
the compiler derives a version-8 `LC_UUID` from the SHA-256 digest of the
page hashes with the UUID zeroed. It updates the header and rehashes
the first page before publishing the signature. An ad hoc signature provides no
developer identity or notarization.

## Verification

Run `./verify.sh` on Linux. Python 3 checks SHA-256 test vectors,
load commands, permissions, symbol and export records, UUIDs, every page
digest, corruptions, malformed inputs, boundaries and overwrite refusal.
If available, LLVM's `llvm-objdump` decodes the ARM64 entry and exports.
On Linux x64, set `QEMU_AARCH64` to an absolute emulator path to run
the second generator and compare its output byte for byte. On ARM64
Linux, use `QEMU_X64` for the reverse comparison.

For example, from this directory on Linux x64 with QEMU on PATH,
run `QEMU_AARCH64="$(command -v qemu-aarch64)" ./verify.sh`.
The verifier checks both zero-fill layouts, including the position of
`__LINKEDIT` and all signature hashes.

The tests obtain reference output and status from the Linux backend.
They compile the [packed workspace conformance program](../../tests/packed/bytes.oil)
and [stdout capture test](../../tests/capture/main.oil) unchanged.
When ARM64 code can run, a test harness copies the generated
instructions and constants into a temporary Linux ARM64 executable.
It replaces Darwin traps with branches to Linux test routines. This
checks arguments, the stack pointer, reserved and callee-saved integer
registers, binary I/O, EOF, exit status, interrupted calls, short writes,
capture overflow, input restoration, failed redirects, seeks past 4 GiB
and I/O errors.

The verifier builds the [freestanding owc](../../tools/owc/) unchanged.
It checks line and byte counts on pipes and uses a regular NUL-separated
file list to exercise packed metadata lookups. The Linux adapter translates
`fstatat64` to `newfstatat`, converts the metadata layout and supplies a
synthetic device number. On macOS the tool finds regular input through
`/dev/fd/0` when `/proc/self/fd/0` is absent. The native suite checks
the unread suffix of a sparse file larger than 4 GiB, a repeated input
descriptor, pipes and name list alignment. The [path tests](tests/tools/cell-path.oil)
exercise both symlink modes and overlapping output independently of procfs.

The [omac verifier](../../tools/omac/verify.py) compares signed project
images against the target compiler. With Linux ARM64 execution it also
rebuilds omac using the Mac seed and runs the driver and its applications
through the [process adapter](../../tools/omac/adapter.py). Native
verification rebuilds and runs omac with the actual Darwin loader.

### Native Apple silicon verification

On macOS, run `bootstrap/targets/macos/verify.sh` from the repository root.
The test uses Python 3 and the system signature verifier. Each of two
successive compiler generations rebuilds the source preparation tool and
the compiler in an empty environment. The resulting images must match the
checked-in compiler byte for byte. Tests then exercise imports, diagnostics,
file permissions, symlinks, independent file I/O, gameplay and rendering.

`file_read` and `file_write_new` transfer one low byte per workspace cell,
up to 4,194,304 cells, without replacing stdin or stdout. They return
`ok(count)` or `err(errno)`. Writes exclusively create a new file with mode
0600 before umask. A failed transfer may leave partial data. In contrast,
`redirect` changes stdin (0) or creates a new stdout destination using
mode 0755 (1) or 0666 (2) before umask. It exits with status 2 on failure.
The [fault tests](tests/faults/) exercise interrupted and partial transfers
using a Linux ARM64 syscall simulator.

On 12 December 2026 UTC, an Apple silicon Mac running macOS 27.3
accepted all 126 original ad hoc signatures from the
[Linux build](https://github.com/nearbycoder/oil/tree/9b7c778/bootstrap/targets/macos).
The six sample runs and 156 replay cases passed, including 94 cases
with deliberate nonzero exits. This covers the loader, signatures and
runtime on this macOS version. The self-hosted compiler also passed both rebuilds on macOS 27.3.
Other OS versions, Intel Macs and notarization remain unverified.

Use the Linux cross-compiler to prepare a portable directory of executables,
binary test input and expected output. From the repository root, choose a
new directory and run the following commands.

```sh
bootstrap/targets/macos/verify.sh --bundle oil-mac-tests
tar -czf oil-mac-tests.tar.gz oil-mac-tests
sha256sum oil-mac-tests.tar.gz
```

Copy the archive to an Apple silicon Mac. Check its digest against the
Linux output before extracting. Only run bundles from a trusted build.
In a native ARM64 shell with Python 3, use a fresh directory.

```sh
shasum -a 256 oil-mac-tests.tar.gz
tar -xzf oil-mac-tests.tar.gz
sh oil-mac-tests/verify-macos.sh --suite ./oil-mac-tests
```

[The sample checks](verify-samples.sh) cover six programs, including
a multi-file word counter and byte streams containing NULs.
[The replay harness](native_suite.py) sends the remaining inputs through
pipes, compares stdout and stderr byte for byte and requires exact exit
codes, including deliberate failures. A temporary directory holds the
redirect fixtures. The suite also tests argument and environment handling,
signed image loading, large file offsets, bounded capture, pixel storage,
records, enum matching and full-width results. The test scripts use
Apple's `codesign --verify --strict` to check the original signatures.
They do not sign the programs again.

For a smoke test without Python, copy just `hello` and
[verify-macos.sh](verify-macos.sh) and run `sh verify-macos.sh ./hello`.
The six samples also work without the manifest if both shell scripts are
present. A full bundle also checks that the Mac can rebuild the compiler
and [developer tools](tests/tools/) locally.

### Repeating the suite over SSH

With an existing SSH connection to a trusted Apple silicon Mac, run
[verify-ssh.sh](verify-ssh.sh) from the Linux checkout. Use the hostname
or alias you normally pass to SSH.

```sh
bootstrap/targets/macos/verify-ssh.sh oil-mac
```

The command builds a new bundle on Linux, streams it over SSH and runs
the signature and execution checks in a temporary directory on the Mac.
The Mac needs a native ARM64 shell, Python 3 and `codesign`. The script
uses non-interactive SSH and returns a failure if either verification
step fails. Both hosts clean up the temporary test files on exit.
