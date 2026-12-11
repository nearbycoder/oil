# Oil to macOS ARM64

This experimental cross-compiler runs on Linux using a freestanding Oil
seed. It emits an Apple silicon Mach-O executable with an embedded ad hoc
signature. The generator uses Oil for parsing, ARM64 instructions, load
commands, symbols, SHA-256 and signing. Generation requires no SDK, linker
or signing utility. The regular bootstrap compiler still targets Linux.

## Build a sample

From the repository root on Linux x64, choose new output names.

```sh
cd bootstrap/targets/macos
../../seeds/oil-linux-x64 build sha256.oil image.oil reader.oil macho.oil -o ./macos
./macos hello.oil -o ./hello
```

Use `oil-linux-arm64` on an ARM64 Linux host. The two generators produce
identical output for the same source, including the signature. Like an
Oil seed, the generator refuses to replace an existing file.

## Source subset

[The sample](hello.oil) uses one `fn main() -> unit`. The
[reader](reader.oil) accepts line comments, whitespace and an optional
`needs` list with these two effects.

| Statement | Required effect | Semantics |
| --- | --- | --- |
| `write(literal)` | `stdout` | Append a byte string or decimal u64 |
| `print(literal)` | `stdout` | Append the same text and a newline |
| `process_exit(number)` | `native` | Return the low eight bits as the terminal status |

The final semicolon is optional. Normal return yields zero. Byte literals
accept `\n`, `\r`, `\t`, `\"` and `\\`. Unsigned decimal literals
must fit in 64 bits. Calculations, variables, calls to user functions,
input and control flow are outside this subset. The generator combines
constant output into one payload. This preserves the complete output
and status of supported programs under successful I/O. It does not
preserve the timing of individual writes.

An input file can occupy up to 131,072 bytes. Output of the compiled
program can occupy up to 65,535 bytes including added newlines. Source
errors exit 2 before the destination is created. The final number in a
parser diagnostic is the byte offset in the input. A file read diagnostic
reports a Linux error number instead.

## Executable format

[The writer](image.oil) emits an ARM64 position-independent executable
with a macOS 11 minimum version, 16 KiB text alignment, a guard region,
read-execute text and read-only link-edit data. The entry point uses
Darwin's ARM64 write trap, handles short writes and retries interrupted
writes. Other write failures return 2. The OS supplies standard process
startup through dyld and libSystem. The image imports no functions.
Darwin's raw syscall interface may change across releases.

[The digest implementation](sha256.oil) signs every 4 KiB chunk preceding
the signature, including the final short chunk of link-edit data. The
CodeDirectory contains SHA-256 hashes, an executable segment descriptor
and the identifier `oil.macos.arm64`. An ad hoc signature provides no
developer identity or notarization.

## Verification

Run `./verify.sh` on Linux. Python 3 checks test vectors, load commands,
permissions, symbol and export records, entry instructions, every page
digest, corruptions, malformed inputs, boundaries and overwrite refusal.
The test suite obtains expected stdout and status by compiling each
sample with Oil's Linux backend and running the Linux result. It checks
those values against the Mach-O constants. If available, LLVM's
`llvm-objdump` also decodes the ARM64 entry and exports. On Linux x64,
set `QEMU_AARCH64` to an absolute emulator path to build and run the
second generator and compare the resulting images byte for byte.

The ARM64 test also copies the generated entry and payload into a
temporary Linux ARM64 executable. It replaces only the Darwin trap
instruction with a branch to a Linux test routine. This exercises the
actual entry instructions for normal output, empty output, exit status,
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
