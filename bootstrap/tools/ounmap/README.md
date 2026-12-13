# ounmap

Translate file offsets from [compact Oil](../ofmt/README.md#compact-source-for-agent-input)
back to the original source. The Linux executable is written in Oil. It
validates all three files before reporting any locations.

```text
ounmap [--expect-input SHA256] ORIGINAL COMPACT MAP BYTE [BYTE ...]
ounmap [--expect-input SHA256] --all REPORT ORIGINAL COMPACT MAP
ounmap --help
```

For `oil check --json`, select the three files for the diagnostic's `file`
and pass its **file-relative `byte`**. An imported file needs its own map.
The compiler's `combinedByte` includes preceding modules and their LF
separators. To reconstruct that field, add the original sizes of all
preceding modules in compiler order, plus one byte per separator, to the
returned `byte`.

## Example

Run in Bash from the repository root on Linux x64. On Linux ARM64 use
`bootstrap/seeds/oil-linux-arm64` to build the formatter. The build script
defaults to the host and accepts `linux-x64` or `linux-arm64` after the
output path to select a target. Use fresh output paths for both builds.

```bash
dir=$(mktemp -d)
bootstrap/tools/ounmap/build.sh "$dir/ounmap"
bootstrap/seeds/oil-linux-x64 build bootstrap/tools/ofmt/{io,lex,groups,layout,main}.oil -o "$dir/ofmt"

printf 'x //why\n + y' > "$dir/original.oil"
sha=$(sha256sum < "$dir/original.oil")
"$dir/ofmt" --compact < "$dir/original.oil" > "$dir/compact.oil"
"$dir/ofmt" --compact --json < "$dir/original.oil" > "$dir/map.json"
"$dir/ounmap" --expect-input "${sha%% *}" "$dir/original.oil" "$dir/compact.oil" "$dir/map.json" 2
```

The compact file contains `x+y` followed by LF. Its `y` at byte 2 maps to
byte 11 of the original, on line 2 at byte column 4. The command exits 0
and prints one JSON line.

```json
{"schema":"oil.unmap.v1","ok":true,"inputBytes":12,"outputBytes":4,"mapBytes":120,"tokens":3,"inputSha256":"793e8959e6ff7ed6b44f73ab20997f65d2fc35eb5fbe2f9096280e2d56c7930c","outputSha256":"4ebebad17a778d395363eb4963e600b80191d6a9f9d52412c329324450261f28","mapped":1,"results":[{"compactByte":2,"mapped":true,"ordinal":2,"inputStart":11,"inputEnd":12,"compactStart":2,"compactEnd":3,"byte":11,"line":2,"column":4}]}
```

## Read a compiler report

Use `--all` to translate up to 32 [independent diagnostics](../../tests/multi/)
from one compact file. Save the exact stdout of a failed
`oil check --json --all`. For example, using the tools built above on x64

```bash
seed=bootstrap/seeds/oil-linux-x64
printf '// sample\nfn a()->unit{bad}\nfn b()->u64{0-1}\nfn main()->unit{true}\n' > "$dir/app.oil"
pin=$(sha256sum < "$dir/app.oil")
"$dir/ofmt" --compact < "$dir/app.oil" > "$dir/small.oil"
"$dir/ofmt" --compact --json < "$dir/app.oil" > "$dir/app.map"
status=0
"$seed" check --json --all "$dir/small.oil" > "$dir/issues.json" || status=$?
test "$status" = 2
"$dir/ounmap" --expect-input "${pin%% *}" --all "$dir/issues.json" "$dir/app.oil" "$dir/small.oil" "$dir/app.map"
```

The three compact offsets 13, 30 and 36 map to original bytes 23, 41
and 48. The output has the same schema as the numeric command. Pair
`results[i]` with `diagnostics[i]` to keep each message and code. The
compiler can visit functions out of source order.

The report must be a regular file of at most 1 MiB containing one
LF-terminated `oil.check.v1` failure in the compiler's field order.
Each diagnostic must have the exact UTF-8 spelling of the `COMPACT` path,
`combinedByte` equal to `byte`, and line and byte column consistent with
the compact file. Use the same path argument for checking and lookup.
An empty array, a success report, I/O errors, detail fields, mixed file
paths or any bad row invalidate the whole batch. For imports or multiple
files, group the file-relative offsets by file and use the numeric command.

For [`oil check --json --detail`](../../tests/call-diagnostics/), use the
numeric command for each file-local span. Pass `byte` and `endByte - 1`
for a nonempty span, then add one to the second mapped byte to recover
the exclusive end. Mapping `endByte` directly can include a comment or
whitespace before the next token. For an empty span, map `byte` once and
use it for both ends. Translate the nested `declaration` with its own
file's map.

The compiler report carries no source hash. A stale report can have
plausible coordinates for different content at the same path. Keep the
report with its exact snapshot and the pin saved when compacting.

## Map and source identity

Keep the **exact bytes** emitted by `ofmt --compact --json` on the same
snapshot that produced the compact file. For the example the map is

```json
{"schema":"oil.compact.v1","ok":true,"inputBytes":12,"outputBytes":4,"tokens":[[0,0,1,0,1],[1,9,10,1,2],[2,11,12,2,3]]}
```

The wire format requires the fields in this order, `ok` equal to `true`,
unsigned decimal integers without leading zeros, no extra whitespace or
fields, and exactly one trailing LF. Reordering keys, pretty-printing or
changing the line ending invalidates the file.

Each row is `[ordinal,inputStart,inputEnd,compactStart,compactEnd]`. Ordinals
and byte offsets start at zero within each file. Ends are exclusive. The
rows follow the compiler's tokens, so `..=` has three rows. For a byte
inside a token, the original offset is `inputStart + compactByte - compactStart`.
Repeated spellings are distinguished by ordinal and span. The tool checks
all token bytes, separators, sizes and rows, including those after the last
requested byte. A changed token in only one file or a shifted span fails
validation.

In [interpolated strings](../../tests/native-interpolation/), spaces and
`//` inside literal text map back to the same bytes. Spaces between tokens
in an expression can disappear during compaction. Each expression token has
its own row, including both colons in a qualified variant. The
[formatter's map format](../ofmt/README.md) describes the rows for
doubled braces and empty strings.

The map stores positions without a source digest. Different inputs can
produce identical compact bytes and maps. For instance, replacing ` // a\n`
between two words with six spaces preserves both spans but changes the
second word's line. Changing a token to one of equal length in both files
can also leave the map unchanged. Without a pin the tool reports locations
in the supplied original, which may differ from the earlier snapshot.

Save the SHA-256 of the original when compacting and supply it later via
`--expect-input` as 64 lowercase hexadecimal digits. Recomputing the pin
from a possibly edited file at lookup time loses this protection. A mismatch
returns `input_digest`. Regenerate the compact file, map, pin and diagnostics
together after edits. The tool cannot establish which compact file produced
an offset supplied by the caller.

## Results and limits

Pass 1 to 256 offsets, each one to seven decimal digits. The response
preserves the order and duplicates. `tokens` counts map rows and `mapped`
counts successful requests. Hashes and file lengths include any line endings.
Original lines and byte columns start at 1. Only LF starts a new line.
Tabs and each byte of a multibyte character count separately.

| Exit | Meaning |
| --- | --- |
| 0 | Every byte is inside a token, or `--help` printed usage. |
| 1 | The inputs validated and at least one request is a gap or EOF. The report has `ok:true` and includes all results. |
| 2 | Invalid arguments, file error, malformed source, inconsistent files or failed pin. The report has `ok:false` and no results. |

A separator space or the final LF has no source token. EOF is exactly
`outputBytes`. Neither position has a unique original location, so no
neighboring token is chosen. Adding offsets `3 4` to the example appends
these entries to `results` and changes the exit status to 1.

```json
[{"compactByte":3,"mapped":false,"reason":"gap"},{"compactByte":4,"mapped":false,"reason":"eof"}]
```

Errors go to stdout as one JSON line. For example, a malformed or stale
map can yield

```json
{"schema":"oil.unmap.v1","ok":false,"error":{"code":"map"}}
```

Codes include `usage`, `report`, `offset`, `out_of_range` (past EOF), `open`, `stat`,
`not_regular`, `size_limit`, `read`, `nul`, `lex`, `groups`, `compact`, `map`
and `input_digest`. The formatter's `lex` and `groups` errors also include
`message` and an original `byte` inside `error`.

Use regular files. Each source is limited to 2 MiB and must be free of NUL
bytes. The original must pass the formatter's lexer and delimiter checks,
including its limits of 1,048,576 tokens counting comments and 2,048 nested
pairs. Fragments are allowed. Map files may contain up to 88,080,512 bytes
and are read in 64 KiB blocks.

## Verification

Run `bootstrap/tools/ounmap/verify.sh` with Bash and Python 3.10 or later.
The script checks strict borrows and must-use results, checks both Linux
targets' ELF layouts and runs native tests. Set `QEMU_AARCH64` on Linux x64
or `QEMU_X86_64` on Linux ARM64 to a user-mode emulator path to run both
suites and compare the two seeds' builds byte for byte.

The suite checks token interiors against an independent lexer and translates
12 fresh seed diagnostics including imports. It also rebuilds the compiler
from [oil.oil](../../oil.oil) to run the original and compact
[array example](fixtures/arrays.oil), locate field errors inside `array_with`
and `array_get`, and check argument and parameter spans from `--detail`.
It compares `--all` results with numeric queries and direct compiler reports
in dependency order, checks the 32-error limit, and tests malformed reports,
invalid files, source pins, gaps, EOF and a streamed map larger than 32 MiB.
