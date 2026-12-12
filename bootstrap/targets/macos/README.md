# Oil to macOS ARM64

This experimental cross-compiler runs on Linux using a freestanding Oil
seed. It emits an Apple silicon Mach-O executable with an embedded ad hoc
signature. The generator uses Oil for parsing, ARM64 instructions, load
commands, symbols, SHA-256 and signing. Generation requires no SDK, linker
or signing utility. The regular bootstrap compiler still targets Linux.

## Build a sample

Run these commands from the repository root on Linux x64. Use
`oil-linux-arm64` for an ARM64 Linux host.

```sh
cd bootstrap/targets/macos
build=$(mktemp -d)
seed=../../seeds/oil-linux-x64
"$seed" build prepare.oil -o "$build/prepare"
"$build/prepare" ../../oil.oil "$build/before.oil" "$build/after.oil"
"$seed" build "$build/before.oil" literals.oil "$build/after.oil" \
  sha256.oil image.oil runtime.oil macho.oil -o "$build/oil-macos"
"$build/oil-macos" hello.oil -o "$build/hello"
"$build/oil-macos" args.oil -o "$build/args"
"$build/oil-macos" ../../tests/input/environment.oil -o "$build/environment"
"$build/oil-macos" ../../tests/targets/pixels.oil -o "$build/pixels"
"$build/oil-macos" ../../tests/capture/main.oil -o "$build/capture"
"$build/oil-macos" ../../../examples/modules/main.oil -o "$build/modules"
"$build/oil-macos" mirror.oil -o "$build/mirror"
"$build/oil-macos" stream.oil -o "$build/stream"
"$build/oil-macos" packed-stream.oil -o "$build/packed-stream"
"$build/oil-macos" check --json counts.oil wc.oil
"$build/oil-macos" build wc.oil counts.oil -o "$build/wc"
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

## Source subset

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

| Builtins | Required effects |
| --- | --- |
| `write`, `print` for bytes and u64 | `stdout` |
| `write_error(text)` for diagnostics without an added newline | `stderr` |
| `write_cells(start, count)` with 0 to 4,096 low bytes | `native, stdout` |
| `emit_byte` | `native, stdout` |
| `capture_begin(start, capacity)`, `capture_end()` | `native, stdout` |
| `read_cells(start, count)` with 1 to 4,096 bytes, returning `ok(n)` or `err(errno)` | `native, stdin` |
| `read_byte` with EOF sentinel 256 | `native, stdin` |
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
| `cell`, `put_cell` with indices 0 through 4,194,303 | `native` |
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
with `OIL_TEST_A='a=b' OIL_TEST_EMPTY='' ./environment`. Expect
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
workspace survive. Running `./pixels` should print `A` then `16777216`.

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
PC-relative addressing. At most 14,999 user string references fit beside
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

**Platform validation remains open.** Linux cannot verify Apple's loader,
the Darwin syscall ABI or acceptance of the embedded signature.
For native testing, copy the six suite executables (`hello`, `args`,
`mirror`, `stream`, `packed-stream`, `wc`) with their execute bits to
an Apple silicon Mac along with
[verify-macos.sh](verify-macos.sh) and [verify-samples.sh](verify-samples.sh). Keep the scripts together and run the following
in a native ARM64 shell.

```sh
sh verify-macos.sh --suite ./samples
```

The script invokes Apple's `codesign --verify --strict` for each image,
then checks exact output, binary input and exit status. A smaller smoke
test needs only the hello executable and `verify-macos.sh`.

```sh
sh verify-macos.sh ./hello
```
