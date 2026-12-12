# Freestanding owc

`owc` is a standalone Oil implementation of GNU `wc` counting rules in the
C locale. The Linux binary uses only the syscall runtime emitted by the
checked-in seed. It has no interpreter, subprocess or library dependencies.

## Build and run

From the repository root on Linux x64 or ARM64, choose a new output path.
The script selects the host seed and builds `bulk.oil` and `main.oil`
together with `--must-use --strict-borrows`. Either host can build either
Linux target.

```sh
bootstrap/tools/owc/build.sh ./owc linux-x64
bootstrap/tools/owc/build.sh ./owc-arm64 linux-arm64
```

On x64, try these examples. On ARM64, use `./owc-arm64` instead.

```sh
printf 'a b\nc' | ./owc
printf 'a\tb\n' | ./owc -L
./owc -lw README.md bootstrap/README.md
printf 'two words' | ./owc -Lwc README.md - -
printf 'README.md\0bootstrap/README.md\0' | ./owc --files0-from=- --total=only
```

## Counts

The default fields are newlines, words and bytes. Combine any of the
following switches. Each field appears once in the order shown.

| Option | Count |
| --- | --- |
| `-l`, `--lines` | LF bytes |
| `-w`, `--words` | Runs of non-whitespace bytes |
| `-m`, `--chars` | One character per byte, including invalid UTF-8 |
| `-c`, `--bytes` | All bytes, including NUL |
| `-L`, `--max-line-length` | Maximum display width |

The locale is always C. Word separators are space and bytes 9 through 13.
As in GNU coreutils 9.12, byte 160 also separates words unless
`POSIXLY_CORRECT` is set. NUL is an ordinary nonspace byte.

Printable ASCII occupies one column. Tabs advance to the next multiple
of eight, including when already at a tab stop. LF, CR and form feed
reset the column. All other bytes have zero width. A final unterminated
line contributes to the maximum.

## Files and totals

With no file operands, owc reads stdin. An explicit `-` reads the original
stdin at its current position and prints the label `-`. Use `--` to end
options before a filename beginning with a dash. Options may follow files
except when `POSIXLY_CORRECT` is set. Long options and total modes accept
unambiguous prefixes. Names containing LF use GNU-style shell quoting.
Other names print literally.

| Mode | Output |
| --- | --- |
| `--total=auto` (default) | Append a total for multiple operands |
| `--total=always` | Append a total even for one input |
| `--total=never` | Print just the input rows |
| `--total=only` | Print just the aggregate numbers, without padding or label |

Totals sum the counts and take the largest display width. Column width
depends on the sum of regular file sizes. Nonregular inputs set a minimum
of seven columns except for a single count on one input. An open failure
skips that row. Read errors still print the counts so far. Either error
allows later files to run and makes the final status 1. Diagnostics,
`--help`, `--version` and `--debug` describe this implementation.

If a stdout write returns an error, owc stops with status 1, including
during `--help` and `--version`. If a diagnostic write fails, owc records
status 1 and continues counting any remaining inputs. This includes
`--debug`.

### NUL-separated names

`--files0-from=FILE` replaces file operands. The last name can omit its
terminator. A named list can include `-` to count stdin. With
`--files0-from=-`, stdin supplies the names and a `-` record is an error.
Empty names are errors. An empty list has no inputs.

Pipes on stdin supply names incrementally. List paths and individual names
are limited to 4,095 bytes. An oversized name on a pipe is skipped through
the next NUL or EOF, with one diagnostic for the record. Only the first
4,096 bytes of an incomplete name need to survive between reads.
Nonregular lists use unpadded counts. Regular lists allow a metadata pass
to align columns. Named lists are buffered until EOF so the original stdin
can be restored. Buffered lists can occupy at most 8 MiB. The seed also has
an 8 MiB string arena for option values and names opened from lists,
including NUL terminators. Use separate arguments such as
`--files0-from names --total only` to leave the full arena available for
names. Values supplied with `=` consume arena space. An unterminated
final name needs an extra byte in the arena. Exhaustion exits with a
diagnostic.

## Implementation and limits

The 128 KiB read buffer accepts short reads. `-c` uses the byte count
returned by each read. `-l` uses `packed_count`. Word counting combines
64-byte separator masks and carries one bit between blocks and reads.
Each read checks for tabs and carriage returns separately from vertical
tabs and form feeds, so tabular text and CRLF lines skip unused masks.
There is no line or word length limit apart from the unsigned 64-bit
counters. Counts and their totals are assumed to fit.

For regular files with just `-c` and/or `-m`, owc checks the open
descriptor via `/proc/self/fd/0`, including sparse files. When that path
is absent it tries `/dev/fd/0`, available on macOS. On inherited
regular stdin it seeks to EOF and counts only the bytes after the
original offset. A repeated `-` resumes there. It reads zero-size files,
small page multiples up to 64 KiB and nonseekable streams. Use stable
files. Virtual files reporting
other inaccurate positive sizes may give inaccurate byte counts. If both
descriptor paths are unavailable, owc reads the bytes, uses stream padding
for stdin and treats name lists as nonregular.

## Verification

Run `bootstrap/tools/owc/verify.sh` with Bash, Python 3 and GNU coreutils
9.12. It checks seed hashes, runs both strict checks on the linked sources
and validates both ELF images. It compares stdout bytes, exit status and
presence of diagnostics with `LC_ALL=C wc`.
Cases cover binary data, block boundaries, pipes, sparse files, mixed
operands, failed reads and writes, name lists and totals. Separate checks
exercise short reads followed by errors, failed diagnostics, live name
delivery and exact fits and overflows of both 8 MiB limits. GNU wc 9.12 can
undercount a large page-aligned regular file starting at a nonzero offset.
For that case we check the exact unread length and final descriptor
position independently. The [descriptor tests](descriptor.py) also run
with the procfs lookup disabled on Linux and on the Apple silicon host.
They check a sparse file larger than 4 GiB, repeated `-`, offsets past
EOF, empty files, a pipe and field widths from a regular name list.
All outputs are temporary.

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the user-mode
emulator path to execute both targets and compare both seeds' output
binaries byte for byte.

To check and cross-build the same sources for Apple silicon on Linux,
use the [macOS backend](../../targets/macos/README.md) from the repository
root. This creates a Mach-O image without running it on macOS.

```bash
set -e
out=$(mktemp -d)
bootstrap/targets/macos/rebuild.sh "$out/mac"
cmp "$out/mac/oil-macos" bootstrap/seeds/oil-macos-arm64
sources=(bootstrap/lib/streams/bulk.oil bootstrap/tools/owc/main.oil)
"$out/mac/oil-cross" check --json --all --must-use --strict-borrows "${sources[@]}"
"$out/mac/oil-cross" build --must-use --strict-borrows "${sources[@]}" -o "$out/owc"
```
