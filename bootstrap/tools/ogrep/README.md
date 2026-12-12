# Freestanding ogrep

Search standard input, a list of files or a directory tree. Linux
x64 and ARM64 seeds build this version directly from Oil. It runs without
a C host, an external search executable or a shared library.

From this directory, on Linux x64, run

```sh
../../seeds/oil-linux-x64 build \
  ../../lib/utf8/codec.oil ../../lib/utf8/packed.oil \
  ../../lib/utf8/unicode/fold_data.oil ../../lib/utf8/unicode/classify.oil \
  ../../lib/utf8/unicode/category.oil options.oil regex.oil search.oil \
  decode.oil multiline.oil main.oil paths.oil entry.oil -o ./ogrep
printf 'one\nOil and oil\n' | ./ogrep -Fino --column oil
./ogrep -Fc 'fn ' search.oil
./ogrep -n '^fn (search|scan)' main.oil entry.oil
./ogrep -g '*.oil' --sort path -- '-> u64' .
./ogrep --files -g '*.oil' .
./ogrep --help
```

Use `oil-linux-arm64` on Linux ARM64. Output paths must be new. For a
cross-build, add `--target linux-arm64` or `--target linux-x64` after
the output path.

## Interface

`ogrep [OPTIONS] [--] PATTERN [PATH|-]...` searches for one regular
expression. Use `-F` to interpret punctuation literally. A pattern without
regex syntax also takes the literal fast path. Supply the pattern
positionally or with `-e`. Short options can be combined (`-in`) and
operands can be attached (`-m2`, `--max-count=2`).

The default input is stdin. Mix one `-` operand with other paths to
read a pipe at that point in the argument list. Each file starts with
fresh line numbers, byte offsets, context and match limits. Multiple
paths and directory searches show filenames by default. The command
`ogrep --files [PATH]...` lists paths, defaulting to the current directory.
The exit status
is 0 for selection, 1 for no selection, and 2 for invalid options,
unsupported inputs, limit violations or I/O errors. A successful quiet
search stops immediately and overrides earlier input errors.

| Controls | Effect |
| --- | --- |
| `-F`, `--no-fixed-strings`, `-e PATTERN`, `--` | Literal or regex mode, explicit pattern, end options |
| `-i`, `-s`, `-S` | ASCII insensitive, sensitive, or smart case |
| `-w`, `-x`, `-v` | ASCII word, whole record, or inverted selection |
| `-n`, `-N`, `-b`, `--column` | Show or hide line numbers, byte offsets and byte columns |
| `-o`, `--trim`, `--passthru` | Non-overlapping hits, trim leading whitespace, or include nonmatching records |
| `-m N`, `-q` | Stop after N selected records or report only a status |
| `-A N`, `-B N`, `-C N` | Show N lines after, before or on both sides of each match |
| `--no-context-separator` | Omit the separator between disjoint groups |
| `--stop-on-nonmatch` | Stop at the first gap after a run of selected records |
| `-c`, `--count-matches`, `--include-zero` | Count records or hits, optionally displaying zero |
| `-H`, `-I`, `-0`, `-l`, `--files-without-match` | Label, hide label, separate with NUL, list matching or nonmatching input |
| `-a`, `--binary`, `--crlf`, `--null-data` | Print raw text, search discovered binary files, recognize CRLF, or split at NUL |
| `--files`, `--hidden`, `-L`, `--one-file-system` | List paths, include hidden entries, follow symlinks, restrict device crossings |
| `-g GLOB`, `--iglob GLOB` | Ordered include and exclude rules, optionally ignoring ASCII case |
| `--no-ignore`, `-u`, `-uu`, `-uuu` | Disable ignore rules, then also include hidden and binary files |
| `-d N`, `--max-filesize N[K\|M\|G]` | Limit depth or file size during traversal |
| `--sort path`, `--sortr path`, `-j1` | Sort each directory forward or backward, single-threaded |

## Matching and streaming

The [regex engine](regex/README.md) supports anchors, alternation, groups, classes, escaped
characters, word boundaries and greedy or lazy repetitions, including
bounded repetitions. It scans UTF-8 scalars by default. Use
`--no-unicode` for byte mode. Empty matches advance one byte. Regex
programs must fit in 8,191 instructions. Unsupported syntax, including
backreferences and lookaround, gives status 2.

