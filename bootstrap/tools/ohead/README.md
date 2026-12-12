# ohead

`ohead` is a freestanding Linux implementation of GNU `head`. The executable
uses only Oil and Linux system calls. It needs no interpreter, external
programs or shared libraries.

## Build and run

Run these commands from the repository root. The build script selects the
checked-in Oil seed for the host CPU. Choose `linux-x64` or `linux-arm64`
for the output and give the compiler a new file path.

```sh
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
bootstrap/tools/ohead/build.sh "$tmp/ohead" linux-x64
printf 'a\nb\nc\n' | "$tmp/ohead" -n2
"$tmp/ohead" -c 1048576 < bootstrap/oil.oil
"$tmp/ohead" -n -1 README.md bootstrap/README.md
```

## Behavior

With no options, print the first ten lines of each input. With no files or
a `-` operand, read stdin. Use `--` before option-like paths. Options can
follow file operands unless `POSIXLY_CORRECT` is set.

| Option | Effect |
| --- | --- |
| `-n N`, `--lines=N` | Print the first N records |
| `-c N`, `--bytes=N` | Print the first N bytes |
| `-z`, `--zero-terminated` | End records at NUL instead of newline |
| `-q`, `--quiet`, `--silent` | Suppress file headers |
| `-v`, `--verbose` | Always show file headers |
| `--help`, `--version` | Show ohead usage or version information |

Counts may be attached, as in `-c4096` or `-vzn2`. The last count and
the last header option win. Long options accept separate values and
unambiguous abbreviations. A first argument like `-20` or `-4k` selects
the historical count syntax.

Decimal counts accept a leading `+`, the block multiplier `b` (512), and
units from K through Q. For example, `2kB` means 2000 and `2K` or `2KiB`
means 2048. A bare unit has an implicit count of one. Overflow saturates
at the largest unsigned 64-bit integer. Invalid arguments return status 1.

Multiple operands get file headers by default. Header quoting follows
the installed GNU coreutils 9.12 style. In the C locale high bytes use
octal escapes. Other locales pass high bytes through without checking
character validity. Diagnostics and help text are specific to ohead.
Input errors set exit status 1 and processing continues with later files.

## Streaming and limits

Positive counts stream through a 128 KiB packed buffer with no input or
record length limit. Zero returns without reading. Byte mode never reads
past the requested count. Line mode preserves embedded NULs and does not
add delimiters to unterminated records.

A record read may consume extra bytes. On seekable stdin, ohead returns
the shared file position to the end of the printed prefix. Both a later
`-` operand and a parent process can continue there. Pipes retain ordinary
block read-ahead.

A leading minus in a count omits the final N bytes or records. For
example, `-c-4` drops four bytes and `-zn -1` drops the final NUL-delimited
record. A nonempty unterminated record counts. Negative zero copies all
input. For seekable regular files with a known size, ohead computes the
byte cutoff directly or searches backwards for the record boundary in
128 KiB blocks. It then streams the prefix from the initial offset.
The omitted suffix can be arbitrarily large.

Pipes and files with uncertain sizes use a packed ring that can retain
**16 MiB of pending suffix** plus one read block, regardless of total
stream length. This path also applies when `/proc/self/fd/0` metadata is
unavailable or reports a zero or small page-aligned size, as some
virtual files do. Even a larger count works for input up to 16 MiB.
If the combined suffix still exceeds 16 MiB
after a read, ohead reports the error and exits with status 1 after the
remaining files. Already written output stays visible.

## Verification

Run `bootstrap/tools/ohead/verify.sh` with Python 3 and GNU head installed.
It verifies seed checksums, checks the Oil sources, builds both ELF targets
in a temporary directory and compares stdout bytes, exit status and
diagnostic presence against GNU head. Tests also exercise short pipe
reads with the writer open, record boundaries, shared stdin positions
beyond 4 GiB and the negative-count limit on pipes.

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the absolute path
of the user-mode emulator to execute both suites and check that both
seeds produce byte-identical images for each target.
