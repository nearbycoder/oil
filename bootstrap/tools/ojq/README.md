# Freestanding ojq

This JSON reader and field projector runs on Linux x64 and ARM64. Oil builds
it directly from Oil source. The executable needs only the Linux kernel.
The general [ojq command](../../../tools/ojq/) still uses libjq for its
larger filter language. The published benchmark results measure that command.

## Build and use

From the repository root on Linux x64, use a fresh output path. On ARM64
substitute `oil-linux-arm64` as the seed.

```sh
cd bootstrap/tools/ojq
../../seeds/oil-linux-x64 build ../../lib/ascii.oil scan.oil read.oil output.oil query.oil contracts.oil builtins.oil expression.oil main.oil -o ./ojq
./ojq -r .user.name <examples/events.jsonl
./ojq -r .path examples/events.jsonl
./ojq -rc '.tags[-1]' examples/events.jsonl
./ojq -r '.tags[]' examples/events.jsonl
printf '%s\n' '{"a.b":{"":[{"label":"water"}]}}' | ./ojq -r '.["a.b"][""][0].label'
```

The first command prints three names, including the decoded surrogate pair.

```text
Ada
Café "West"
💧
```

An omitted filter defaults to `.`. Use the following path operations.

| Operation | Meaning |
| --- | --- |
| `.name` | Select an ASCII identifier from an object. |
| `.["a.b"]`, `."a.b"` | Match a decoded JSON string, including escapes and NUL bytes. |
| `.[2]`, `.[-1]` | Select a zero-based array element or count from the end. |
| `.[]`, `.rows[].id` | Iterate arrays or object values in insertion order. |
| `.name?`, `.[]?` | Omit incompatible inputs at this step. |

Missing keys and out-of-range indices yield `null`. Dot and bracket paths
can be chained. Duplicate object keys keep their first position with the last
value. Streams may contain multiple JSON values and multiline containers.
When filenames follow the filter, the command reads them in order. Use `-`
to consume stdin among file operands. Subsequent `-` operands see EOF.

| Flag | Behavior |
| --- | --- |
| `-r`, `--raw-output` | Write decoded strings directly, including binary NUL. |
| `-c`, `--compact-output` | Remove indentation from JSON output. |
| `-j`, `--join-output` | Write raw output without line separators. |
| `--raw-output0` | Separate raw results with NUL. Reject a raw string containing NUL. |
| `-e`, `--exit-status` | Exit 1 if the last result is false or null, 4 for no results, otherwise 0. |
| `-M`, `--monochrome-output` | Accept explicit monochrome output. Color is always off. |

## Bounds and diagnostics

- The scanner reads 64 KiB packed pages. It validates all branches of each root
  value before that value produces output. The command can release a complete
  object's results before EOF. The next document reuses the previous arena.
- The filter has at most 4,096 UTF-8 bytes and 256 selectors. Containers
  can nest 256 levels deep. The reader, printer and query engine use
  separate bounded stacks, with the reader and printer sharing frame storage.
- The arena starts at workspace cell 49,152. The remaining 4,145,152 words
  include filter text, decoded strings, number tokens, links and metadata
  for a single document. A plain root string with the identity filter can
  hold 4,145,149 decoded bytes. Many small fields use more space per byte.
  Along an initial sequence of field names, the reader validates unrelated
  fields and reclaims their storage as it goes. A projection such as
  `.user.name` can therefore process a document larger than the arena if
  its selected data and individual discarded tokens fit. Iteration and
  indexing require the selected container to fit in memory.
- Strict JSON rejects invalid UTF-8, isolated surrogates, leading zeroes,
  NaN and Infinity. The decimal formatter preserves significant digits
  without binary floating point. Exponents above 1,000,000,000 in magnitude
  keep the input spelling. Extreme values can differ from jq's saturation.
- Input, query and capacity errors exit 2. The diagnostic includes a stable
  code and zero-based byte offset, or an OS error number for I/O. For
  example, `J204 leading zero at byte 1` diagnoses `01`. Parse errors leave
  output from earlier complete values intact. Query error codes and error
  recovery differ from jq. Arithmetic, user-defined filters, updates,
  pipelines, slicing and general jq expressions are outside this subset.

## Repeated record projections

For raw output paths consisting of object keys, the first fully parsed object
can supply a template for subsequent objects. It records the exact syntax
and decoded field selection. Variable spans accept strings, short unsigned
integers and booleans. Packed scans locate control bytes, non-ASCII bytes,
quotes and backslashes. The regular string decoder handles escapes and UTF-8.
Every byte must still match the template or the lexical rules. The matcher
emits only after checking the entire object, including the part after the
selected field. A changed key, unsupported value or split token returns
control to the full reader at the original offset. The matcher keeps the
template across a single miss and relearns it on a second consecutive miss.

A template has at most 256 steps. The optimization reuses the existing
workspace. It flushes the output batch before a refill, a diagnostic or
a switch back to the regular reader, including on short pipe reads.

## Verify

Run `bootstrap/tools/ojq/verify.sh` from the repository root. The optional
verification tools are Bash, Python 3, GNU coreutils, readelf and jq 1.8.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to test the opposite
architecture. The script cross-compiles both executable targets, checks
the ELF segments and compares emulated seed output byte for byte when an
emulator is available. The tests compare stdout and successful filter
statuses with native jq, check strict errors separately, and exercise a
bounded parser on generated streams and exact limits.
