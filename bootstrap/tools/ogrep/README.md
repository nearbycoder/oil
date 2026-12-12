# Freestanding ogrep

Search standard input, a list of files or a directory tree. Linux
x64 and ARM64 seeds build this version directly from Oil. It runs without
a C host, an external search executable or a shared library.

From this directory, on Linux x64, run

```sh
../../seeds/oil-linux-x64 build --must-use --strict-borrows \
  ../../lib/utf8/codec.oil ../../lib/utf8/packed.oil \
  ../../lib/utf8/unicode/fold_data.oil ../../lib/utf8/unicode/classify.oil \
  ../../lib/utf8/unicode/category.oil options.oil regex.oil search.oil \
  decode.oil multiline.oil main.oil paths.oil entry.oil -o ./ogrep
printf 'one\nOil and oil\n' | ./ogrep -Fino --column oil
./ogrep -Fc 'fn ' search.oil
./ogrep -n '^fn (search|scan)' main.oil entry.oil
./ogrep -g '*.oil' --sort path -- '-> u64' .
./ogrep --files -g '*.oil' .
./ogrep --sortr modified -l 'TODO' .
printf 'name=oil\n' | ./ogrep -r '$2:$1' '(\w+)=(\w+)'
printf 'first\nsecond\n' | ./ogrep -Un 'first\nsecond'
./ogrep --help
```

Use `oil-linux-arm64` on Linux ARM64. Output paths must be new. For a
cross-build, add `--target linux-arm64` or `--target linux-x64` after
the output path.

## Interface

`ogrep [OPTIONS] [--] PATTERN [PATH|-]...` searches for regular
expressions by default. Use `-F` to interpret punctuation literally.
Supply a positional pattern or repeat `-e PATTERN` and `-f FILE` in
priority order. Pattern files accept LF and CRLF, including blank
patterns. Use `-f -` to read patterns from stdin and search named
paths or the current directory. Short options can be combined (`-in`)
and operands can be attached (`-m2`, `--max-count=2`).

The default input is stdin. Mix one `-` operand with other paths to
read a pipe at that point in the argument list. Each file starts with
fresh line numbers, byte offsets, context and match limits. Multiple
paths and directory searches show filenames by default. The command
`ogrep --files [PATH]...` lists paths, defaulting to the current directory.
The exit status is 0 for selection, 1 for no selection, and 2 for invalid options,
unsupported inputs, limit violations or I/O errors. A successful quiet
search stops immediately and overrides earlier input errors.

| Controls | Effect |
| --- | --- |
| `-F`, `--no-fixed-strings`, `-e PATTERN`, `--` | Literal or regex mode, explicit pattern, end options |
| `--in FILE`, `--in0 FILE` | Read input paths separated by newlines or NUL bytes |
| `-i`, `-s`, `-S` | Ignore case, match case or use smart case |
| `-w`, `-x`, `-v` | Word boundaries, whole record, or inverted selection |
| `-n`, `-N`, `-b`, `--column` | Show or hide line numbers, byte offsets and byte columns |
| `-o`, `--trim`, `--passthru` | Non-overlapping hits, trim leading whitespace, or include nonmatching records |
| `-U`, `--multiline-dotall` | Allow spans across lines and optionally let dot consume separators |
| `-r TEXT`, `--replace=TEXT` | Substitute matches using `$0`, `$1`, `$name`, `${name}` and `$$` |
| `-p`, `--pretty`, `--color WHEN` | Force ANSI color with headings and numbers, or select color mode |
| `--colors SPEC` | Customize foreground, background and text styles for one output field |
| `--heading`, `--vimgrep` | Print one heading per visible file or one located row per match |
| `-M N`, `--max-columns-preview` | Omit long lines or show a UTF-8 preview |
| `--field-match-separator`, `--field-context-separator`, `--context-separator` | Change result, context or group separators, including escaped bytes like `\x00` |
| `--max-bytes N` | Search only the first N raw bytes of each input |
| `-m N`, `-q` | Stop after N selected records or report only a status |
| `-A N`, `-B N`, `-C N` | Show N lines after, before or on both sides of each match |
| `--no-context-separator` | Omit the separator between disjoint groups |
| `--stop-on-nonmatch` | Stop at the first gap after a run of selected records |
| `-c`, `--count-matches`, `--include-zero` | Count records or hits, optionally displaying zero |
| `-H`, `-I`, `-0`, `-l`, `--files-without-match` | Label, hide label, separate with NUL, list matching or nonmatching input |
| `-a`, `--binary`, `--crlf`, `--null-data` | Print raw text, search discovered binary files, recognize CRLF, or split at NUL |
| `--files`, `--hidden`, `-L`, `--one-file-system` | List paths, include hidden entries, follow symlinks, restrict device crossings |
| `-g GLOB`, `-G GLOB`, `--iglob GLOB` | Ordered include and exclude rules, optionally ignoring ASCII case |
| `-t NAME`, `-T NAME`, `--type-list`, `--type-add`, `--type-clear` | Select, exclude, list or redefine file types |
| `--ignore-file PATH`, `--no-ignore-files`, `--glob-case-insensitive` | Load or suppress explicit ignores and change glob case handling |
| `--no-ignore`, `-u`, `-uu`, `-uuu` | Disable ignore rules, then also include hidden and binary files |
| `-d N`, `--max-filesize N[K\|M\|G]` | Limit depth or file size during traversal |
| `--sort ORDER`, `--sortr ORDER`, `-j1` | Order by path, modification time or access time, single-threaded |

