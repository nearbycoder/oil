# Freestanding otail

Build from the repository root using a new output path. The script uses the
checked-in Oil seed for the Linux host. Use `linux-arm64` as the second
argument to produce an ARM64 executable. The executable uses Oil and Linux
system calls only.

```sh
bootstrap/tools/otail/build.sh /tmp/otail linux-x64
seq 100000 | /tmp/otail -n 1000
printf 'abcdef' | /tmp/otail -c 3
printf 'a\0b\0c' | /tmp/otail -zn+2
/tmp/otail -n1 README.md bootstrap/README.md
```

## Usage

`otail [OPTION]... [FILE]...` reads stdin when there are no files. Each
`-` reads stdin at its current position. Use `--` before names beginning
with a dash. Multiple operands get headers by default.

| Option | Behavior |
| --- | --- |
| `-n NUM`, `--lines=NUM` | Print the last NUM lines, default 10 |
| `-c NUM`, `--bytes=NUM` | Print the last NUM bytes, including any NULs |
| `-z`, `--zero-terminated` | Split records at NUL |
| `-q`, `--quiet`, `--silent` | Suppress headers |
| `-v`, `--verbose` | Always print headers |
| `--help`, `--version` | Describe this executable |

Counts can be attached or separate, including `-n1000`, `-c 65536`,
`-n-2` and `--bytes +3`. A leading plus selects from the given one-based
position. Both +0 and +1 select all input. A plain zero suffix exits
without opening files. The final count and unit win. Once a leading
plus selects from the start, that direction persists across later counts.

Multipliers include `b` (512), `kB` (1000), `K` or `KiB` (1024) and their
higher powers through Q. Counts saturate at the largest unsigned 64-bit
integer. Traditional forms such as `-5`, `+5`, `-5c` and `-5b` apply as
the first option with at most one input. Short flags can be clustered.
Use `--` to disambiguate traditional counts from filenames.

## Streaming and limits

For seekable regular files with a known size, byte mode seeks directly to
the requested position. Record suffixes are located by searching backwards
in 128 KiB blocks. Both paths respect the initial position of stdin and
stream the result without a suffix size limit. From-start record mode
always scans forward.

When `/proc/self/fd/0` metadata is unavailable, as on macOS, record
suffixes can still use a seek to EOF. For inputs larger than 64 KiB and
counts below 65,536, otail tries one final window of at most 64 KiB.
It completes short reads, checks for EOF with a one-byte read and emits
only when it finds the entire suffix within the window. Otherwise it
restores the inherited position for a sequential retry. A failed restore
reports an error and skips that input.

Pipes, files reporting zero or small page-aligned sizes and byte requests
without descriptor metadata use sequential reads. In sequential byte
mode, otail reads binary data directly into a circular buffer and writes
the selected suffix in at most two spans. The byte ring rounds up to a
multiple of 64 KiB. The record ring starts at 256 KiB. When its newest
half has more delimiters than the requested count, it can reuse the older
half. Otherwise it doubles up to 16 MiB plus a guard byte. At EOF the
command searches backwards in 64-byte blocks. It counts an unterminated
final record and preserves each delimiter without adding a newline. Both
modes handle short reads.

* A sequentially buffered suffix must fit in 16 MiB. A larger count works
  when the actual result fits. A guard byte detects an incomplete first
  record at the boundary. An oversized result gives a diagnostic and
  status 1 without printing partial data for that input.
* From-start mode skips the prefix and streams the rest through a 64 KiB
  buffer without a result size limit.
* Up to 4096 file operands are accepted. Headers use GNU coreutils 9.12
  shell-style quoting, including `'standard input'`. The C locale escapes
  non-ASCII bytes. Other locales assume printable non-ASCII filenames.
* Follow mode and its related options are unsupported. Invalid options
  and counts return status 1. An open failure sets status 1 and processing
  continues with later files. A failed suffix read or incomplete prefix
  skip also continues with the next operand. Errors while copying the rest
  after a skip and write errors stop processing. Diagnostics use otail's
  own wording.
* On filesystems that support seeks on a directory, GNU tail can seek in
  byte mode and then stop on the directory read error. Oil reads directories
  sequentially. The tests report this difference separately and check
  recovery against GNU's sequential mode (`---presume-input-pipe`).

## Verification

Run `bootstrap/tools/otail/verify.sh` with Bash, Python 3 and GNU coreutils.
It validates both seeds and ELF layouts and compares exact stdout, status
and the presence of diagnostics with the installed GNU tail in the C
locale. Header tests target coreutils 9.12. Live pipes force short reads
and verify when output becomes available. Other checks cover buffer growth,
wraps, size limits, sparse file offsets beyond 4 GiB, reverse searches
across block boundaries, write failures and unsupported follow mode.
The [probe tests](tests/probe.py) use a temporary build with a missing
metadata path and [fragmented reverse reads](tests/probe.oil). They check
the read budget, premature EOF, read errors, extra data after the reported
end, inherited positions, delimiter boundaries and the streaming limit.

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run both targets
and compare both seeds' builds byte for byte. Test artifacts are temporary.
