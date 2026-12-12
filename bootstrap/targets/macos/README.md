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
"$build/oil-macos" mirror.oil -o "$build/mirror"
"$build/oil-macos" stream.oil -o "$build/stream"
"$build/oil-macos" packed-stream.oil -o "$build/packed-stream"
"$build/oil-macos" check --json counts.oil wc.oil
"$build/oil-macos" build counts.oil wc.oil -o "$build/wc"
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
on failure. Success returns 0 and errors return 2.

## Source subset

[Hello](hello.oil) writes text and unsigned integers. [Mirror](mirror.oil)
copies up to 4,096 bytes from stdin, including NULs. [Stream](stream.oil) copies binary input until EOF in
bounded pages. [Packed stream](packed-stream.oil) transfers binary data
directly between the OS and a packed 64 KiB buffer. The two-file [word counter](wc.oil) uses [a separate
module](counts.oil) to count lines, ASCII-delimited words and bytes
across page boundaries. Supply source files in declaration order.

User-defined functions,
typed bindings, guarded division, result matching, loops, folds and
conditionals share the bootstrap language rules.

| Builtins | Required effects |
| --- | --- |
| `write`, `print` for bytes and u64 | `stdout` |
| `write_cells(start, count)` with 0 to 4,096 low bytes | `native, stdout` |
| `emit_byte` | `native, stdout` |
| `read_cells(start, count)` with 1 to 4,096 bytes, returning `ok(n)` or `err(errno)` | `native, stdin` |
| `read_byte` with EOF sentinel 256 | `native, stdin` |
| `argc`, `arg` excluding the executable name | `args` |
| `bytes_from_cells`, `bytes_remaining` | `native` |
| `packed_read` with short reads and EOF | `native, stdin` |
| `packed_write` with interrupted and short writes retried | `native, stdout` |
| `packed_find`, `packed_find2`, `packed_find_special`, `packed_find_pair` | `native` |
| `packed_mask`, `packed_pair_mask`, `packed_count` | `native` |
| `packed_get`, `packed_word`, `packed_set`, `packed_copy` | `native` |
| `cell`, `put_cell` with indices 0 through 4,194,303 | `native` |
| `fault(message, value)` writes to stderr and exits with status 2 | `native` |
| `process_exit` with the low eight bits of the status | `native` |
| `is_arm64`, `len`, `equal`, `byte_or`, wrapping and saturating arithmetic, bit counts | None |

The packed byte view aliases the same 32 MiB of cells in little-endian
order. Unaligned word loads and overlapping byte copies are supported.
All memory operations check the full span before accessing it. Search and
mask operations follow the [bootstrap packed byte rules](../../README.md#packed-workspace-bytes).
`packed_count` compares 16 bytes at a time using ARM64 NEON instructions.

`bytes_from_cells(start, count)` copies cells with values 1 through 255
into an immutable string. An 8 MiB arena holds all snapshots for the life
of the program. Each snapshot consumes its length plus one terminator.
Use `bytes_remaining()` to check capacity. A bad value, an out-of-bounds
source range or exhausted arena ends the program with status 2.

Normal return yields zero. The combined source limit is 2 MiB.
Instructions, header and literal data must fit in 1 MiB for ARM64
PC-relative addressing. At most 14,999 user string references fit beside
the runtime empty string. Unsupported builtins, model drivers and source
errors fail compilation before creating the destination.

## Executable format

[The writer](image.oil) emits an ARM64 position-independent executable
with a macOS 11 minimum version, 16 KiB text alignment, a guard region,
read-execute text, zero-filled writable workspace and read-only link-edit data. The entry point uses
Darwin's ARM64 read and write traps, handles short writes and retries
interrupted calls. Other byte I/O failures return 2. The OS supplies standard process
startup through dyld and libSystem. The image imports no functions.
Darwin's raw syscall interface may change across releases.

[The digest implementation](sha256.oil) signs every 4 KiB chunk preceding
the signature, including the final short chunk of link-edit data. The
CodeDirectory contains SHA-256 hashes, an executable segment descriptor
and the identifier `oil.macos.arm64`. For reproducible crash identifiers,
the compiler derives a version-8 `LC_UUID` from the SHA-256 digest of the
page hashes with the UUID zeroed. It updates the header and rehashes
the first page before publishing the signature. An ad hoc signature provides no
developer identity or notarization.

## Verification

Run `./verify.sh` on Linux. Python 3 checks test vectors, load commands,
permissions, symbol and export records, entry instructions, every page
digest, corruptions, malformed inputs, boundaries and overwrite refusal.
The test suite obtains expected stdout and status by compiling each
sample with Oil's Linux backend and running the Linux result. It checks
the generated ARM64 code against those values when ARM64 can run. If available, LLVM's
`llvm-objdump` also decodes the ARM64 entry and exports. On Linux x64,
set `QEMU_AARCH64` to an absolute emulator path to build and run the
second generator and compare the resulting images byte for byte.

The suite compiles the [packed workspace conformance program](../../tests/packed/bytes.oil)
unchanged. The ARM64 test also copies the generated instructions and constants into a
temporary Linux ARM64 executable. It replaces Darwin traps with branches to Linux
test routines. This exercises the
actual entry instructions for arguments, binary input, EOF, output, status,
an interrupted write followed by short writes, a zero-byte write and
an I/O error. It does not test the Darwin trap ABI.

**Platform validation remains open.** Linux checks do not execute the
Mach-O or establish that Apple's loader and signing tools accept it.
To test on an Apple silicon Mac, copy a trusted build of the sample and
[the verification script](verify-macos.sh) there, then run the following
in a native ARM64 shell.

```sh
sh verify-macos.sh ./hello
```

The script invokes Apple's `codesign --verify --strict`, runs the sample
and checks its exit status and exact stdout.