## Matching and streaming

The [regex engine](regex/README.md) supports anchors, alternation,
groups, classes, escapes, word boundaries and greedy or lazy repetitions, including
bounded repetitions. Use `(?R:...)` for CRLF-aware anchors and dot
inside one group, or `(?R)` for the rest of the pattern. This changes
matching only. Output record endings follow the command-line flags.
It scans UTF-8 scalars by default. Use
`--no-unicode` for byte mode. Empty matches advance one byte. Regex
programs must fit in 8,191 instructions. `-P`, `--engine=pcre2` and
`--engine=auto` enable a subset of extended syntax in the Oil matcher,
including fixed-width lookaround and backreferences. No PCRE2 library
is loaded. See the matcher limits before relying on extensions.

`-E` or `--encoding` selects `auto`, `none`, UTF-8, UTF-16LE, UTF-16BE
or a single-byte encoding. Automatic mode recognizes UTF-8 and UTF-16
byte-order marks. With an explicit encoding, a UTF-8 mark is removed
and a UTF-16 mark selects that byte order for the current file.
`--encoding=none` preserves the original bytes. A decoder keeps incomplete
scalars across reads and replaces malformed sequences with U+FFFD.
Binary detection and offsets use the resulting UTF-8 stream.

With `-Eutf-8`, the decoder checks up to 64 ASCII bytes at a time and
checks groups of equal-width multibyte characters in packed words.
If a group fails a check or a read ends inside a character, validation
resumes one character at a time from the start of that group. The
decoder copies valid runs directly to the search window and inserts
U+FFFD for malformed sequences.

Supported single-byte labels include Windows-1250 through Windows-1258,
Windows-874, ISO-8859-1 through ISO-8859-11, ISO-8859-13 through
ISO-8859-16, ISO-8859-8-I, IBM866, KOI8-R, KOI8-U, Macintosh,
x-mac-cyrillic and x-user-defined. Labels are case-insensitive.
For example, `ogrep -Ecp1251 -in мир notes.txt` searches Cyrillic text.
As in ripgrep, `latin1`, `ascii` and `ISO-8859-1` select Windows-1252.
The decoder prepares a 256-entry UTF-8 lookup table once for the chosen
code page and reuses it across files.

`--max-bytes N` takes a decimal byte count. The budget starts over for
each input and includes any byte-order mark. A cutoff acts like EOF,
even in a partial record or encoded character. A zero budget searches
each path as an empty input. This option leaves file discovery unchanged.

With `-U`, patterns that can cross a line boundary or use whole-input
anchors read through EOF before matching. This mode accepts up to
4,000,000 decoded bytes per input. It also handles lookaround,
backreferences and non-LF record endings. For ordinary LF input, a
pattern confined to one record still streams and `-c` counts each
selected line once. Combining `-Uov` with `\A` or `(?-m)^` can print
additional inverted lines compared with ripgrep.

Output preserves physical line numbers and the start of each matched span.
A transformed record or multiline group must fit in 4 MiB, including its
terminator. Adjacent rewritten lines have their own rendered numbering.
Length-changing replacements can change columns and offsets for `-o` on
that row. The original input files are never modified.

Use `--color=always` or `--color=ansi` to color matches, filenames and
numeric fields when piping to a terminal or pager. The freestanding
runtime has no terminal detection, so `auto` and `never` both give plain
output. `-p` sets color, headings and line numbers together. Each can
be overridden later. Color uses the ordinary matcher and reuses the
plain output window to mark spans, so escapes do not affect offsets,
trimming or preview width. Long-line omission counts can differ when
a multiline match spans rows or replacements collapse multiple hits
onto the same byte.

