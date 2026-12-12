# Freestanding otr

Translate, delete or squeeze bytes from stdin to stdout. The executable
uses Oil and Linux system calls, with no runtime dependency on an installed
`tr`.

From the repository root, choose a new output path and run

```sh
bootstrap/tools/otr/build.sh out/otr linux-x64
printf 'a cab\n' | out/otr 'a-z' 'A-Z'
bootstrap/tools/otr/verify.sh
```

Both Linux x64 and Linux ARM64 are supported. Omit the target for the host.
Verification builds both images, checks their ELF headers and compares the
native executable with GNU `tr` under `LC_ALL=C` using Python 3. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to test both targets.
Use `OTR_MIXED=5000` to increase the number of seeded operand combinations.
The tests also check full input buffers, invalid operands, the expansion
limit, directory reads and writes to `/dev/full`.

## Usage

`otr [-t] [--] STRING1 STRING2` maps bytes at corresponding positions.
The last mapping for a repeated byte wins. A short target repeats its last
byte unless `-t` or `--truncate-set1` truncates the source. Extra target
bytes do not affect translation. Use `--` before a source beginning with a dash.

Ranges such as `a-z` and `\000-\377` expand in ascending byte order. Escape
a literal dash with `\-`. Operands accept `\a`, `\b`, `\f`, `\n`, `\r`, `\t`,
`\v`, `\\` and one to three octal digits following a backslash. If the third
digit would overflow a byte, it starts the next token. Other escapes quote
the following byte. A trailing backslash stands for itself. This tool omits
GNU warnings for trailing backslashes and ambiguous octal escapes.

Each operand may occupy up to 131072 bytes before expansion, subject to
the operating system's argument limit, and up to 1 MiB after expansion.
Input can contain any bytes, including zero, and has no total size limit.
The program processes up to 128 KiB per read. It exits 0 on success or 1
for usage errors and reported I/O failures. Diagnostic text differs from GNU.

For ASCII case conversion, the program checks the complete byte table and
then processes eight bytes at a time with two packed comparisons. All
other translations use a direct table lookup per byte.

## Deletion and complements

`otr -d STRING1` or `otr --delete STRING1` removes each byte in the
operand. Use `-c`, `-C` or `--complement` to replace the first operand
with all absent bytes in ascending order before deletion or translation.
Options can be combined and must precede the operands.

```sh
printf 'abc123def456\n' | out/otr -d '0-9'
printf 'abc123def456\n' | out/otr -cd 'a-z\n'
```

For a single ascending ASCII interval, the program identifies matches in
groups of eight bytes. A table for the 256 possible match masks selects
surviving bytes for shifts by one, two and four places. Partial words and
other deletion sets use a per-byte lookup. Both compact the input in place.

## Squeezing runs

`otr -s STRING1` collapses consecutive copies of a selected byte to one.
The long option is `--squeeze-repeats`. With two operands, translation
runs first, then squeezing uses all of STRING2, including any excess bytes.
Use `-ds STRING1 STRING2` to delete from STRING1 before squeezing STRING2.
The previous byte carries across reads even when deletion empties a block.

```sh
printf 'a\t   b\n' | out/otr -s '\t ' ' '
printf 'a1a2abbb\n' | out/otr -ds '0-9' 'ab'
```

## C locale character classes

Class names are `[:alnum:]`, `[:alpha:]`, `[:blank:]`, `[:cntrl:]`,
`[:digit:]`, `[:graph:]`, `[:lower:]`, `[:print:]`, `[:punct:]`,
`[:space:]`, `[:upper:]` and `[:xdigit:]`. They expand in ASCII order.
The program always works with bytes and ignores locale settings.

```sh
printf 'Oil\n' | out/otr '[:lower:]' '[:upper:]'
printf 'a 1\tb!\n' | out/otr -cd '[:alpha:]\n'
```

In translation targets, only upper and lower classes are allowed. Each
paired class must align with an upper or lower class in the source unless
using `-c`. A final class cannot supply implicit padding. A complemented
source containing a class must translate all selected bytes to one byte.
These restrictions do not apply to the squeeze set following `-ds`.

The interval deletion path also covers ordered classes such as `[:digit:]`.
For one deleted run in a word, it loads the surviving suffix at its final
alignment and joins it with the prefix. Multiple runs use the shift tables.

## Repeats and equivalence

`[c*n]` expands to n copies of byte c. Counts beginning with zero use
octal. A zero or omitted count marks a variable repeat such as `[x*]`.
Only one can appear, in a translation target. It expands by the amount
needed to match the source length after including the suffix. When the
other target bytes already cover the source it expands to zero bytes.

```sh
printf '0123456789\n' | out/otr '0-9' 'a[x*]b'
printf 'aabbbcc\n' | out/otr -s '[=b=]'
```

In the C locale `[=c=]` represents just c and may appear in a source or
in the squeeze set following `-ds`. A repeat exceeding the expanded size
limit fails before input is read, even when excess target bytes would
otherwise be ignored. The supported options are listed by `--help`.
GNU long-option abbreviations and locale-specific collation are unsupported.
