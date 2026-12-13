# Oil cross-compiler for macOS x64

This experimental target writes thin x86_64 Mach-O executables directly
from checked Oil source. The build produces a compiler for the host and
a signed Intel Mac compiler. No SDK, assembler, linker or external
signing program is needed to generate an image.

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
python3 inspect_image.py "$tmp/build/oil-macos-x64.macho" "$tmp/hello" "$tmp/wc"
```

The [sample](hello.oil) calls a later function to multiply two bounded
integers. Its expected stdout is

```text
Oil on macOS x64
Answer 42
```

Use a new directory for each rebuild. Set `OIL_SEED` to select a different
host compiler. The generated compiler accepts these commands.

```text
oil-macos-x64 [build] [--strict-borrows] [--must-use] sources... -o path
oil-macos-x64 check [--strict-borrows] [--must-use] [--json [--detail|--all]] sources...
```

`--detail` adds argument spans, expected and actual types or a recursive
call trace where applicable. `--all` collects up to 32 independent errors.
Both require `--json` and cannot be combined. See the shared
[call diagnostics](../../tests/call-diagnostics/) and
[recovery limits](../../tests/multi/).

The compiler checks all source files, resolves branches and relocations,
and signs the complete image before opening the destination. An existing
file is never replaced. Errors return status 2. A successful JSON check
reports the signed image size.

## Self-build boundary

`oil-macos-x64` runs on the build host. It compiles the same sources into
`oil-macos-x64.macho` for macOS x64. No Intel Mac seed is installed.
On an Intel Mac, set `OIL_SEED` to the path of a trusted copy of that
Mach-O compiler when running [rebuild.sh](rebuild.sh).

On Linux, the [harness](linux_harness.py) runs the generated x64 code
with system call adapters. Two successive generations rebuild the
preparer, specializer and compiler. The tests compare all intermediate
Oil sources and every signed image byte, including after interrupted
and short transfers. The final compiler runs the positive and negative
corpus. It also compiles the unmodified [Linux driver](../../oil.oil).
That driver reproduces fresh Linux x64 and ARM64 compiler binaries and
their source maps. The Intel Mach-O driver only emits macOS x64 images.
It has no `--map`, `--target` or `--reachable` options. Unrecognized
flags can be treated as input paths.

Native startup, Darwin I/O, code signing enforcement and the complete
rebuild on a Mac still need a separate test. The bundle below includes
the compiler and all required build sources.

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
  generics, typed results, pure callbacks and read-only slice borrows
  share the bootstrap checks. Normal return gives status zero.
* [Optional fields](../../tests/record-options/) accept `option<u64>`,
  `option<bool>` and `option<bytes>`. Each uses two of a record's eight
  words. An enclosing enum or result needs another word for its tag.
  [Signed integers](../../tests/signed-native/) work in concrete fields,
  parameters, locals and returns. A direct guard can narrow an immutable
  field. A signed value cannot be a direct option, result or enum payload.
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
| `print`, `write` for bytes, u64 or i64 | `stdout` |
| `write_error` returning a result | `stderr` |
| `argc`, `arg` excluding the executable | `args` |
| `read_byte`, `read_cells`, `packed_read` | `native, stdin` |
| `emit_byte`, `write_cells`, `packed_write` | `native, stdout` |
| `capture_begin(start, capacity)`, `capture_end()` | `native, stdout` |
| `file_read(path, start, capacity)`, `file_write_new(path, start, count)` | `native, fs` |
| `file_info(path, start, follow)`, `redirect_input(path)`, `redirect(path, mode)` | `native, fs` |
| `bytes_to_cells`, `bytes_from_cells`, `bytes_remaining` | `native` |
| `packed_copy`, `packed_find`, `packed_mask` | `native` |
| `fault(message, number)`, `fault_status(message, number, status)` | `native` |
| `process_exit`, `cell`, `put_cell`, [`cell_i64`, `put_cell_i64`](../../README.md#signed-workspace-cells), `packed_get`, `packed_set`, `packed_word`, `packed_put_word`, `slice_get`, `slice_put` | `native` |
| `packed_slice`, `subslice`, `slice_len`, `slice_valid`, `len`, `equal`, `byte_or`, `is_arm64` | None |
| `wrap_add`, `wrap_sub`, `wrap_mul`, `sat_add`, `sat_sub`, `count_ones`, `leading_zeros`, `trailing_zeros` | None |

### Bytes and diagnostics

`bytes_to_cells(text, start, capacity)` widens each unsigned byte to one
cell, omits the terminator and returns `ok(length)`. It checks the entire
span first. An invalid span gives `err(22)` and excess text gives
`err(27)`. Both leave the destination unchanged. Empty text fits at
cell 4,194,304 with capacity zero.

`bytes_from_cells(start, count)` copies values 1 through 255 into an
immutable string. A private cursor and an 8 MiB arena follow the cell
workspace in zero-filled memory. Each snapshot costs its length plus
one NUL, even when empty. `bytes_remaining()` reports the remaining
capacity. Invalid spans, invalid cells and exhaustion exit 2.

`packed_copy(dest, start, count)` handles overlap and returns the count.
`packed_find(start, count, byte)` returns the first absolute matching
offset or the exclusive end. `packed_mask(start, count, byte)` sets bit
zero for a match at the start and checks up to 64 bytes. Invalid spans,
keys above 255 and masks wider than 64 exit 2.

`packed_word` and `packed_put_word` read and write eight little-endian
bytes at any alignment. The last valid start offset is 33,554,424.

Both fault calls write the message, a space, the unsigned decimal number
and a newline to stderr. They unwind directly to the entry point.
`fault` exits 2. `fault_status` exits with the low eight bits of the
requested status, including zero. A failed diagnostic write forces exit 2.

### Capturing stdout

`capture_begin(start, capacity)` reserves a destination of up to 4,194,304
cells and returns `ok(0)`. While active, `print`, `write`, `emit_byte`,
`write_cells` and `packed_write` append to a private 4 MiB buffer.
The buffer and its 24-byte header follow the snapshot arena in zero-filled
memory. Stderr, faults and file writes bypass capture. Explicit redirection
affects stdout after capture ends.

`capture_end()` resumes normal output and returns `ok(length)` after
copying each byte into one cell. The destination can overlap the source.
On overflow, writes still report success. End discards the capture and
returns `err(27)`, leaving the destination unchanged. Begin rejects an
invalid span with `err(22)` or an already active capture with `err(16)`.
End without an active capture returns `err(9)`.

### Files and descriptor redirection

`file_read` and `file_write_new` take a `bytes` path, a `u64` start index and a `u64`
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

`file_info` returns `ok(0)` and fills the [16 metadata cells](../../README.md#directories-and-metadata)
with the basic-stat mask 0x7ff. A false `follow` inspects the final
symlink itself. Invalid spans give `err(22)`. All errors leave the cells
unchanged. The compiler uses this operation to reject symlink and
non-regular imports.

`redirect_input` returns `ok(0)` after installing a new stdin, or
`err(errno)` if open or duplication fails. `redirect` selects stdin
for mode 0. Modes 1 and 2 replace stdout with a newly created executable
(0755) or data file (0666) before umask. Both refuse existing paths.
`redirect` returns zero on success and exits 2 on invalid modes or I/O
failure. Neither operation grants permission to read or write a stream.

Models are rejected. The builtin table above is exhaustive. Environment,
networking, clock and pixel operations, `stdin_save`, `stdin_restore`,
`file_info_at` and additional packed scans such as `packed_find2` are
unavailable. Calls to unregistered builtins report `unknown function`.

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

The suite compares complete JSON reports and signed images across the
available generators and the last rebuilt Intel compiler. It exercises
all 79 optional-field layouts and scalar controls, including identical
images with and without `--must-use --strict-borrows`. It runs signed
guards in both operand orders, checks arithmetic against Python integers,
and checks error codes and byte positions. Field names through 129 bytes
differ at each possible position to exercise the compiler's overlapping
`packed_word` comparisons. Negative fixtures also cover invalid updates,
borrowed aliases, discarded results, imported call cycles and recovery.

On Linux x64, or ARM64 with an x64 emulator, [the harness](linux_harness.py)
copies trusted generated text and constants into a disposable Linux ELF
at a high address with the same workspace displacement. It replaces
only the verified Darwin read, write, open, close, dup2 and fstatat64
sequences. The metadata adapter translates Linux stat fields and supplies
a fixed device number to test Darwin's major and minor encoding. Tests
check stdout, stderr, exit status, register restoration, EOF, interrupted
and short I/O, stalled writes and failures. The [file tests](files.oil) check
binary data across page boundaries, a full-workspace copy, exclusive
creation, descriptor cleanup and error handling on close. The
[byte tests](bytes.oil) and [snapshot tests](../../snapshots.oil) exercise
full-capacity copies, arena exhaustion, overlap, no writes on failure and
partial diagnostics. The [capture tests](capture.oil) exercise signed
output, binary bytes, full and overflowing buffers, descriptor reuse and
stderr while capture is active. The original Mach-O files stay intact.

To prepare nine samples and the compiler for a separate Mac test, run

```sh
./verify.sh --bundle "$tmp/mac-tests"
```

On a Mac with x86_64 execution support, run `sh verify-macos.sh` from
inside that trusted bundle. It checks the architecture and signatures
with Apple's tools and runs the arithmetic, argument, byte, cell, packed
stream and word count examples. It then runs two rebuilds from source
and compares the resulting compilers and intermediate files. The last
compiler rebuilds the capture, signed guard and optional record samples
for byte and output comparisons and must reject an unsafe divisor.
Record the OS version and whether the machine used Intel hardware or
translation when reporting a result.