Repeat `--colors` to change one attribute at a time. For example,
`ogrep -p --colors match:fg:cyan --colors line:style:bold foo`
prints cyan matches and bold green numbers. Use the field names `path`,
`line`, `column` (also byte offsets), `match`, and `highlight` (the rest
of a matching row). Use `FIELD:none` to clear a field. For `fg` or `bg`,
supply a standard ANSI color name, a palette index, or comma-separated
RGB components in decimal or `0x` hex. Numeric values range from 0 to
255. Styles are `bold`, `italic`, `underline` and `intense`. Prefix a
style with `no` to switch it off. Color settings alone do not enable ANSI.

The packed scanner checks case-sensitive, unanchored literals of 1–32
bytes. It locates candidate bytes or adjacent pairs and compares up to
four masked words. When candidates are frequent it switches to checking
64 starting positions at once. Before checking a large span it can
skip to the first possible match by searching for the literal's last
pair of bytes. This helps when many words share a common prefix. For
spans and occurrence counts it also checks the literal's first pair
in case the suffix is common. Subtracting the hit mask from the
delimiter mask marks each matching record once, including records with
multiple hits. A pending match and up to 31 bytes of unfinished input
carry across reads. The general matcher uses a Knuth–Morris–Pratt
failure table and a record index.

When a literal has no nonempty proper prefix that is also a suffix,
matches cannot overlap. For unlimited `--count-matches` and `-oc`, the
scanner can count these hits in complete records directly. It checks
separated candidates up to eight bytes long with a word comparison
and uses masks for longer literals, false prefixes and dense matches.
Plain `-Fo` can reuse the count because each match prints the same bytes.
It builds one terminated match and copies it repeatedly into the output
buffer. An incomplete row waits for its terminator or EOF.

A pattern like `aba` in `ababa` needs the ordinary matcher to count
just one hit. Options such as `--column`, color and replacements still
use masks to discard misses, then recover exact spans on matching
rows. Inversion, context, finite limits and `--stop-on-nonmatch` keep
record-by-record selection.

Line-count reads use up to 256 KiB. For two- to eight-byte literals the
scanner can split a block at a record boundary and interleave two
independent searches on one thread. Each pair of complete matches
advances both cursors. A partial match, a false prefix or very frequent
matches return the remaining spans to the ordinary scanner. Small limits
and inverted searches keep input order.

For separated matches, the scanner can locate both record ends in
64-byte windows before and after a literal. If either boundary is out
of reach, scanning resumes from the last complete record. Line numbers
and offsets use packed pairs of decimal digits. Up to seven digits and
the separator fit in one store, with longer fields supported through
the full range of a `u64`.

Simple line output stages up to 4 KiB of an unfinished row before a
page boundary so successive reads reuse the same memory. It reads up to
256 KiB for ordinary matching lines and up to 64 KiB for long records,
inverted searches, directory walks and finite limits. It batches selected
rows with their line numbers and offsets and flushes before reading
again. The general reader uses 4 KiB blocks. It retains unfinished records and pending before-context
when it compacts the input window. Empty patterns, short reads, UTF-8
BOMs, final records without a newline and binary offsets have separate
test cases.

Plain line counting, quiet mode and listing support unbounded record lengths
when the literal is nonempty, case-sensitive and unanchored. For example,
`-Fc needle` and `-Fvc needle` never need to save a full record.
`-oc` and `--count-matches` retain the 4,000,000-byte record limit.
Direct occurrence counts and batched `-Fo` read up to 256 KiB of raw
input from explicit files and stdin. Transcoded input keeps reads of
up to 64 KiB for direct counts and 4 KiB for `-Fo`. Directory walks
and other occurrence counts use the general 4 KiB reads.
A finite match limit combined with after-context also uses this reader.

An explicit `-A` or `-B` overrides `-C` for that direction, regardless of
argument order. Overlapping groups share their output rows. The history
ring holds up to 4,096 before-context records. During compaction their
contents plus the unfinished row must fit within 4,124,672 bytes. Longer
inputs work as long as each retained window fits. A finite `-m` still
allows hits in its last after-context window, without extending it again.
Some inverted combinations of `-m`, `-B` and `--stop-on-nonmatch` can
differ from ripgrep near that limit.

