# Oil cross-compiler for macOS x64

This experimental target writes thin x86_64 Mach-O executables directly
from checked Oil source. It uses the host Oil seed to build a separate
cross-compiler. No SDK, assembler, linker or external signing program is
needed to generate an image.

**Execution on macOS is unverified.** The Linux tests decode the file,
check the signature and exercise the generated x64 code with Linux
system call adapters. They cannot verify dyld startup, Darwin system
calls, Apple code-signing enforcement or Rosetta compatibility.

## Build and inspect a sample

Run these commands from the repository root on Linux x64 or ARM64.
The build script also selects the existing ARM64 seed on Apple silicon.

```sh
cd bootstrap/targets/macos-x64
tmp=$(mktemp -d)
./rebuild.sh "$tmp/build"
compiler="$tmp/build/oil-macos-x64"
"$compiler" check --json --detail hello.oil
"$compiler" build hello.oil -o "$tmp/hello"
"$compiler" ../macos/wc.oil ../macos/counts.oil -o "$tmp/wc"
python3 inspect_image.py "$tmp/hello" "$tmp/wc"
```

The [sample](hello.oil) calls a later function to multiply two bounded
integers. Its expected stdout is

```text
Oil on macOS x64
Answer 42
```

Use a new directory for each rebuild. Set `OIL_SEED` to select a different
host compiler. The generated compiler accepts `[build] sources... -o path`
and `check [--json [--detail]] sources...`. It checks all source files,
resolves branches and relocations, and signs the complete image before
opening the destination. An existing file is never replaced. Errors
return status 2. A successful JSON check reports the signed image size.

## Implementation and limits

[Preparation](../macos/prepare.oil) selects the lexer, checker, dependency
ordering and instruction emitter from [the bootstrap source](../../oil.oil).
The preparer limits code emission. [Specialization](specialize.oil) selects the shared
literal decoder and command driver, and adapts the existing Mach-O writer
for Intel. It expects specific markers in those trusted Oil sources and
fails if they change. All generated source stays in the build directory.

[The x64 backend](x64.oil) uses relative calls and RIP-relative addresses
for the constant pool and zero-filled workspace. The image is a PIE with
a macOS 11 deployment target, a 4 GiB guard, 4 KiB alignment, read-execute
text, writable non-executable data and read-only link-edit data. The
[freestanding runtime](runtime.oil) imports no functions. Like the ARM64
target, it requests dyld and libSystem for process startup through
`LC_MAIN`. It returns a status to its caller. Direct Darwin x64 reads and
writes retry interruptions and handle short transfers. Raw syscall
compatibility may vary by OS release.

The [SHA-256 implementation](../macos/sha256.oil) signs every 4 KiB
page before the signature, including the final partial link-edit page.
The identifier is `oil.macos.x64`. The deterministic UUID and ad hoc
signature provide no developer identity or notarization.

* Programs require `fn main() -> unit`. Forward calls, sibling imports,
  typed ranges, guarded arithmetic, loops, records and updates, enums,
  generics, typed results and read-only slice borrows share the bootstrap
  checks. Normal return gives status zero.
* Combined source is limited to 4 MiB. The 1 MiB code budget includes
  the 1,024-byte header and runtime. A separate 1 MiB pool holds at most
  14,999 user string references, their trailing NULs and one empty byte
  string for missing arguments.
* The 32 MiB workspace holds 4,194,304 zero-initialized cells. Packed
  bytes alias the same storage. `read_cells` and `write_cells` transfer up
  to 4,096 bytes per call. Invalid raw addresses and failed ordinary
  output exit 2.

| Supported builtins | Required effects |
| --- | --- |
| `print`, `write` for bytes or u64 | `stdout` |
| `write_error` returning a result | `stderr` |
| `argc`, `arg` excluding the executable | `args` |
| `read_byte`, `read_cells`, `packed_read` | `native, stdin` |
| `emit_byte`, `write_cells`, `packed_write` | `native, stdout` |
| `file_read(path, start, capacity)`, `file_write_new(path, start, count)` | `native, fs` |
| `process_exit`, `cell`, `put_cell`, `packed_get`, `packed_set`, `packed_word`, `packed_put_word`, `slice_get`, `slice_put` | `native` |
| `packed_slice`, `subslice`, `slice_len`, `slice_valid`, `len`, `equal`, `byte_or`, `is_arm64` | None |
| `wrap_add`, `wrap_sub`, `wrap_mul`, `sat_add`, `sat_sub`, `count_ones`, `leading_zeros`, `trailing_zeros` | None |

Both file operations take a `bytes` path, a `u64` start index and a `u64`
count. They return `ok(byte_count)` or `err(errno)` and leave stdin and
stdout alone. System errors use Darwin errno values.
Each byte occupies one cell, including NUL. Reads zero-extend each byte
and writes use the low byte of each cell. Both transfer up to 4,194,304
bytes in 4 KiB chunks. Invalid spans return `err(22)` before opening the
path. An empty span may start at cell 4,194,304.

`file_read` probes for EOF at capacity. Extra input gives `err(27)`
without storing the probe byte. `file_write_new` creates a file with mode
0600 before umask, even for an empty write. It refuses existing paths,
including dangling symlinks. A stalled write returns `err(5)`. Both
operations close the descriptor once and report a close error only if
the transfer succeeded. Failures can leave partial data in cells or on disk.

Models are rejected. Unregistered operations such as file metadata,
redirection, environment, networking, clock, pixel, snapshot and capture
builtins produce an unknown-function diagnostic. This subset cannot
rebuild its own compiler. No macOS x64 seed is installed.

## Verification

Run `./verify.sh` on Linux with Bash and Python 3.9 or newer. The script
rebuilds the generator from both the seed and a fresh local compilation
of the bootstrap source, then compares them. It builds the other Linux
architecture as well. To execute that generator and compare every
Mach-O byte, set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to
an absolute emulator path. LLVM disassembly checks run when
`llvm-objdump` is available.

[The structural decoder](inspect_image.py) checks all 13 load commands,
segment protections and offsets, sections, entry instructions, exports,
symbols, UUID and every signature hash. The [suite](verify.py) tests
mutations, capacity limits, overwrite refusal, source diagnostics and
the shared [portable corpus](../../tests/portable/), including generated
cases for 256 generic substitutions and 510 record updates.

On Linux x64, or ARM64 with an x64 emulator, [the harness](linux_harness.py)
copies trusted generated text and constants into a disposable Linux ELF
at a high address with the same workspace displacement. It replaces
only the verified Darwin read, write, open and close sequences. Tests
check stdout, stderr, exit status, register restoration, EOF, interrupted
and short I/O, stalled writes and failures. The [file tests](files.oil) check
binary data across page boundaries, a full-workspace copy, exclusive
creation, descriptor cleanup and error handling on close. The original
Mach-O files stay intact.

To prepare six samples for a separate Mac test, run

```sh
./verify.sh --bundle "$tmp/mac-tests"
```

On a Mac with x86_64 execution support, run `sh verify-macos.sh` from
inside that trusted bundle. It checks the architecture and signatures
with Apple's tools and runs the arithmetic, argument, byte, cell, packed
stream and word count examples. Record the OS version and whether the
machine used Intel hardware or translation when reporting a result.