The packed scanner checks case-sensitive, unanchored literals of 1–32
bytes. It locates candidate bytes or adjacent pairs and compares up to
four masked words. When candidates are frequent it switches to checking
64 starting positions at once. Subtracting the hit mask from the
delimiter mask marks each matching record once, including records with
multiple hits. A pending match and up to 31 bytes of unfinished input
carry across reads. The general matcher uses a Knuth–Morris–Pratt
failure table and a record index.

Count-only reads use up to 128 KiB. Simple line output reads up to
64 KiB, batches complete selected rows with their line numbers and
offsets, and flushes before reading again. The general reader uses
4 KiB blocks. It retains unfinished records and pending before-context
when it compacts the input window. Empty patterns, short reads, UTF-8
BOMs, final records without a newline and binary offsets have separate
test cases.

Plain line counting, quiet mode and listing support unbounded record lengths
when the literal is nonempty, case-sensitive and unanchored. For example,
`-Fc needle` and `-Fvc needle` never need to save a full record. The `-o`
and `--count-matches` count modes use the general reader, as does a
finite match limit combined with after-context.

An explicit `-A` or `-B` overrides `-C` for that direction, regardless of
argument order. Overlapping groups share their output rows. The history
ring holds up to 4,096 before-context records. During compaction their
contents plus the unfinished row must fit within 4,124,672 bytes. Longer
inputs work as long as each retained window fits. A finite `-m` still
allows hits in its last after-context window, without extending it again.
Some inverted combinations of `-m`, `-B` and `--stop-on-nonmatch` can
differ from ripgrep near that limit.

The pattern limit is 8,192 bytes. The general reader supports records of at
most 4,000,000 bytes, excluding the LF or NUL terminator. Earlier output
may already have been written when a later record exceeds the bound.
There is no overall file-size limit. Option and literal setup uses the
seed's byte access by index and can be expensive on long arguments.
Word and case rules are ASCII. There is no transcoding. The timing of binary notices
and the first inverted run with `--stop-on-nonmatch` can differ from
ripgrep when blocks split differently. Use `-a` for
byte-preserving output or `--null-data` to split at NUL.

## Paths and limits

Directory walks are deterministic and single-threaded. Each explicit
root is processed in argument order. Recursive searches skip hidden
entries, ignored files and binary inputs by default. Explicit files are
searched directly. Use `--no-ignore-parent`, `--no-ignore-dot`,
`--no-ignore-vcs`, `--no-ignore-exclude`, `--no-require-git` or
`--ignore-file-case-insensitive` to adjust ignore handling. Parent
rules are limited to named relative ancestors under the current directory.

The parser accepts 4,096 positional arguments and 1,024 glob options.
Individual glob strings and walked paths are limited to 4,095 bytes.
Directory entries and ignore rules share 800,000 cells along the active
path. Expanded globs use at most 80,000 cells.
Path snapshots share the seed's 8 MiB string arena. Very large trees may
return status 2. Folder search does not attempt full ripgrep compatibility
for ignore syntax, external configuration, Unicode or diagnostics.

## Verification

Run `./verify.sh` with Bash, Python 3 and ripgrep installed. Both targets
are built and checked as ELF files. On Linux x64 set `QEMU_AARCH64` to
a user-mode emulator to run the ARM64 compiler and executable, and compare
both compilers' builds byte for byte. On ARM64 use `QEMU_X86_64`.

The test compares exact stdout and statuses with `rg --no-config`,
adding `-F` for the literal suite and explicit path sorting for tree cases.
Diagnostic wording differs. Set `RG` to select a reference binary and
`OGREP_MIXED=2500` to extend the seeded combinations. The target is
ripgrep 16. For older releases the mixed cases avoid changed behavior
for NUL-delimited line anchors and inverted passthru at the match limit.
The verification script also runs traversal checks. With an emulator it
runs the standalone regex checks using both compilers. Run
`python3 regex/verify.py --oracle` to add seeded generated patterns.
This implementation is separate from the [hosted CLI](../../../tools/ogrep)
measured in the published benchmarks.