The pattern and replacement limits are each 8,192 bytes. A combined
pattern includes the grouping and escapes needed for ordered alternatives.
Each pattern file must fit in 8,192 bytes and contain no NUL bytes.
The general reader accepts up to 4,000,000 bytes per record, excluding
the LF or NUL terminator. Earlier output may already have been written
when a later record exceeds the bound. Single-line mode streams input
without an overall file-size limit. Option and literal setup can be
expensive on long arguments because the seed reads bytes by index.

The timing of binary notices and the first inverted run with
`--stop-on-nonmatch` can differ from ripgrep when blocks split differently.
Use `-a --encoding=none` for raw text or `--null-data` to split at NUL.

## Paths and limits

[Directory walks](paths/README.md) are single-threaded.
By default each root is processed in argument order and each directory
in filename order. Use `--sortr path` to reverse filenames within each
directory. Use `--sort none` to keep the filesystem's directory order.
The aliases `--sort-files` and `--no-sort-files` select `path` and `none`.
The last sorting option wins.

`--sort modified` and `--sort accessed` order files across all roots and
input lists, oldest first. Use `--sortr` for newest first. Equal timestamps
keep discovery order. An explicit stdin operand comes last for ascending
time and first for descending time. Time sorting collects paths and
timestamps before searching, so reading a file cannot change its place.
The index and packed names share up to 694,304 cells with input lists.
Exhausting this space returns status 2. Creation time is unavailable.

Recursive searches skip hidden entries, ignored files and binary inputs
by default. Explicit files are searched directly.
Use `--no-ignore-parent`, `--no-ignore-dot`,
`--no-ignore-vcs`, `--no-ignore-exclude`, `--no-require-git` or
`--ignore-file-case-insensitive` to adjust ignore handling. Parent
rules are limited to named relative ancestors under the current directory.

Use `-G GLOB` or `--glob-not=GLOB` to exclude paths. It toggles a leading
`!` before applying ordinary `-g` rules. For example, `-G '*.log'` excludes
logs and `-G '!*.log'` selects logs. Quote wildcards for the shell.

Use `--in FILE` for a path per line (LF or CRLF) or `--in0 FILE` for
NUL-delimited paths, including names with embedded newlines. The last
path may omit its terminator. Lists expand in command-line order among
explicit paths, retaining duplicates and spaces. Pass `-` as the list
source to read stdin. Stdin can supply patterns, paths, or search data
only once. All lists are read before searching, and the expanded search
must have at least one path. Up to 1,024 list sources share 512 KiB of
raw input and a limit of 8,192 expanded paths, counting explicit paths.
Each listed name is limited to 4,095 bytes.

The parser accepts 4,096 positional arguments, 1,024 pattern sources and
1,024 combined glob, ignore-file and type options.
Individual glob strings and walked paths are limited to 4,095 bytes.
Directory entries and ignore rules share 800,000 cells along the active
path. Expanded globs use at most 80,000 cells.
Path snapshots share the seed's 8 MiB string arena. Very large trees may
return status 2. Folder search does not attempt full ripgrep compatibility
for ignore syntax, external configuration, Unicode or diagnostics.

## Verification

Run `./verify.sh` with Bash, Python 3 and ripgrep installed. Each available
compiler checks and builds the full tool with `--must-use --strict-borrows`.
Both targets get ELF checks. On Linux x64 set `QEMU_AARCH64` to
a user-mode emulator to run the ARM64 compiler and executable, and compare
both compilers' builds byte for byte. On ARM64 use `QEMU_X86_64`.

The test compares exact stdout and statuses with `rg --no-config -j1`,
adding `-F` for the literal suite and explicit path sorting for tree cases.
Diagnostic wording differs. Set `RG` to select a reference binary and
`OGREP_MIXED=2500` to extend the seeded combinations. The target is
ripgrep 16. For older releases the mixed cases avoid changed behavior
for NUL-delimited line anchors and inverted passthru at the match limit.
The verification script also runs traversal checks. With an emulator it
runs the standalone regex checks using both compilers. Run
`python3 regex/verify.py --oracle` to add seeded generated patterns.
Run `python3 bench/standalone_parity.py --tool ogrep --gaps` from the
repository root for the shared comparison suite. This executable is
separate from the [hosted CLI](../../../tools/ogrep).

For a local timing check, build both revisions with the same seed and
run `python3 compare_counts.py ./ogrep-before ./ogrep-after` from this
directory. It generates the two 500,000-line source inputs from
[bench/run.py](../../../bench/run.py), checks the expected line and
occurrence counts on every run and alternates the order of the builds.
The reported wall times include process startup. The default is one
warmup and eight measured runs per build, summarized by the median.
