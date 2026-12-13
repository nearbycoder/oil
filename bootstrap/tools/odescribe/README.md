# odescribe

Inspect a local Linux Oil compiler without running it. A single
freestanding Oil executable reads either Linux seed, including a copy for
the other CPU. The compiler file only needs read permission. No companion
inventory, source tree, emulator or map is needed for a query.

## Try it

From the repository root on Linux x64 or ARM64, choose a new output path.

```sh
tmp=$(mktemp -d)
bootstrap/tools/odescribe/build.sh "$tmp/odescribe"
compiler=bootstrap/seeds/oil-linux-arm64
"$tmp/odescribe" "$compiler" info
"$tmp/odescribe" "$compiler" lookup packed_read
"$tmp/odescribe" "$compiler" allows native stdin
```

Use the path to the installed compiler in place of `$compiler`. The
`lookup packed_read` query returns one row in `builtins`.

```json
{"name":"packed_read","args":["u64","u64"],"returns":"result","needs":["native","stdin"]}
```

To cross-compile the reader, pass `linux-arm64` or `linux-x64` as the
second argument to [build.sh](build.sh). To select the compiler used to
build it, set `OIL_SEED`. A direct build with a current seed also works.

```sh
bootstrap/seeds/oil-linux-x64 build --strict-borrows --must-use bootstrap/tools/odescribe/main.oil -o "$tmp/reader"
```

## Queries

Run `odescribe COMPILER [QUERY]`. Each invocation writes one compact,
newline-terminated `oil.describe.v1` JSON object to stdout. Queries are
case-sensitive. No path, timestamp or reader CPU appears in the reply.

| Query | Selection |
| --- | --- |
| `info` | Metadata and limits only |
| `list` or no query | Every signature |
| `lookup NAME` | Exact name, including all overloads |
| `accepts [TYPE ...]` | Exact positional argument list, zero to three types |
| `returns TYPE` | Exact return type |
| `requires EFFECT ...` | Needs every listed effect, possibly more |
| `allows [EFFECT ...]` | Needs only effects in this set |

For example, `requires native stdin` includes `stdin_seek` and
`allows native stdin` excludes it because it also needs `fs`.
Repeated effects and their order have no effect on the result.
`allows` with no arguments selects pure builtins. `accepts` with no
arguments selects zero-argument builtins. Use the signature spellings
`u64`, `i64`, `bool`, `bytes`, `unit`, `slice` and `result`. The last means
`result<u64, u64>`. These are declared types. Call-site proofs, borrow
restrictions and runtime constraints such as workspace offsets still apply.

Success exits 0 with `ok:true`. The fields `target` and `targets` identify
the inspected compiler's default target and supported build targets.
`capabilities` follows ascending effect bit order. `registered` counts
actual builtin descriptors. `signatures` also includes overloads.
All queries except `info` include `builtins` and the matching signature
`count`. Rows follow the [inventory format](../../agent/README.md), sorted
by name and then `aliasOf`. Keep both rows for `print` and `write`. Compilers
with signed output lower an `i64` argument to the existing `u64` writer.
That conversion adds no registration or alias row. Syntax such as `ok`,
`err` and `range` and library functions are outside this table.

A valid filter may return an empty array. A missing exact name exits 2
with a single error object.

```json
{"schema":"oil.describe.v1","ok":false,"error":{"code":"unknown_name"}}
```

Other error codes are `usage`, `unknown_type`, `unknown_effect`, `io` (open
or read), `image_too_large`, `invalid_image` (ELF layout or size) and
`unsupported_compiler` (unrecognized or inconsistent compiler structures).
Decoding and query validation finish before any success output.

## Reading the limits

The `limits` object reports integer budgets from the inspected image.
The current Linux seeds have 106 registrations, 110 signatures
and ten effects.

| Fields | Current values and accounting |
| --- | --- |
| `sourceBytes` | 4,194,304 combined input bytes including separators |
| `tokenSlots`, `functions` | 1,048,576 slots and 16,384 descriptors, both including registrations. EOF uses another token. This leaves 1,048,469 user tokens and 16,278 user functions before map or model overhead. |
| `imageBytes` | 16,777,216 bytes including the ELF headers, generated runtime and literals |
| `importFiles`, `importPathBytes`, `mapInputs` | 2,048 files in an import graph, 4,095 bytes per import path, 2,048 mapped inputs. Plain explicit bundles without imports or maps can contain more files. |
| `constants`, `constantDepth` | 2,048 module constants and 512 constant-expression frames |
| `argumentWords`, `localSlots`, `signatureRanges` | 16 argument words before extra tag slots, 64 live slots per function and 8,192 restricted signature entries shared across the program |
| `records`, `recordFields`, `enumVariants`, `typeParameters` | 256 shared record and enum descriptors, eight fields per record, eight variants per enum, four generic parameters per declaration |

Budgets interact. Use [check --json](../../README.md#diagnostics-for-agents)
for actual consumption. A statement map uses spare token slots and generated
model functions also consume these budgets.

## Decoder scope

[image.oil](image.oil) reads up to 16 MiB plus an overflow probe. It checks
the two-segment, sectionless Oil ELF64 layout and recognizes the current
x64 and ARM64 encodings for immediates, branches, frames and string literals.
The reader uses the ELF machine field even when the filename is misleading.

[inventory.oil](inventory.oil) locates the compiler's builtin registration
helpers and walks complete registration groups through the calls in
`runtime()`. It checks call destinations and argument cleanup, reads type
names from the scalar diagnostic writer, follows the capability parser's
bit assignments and resolves the two overload pairs in `callee()`. It checks
the optional `i64` type guard and requires the corresponding output
diagnostic, supporting both the earlier and signed dispatchers.
For fixed arrays it follows the type guard, validates the range of
one to eight words and checks the bracket and length writes. A registration
can use code 8 only if the image declares `i64`. Oil 0.4.1 uses it for
`cell_i64` and `put_cell_i64`.
[limits.oil](limits.oil) reads the comparisons and constants near compiler
diagnostics and checks the driver's target choices.

This is a decoder for the current self-hosted Linux compiler layout.
A change to code generation, function order, diagnostic strings, dispatch
or the type encoding can require a reader update. It accepts up to 64
registration groups before `runtime()`, 1,024 rows including overloads,
32 capability bits and 127-byte ASCII identifiers. It does not handle
Mach-O, the hosted compiler or arbitrary ELF programs. Structural checks
cannot authenticate a compiler or detect every change to its behavior.
Use trusted checksums separately for provenance.

## Verify

```sh
bootstrap/tools/odescribe/verify.sh
QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tools/odescribe/verify.sh
```

The first command builds both reader targets and exercises both decoders
on the host. With a local emulator the second also runs the other seed
and reader, comparing the emitted executables and maps. On ARM64 set
`QEMU_X86_64` instead.

The Python 3 tests use [builtins.json](../../agent/builtins.json) only
as an oracle. They compare every name, overload, argument and return
type, effect filters and error replies. They ask the compiler to check
the extracted calls and reject each missing effect and an unread result.
Temporary compiler builds add a registration, rename a capability and
change an inline effect and input limits. Two separate builds reproduce
the earlier type printers with and without signed integers. Both must
report the earlier declarations without signed cells. Tests reject inconsistent signed type names,
diagnostics, array type guards and lengths. Both original
and changed compilers check inputs exactly at and one byte over the
extracted source limit. Tests also cover malformed headers, truncated
images, broken registrations and duplicate names.
For full-size input boundaries and result analysis run
[limits.py](../../tests/limits.py) and [must-use/verify.sh](../../tests/must-use/verify.sh).
