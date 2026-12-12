# Freestanding ojq

This JSON reader and filter interpreter runs on Linux x64 and ARM64. Oil builds
it directly from Oil source. The executable needs only the Linux kernel.
The general [ojq command](../../../tools/ojq/) still uses libjq for its
larger filter language. The separate freestanding benchmark builds this version.

## Build and use

From the repository root in Bash on Linux x64, use a fresh output path.
On ARM64 substitute `oil-linux-arm64` as the seed.

```bash
cd bootstrap/tools/ojq
../../seeds/oil-linux-x64 build --must-use --strict-borrows ../../lib/ascii.oil \
  ../../lib/utf8/unicode/{category,classify,fold_data}.oil ../oawk/number.oil \
  scan.oil read.oil output.oil query.oil contracts.oil builtins.oil \
  regex.oil stream.oil expression.oil main.oil -o ./ojq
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
| `-R`, `--raw-input` | Consume text lines instead of JSON values. |
| `-s`, `--slurp` | Collect inputs in an array, or as one string with `-R`. |
| `-n`, `--null-input` | Evaluate once with null, with explicit reads through `input` or `inputs`. |
| `-a`, `-S` | Emit ASCII escapes or sort object keys recursively. |
| `--indent N`, `--tab` | Indent with zero to seven spaces or one tab. |
| `-f`, `--from-file` | Read the filter from a file. |
| `--arg`, `--argjson` | Bind a named string or JSON value. |
| `--rawfile`, `--slurpfile` | Bind a named file's text or an array of its JSON values. |
| `--args`, `--jsonargs` | Add positional string or JSON values to `$ARGS.positional`. |
| `-L DIR` | Search a directory for local jq modules and JSON imports. |
| `--stream` | Emit path and value events while parsing the input. |
| `--stream-errors` | Include parse errors as message and path events. |
| `--seq` | Read JSON text sequences and prefix JSON outputs with record separators. |
| `--unbuffered` | Flush each result immediately. |

## Expression filters

Three examples use the same [request log](examples/events.jsonl).
The [report](examples/report.jq) groups records by path and lists visitors.
The [summary](examples/summary.jq) uses `reduce inputs` to count requests
and tagged requests. The [redaction filter](examples/redact.jq) defines a function
and updates the visitor and tags in each record before printing it.

```sh
./ojq -sc -f examples/report.jq examples/events.jsonl
./ojq -nc -f examples/summary.jq examples/events.jsonl
./ojq -c -f examples/redact.jq examples/events.jsonl
./ojq -r --arg path /docs 'select(.path == $path) | .user.name' examples/events.jsonl
./ojq -sc '[.[].tags[]? | ascii_downcase] | unique' examples/events.jsonl
./ojq -c --stream 'select(length == 2 and .[0][-1] == "path") | .[1]' examples/events.jsonl
printf '%s\n' '[3,8,9]' | ./ojq -c 'map(select(. > 4)) | add'
```

The summary prints this single JSON value.

```json
{"requests":3,"tagged":2,"paths":{"/docs":1,"/status":1,"/home":1}}
```

The filter compiler supports pipelines, branching, dynamic keys, slices,
string interpolation, destructuring, named filters and lexical variables.
Definitions can capture other filters, accept multiple results per parameter
and overload a name by argument count. The compiler resolves scalar builtins
and literal formats such as `@uri` to numeric instructions once per call site.
A local definition with the same name and argument count still takes precedence
at runtime. Dynamic `format($name)` calls look up each result at runtime.
As in jq, the first NUL byte terminates a format name.

Use `try … catch` to handle runtime errors. Uncaught errors go to stderr.
`halt_error` exits with the supplied status and prints a raw string or compact JSON.

In `.a.b?`, only the lookup of `b` is optional. On `{"a":1}` it emits
nothing, on `{}` it emits `null`, and on `[]` the lookup of `a` raises an
error. Use `(.a.b)?` to suppress errors from the whole path. A subscript
such as `.a[.key]?` still reports errors from evaluating `.key` or `.a`.

When a simple selector hits an incompatible value, `ojq` emits a `J408`
diagnostic for that input and continues with the next JSON value. Earlier
output stays visible. For example, `printf '[]\n{}\n' | ./ojq -ce '.a.b?'`
prints `null` and exits 1. Reversing the inputs still prints `null` and
exits 5 because the last input fails.

Collection filters include `map`, `select`, `group_by`, `sort_by`, `INDEX`,
`JOIN`, `walk`, `pick` and `combinations`. Stream operators include `first`,
`last`, `nth`, `skip`, `limit`, `isempty`, `IN` and `add`. Use nonnegative
integer counts with `skip` and `limit`. For iteration, use `range` with an optional
step, `while`, `until`, `recurse`, `reduce` or `foreach`. Updates include
`|=`, `setpath`, `delpaths` and `with_entries`. See [the builtin tests](tests/builtins.py)
for scalar operations, conversions, UTC dates and output formats. The
[regular expression tests](tests/regex.py) cover matching, captures and
substitutions with arbitrary replacement filters.

`sort` and `sort_by` preserve input order among equal keys. For example,
`[1.00, 2, 1] | sort` produces `[1.00, 1, 2]`. `unique_by` keeps the first
item in each group. `min_by` chooses the first minimum and `max_by` the
last maximum. A key filter runs once per item. When it emits multiple
values, they are compared as an array in emission order.

Use `*` to repeat a string in either operand order. A negative count
produces null and a positive fraction truncates toward zero. String `/`
splits on a literal delimiter, with `""` selecting Unicode code points.
For example, `"a,b," * 2 / ","` returns `["a","b","a","b",""]`.

Array subtraction removes all occurrences of any value in the right
array. It compares nested JSON values and preserves the order of the
remaining elements. An array subscript can itself be an array to find
matching positions, including overlaps. For example, `[1,1,1] | .[[1,1]]`
returns `[0,1]`.

Assignments with `=`, `+=`, `-=`, `*=`, `/=`, `%=` and `//=` evaluate the
right filter on the original input. Each result produces a separate
edited document. For example, `(.a,.b) //= .default` fills missing,
null or false fields, preserving zero and empty strings. The `|=`
operator evaluates its filter on each selected value instead.

Scalar builtin arguments can produce multiple results. For example,
`[has(("x","y"))]` tests two keys, and `[pow((2,3);(3,4))]` returns
`[8,27,16,81]`. Each result of the second argument starts a new
evaluation of the first in `pow`, `atan2` and `setpath`.

`if` evaluates one branch per condition result, on the original input.
Likewise, `and` and `or` short-circuit independently for each left
result. For example, `[(false,true) and empty]` returns `[false]`.

`strftime` accepts Unix seconds or a broken-down UTC array like the
result of `gmtime`. For example, `1609459200 | strftime("%G-W%V-%u")`
returns `"2020-W53-5"`. Dates use UTC and English names. Supported
directives include numeric dates and times, `%F`, `%T`, `%R`, `%j`,
`%a`, `%A`, `%b`, `%B`, `%p`, `%s`, `%z`, `%Z` and ISO week dates.
Locale and timezone settings, padding flags and width modifiers are
unsupported. Unknown directives are copied literally.

`strptime(format)` parses a timestamp into the eight fields used by
`gmtime`. For example, this command groups access log entries by hour.

```sh
printf '%s\n' '29/Feb/2024:07:21:50 +0000' '29/Feb/2024:07:43:09 +0000' |
  ./ojq -Rsc 'split("\n") | map(select(length > 0) |
    strptime("%d/%b/%Y:%T %z") | mktime | strftime("%F %H")) |
    group_by(.) | map({hour: .[0], count: length})'
```

Numeric calendar and clock fields, English month and weekday names,
`%j`, `%p`, `%F`, `%T`, `%R`, `%D`, `%r`, `%c`, `%x` and `%X` are supported.
As in jq on Linux, `%z` and `%Z` consume a zone without shifting the
clock. A remaining suffix that begins with whitespace becomes a ninth
element. Other trailing text and unsupported directives, including
`%s` and week numbers, raise a catchable error.

The evaluator uses bounded stacks for syntax and execution. General filters
materialize intermediate results in the arena. A raw path can process an
unbounded stream of small objects. Explicit `inputs`, including the summary
example, and slurped input must fit in the arena. Even `first(generator)`
and `limit(1; generator)` collect the generator's results before selecting
output. A filter may use at most 1,024 evaluation frames.

An array such as `[.job.id, .job.user, .times[0], "ms"]` can read its
elements directly from the input and compiled literals. This avoids
building intermediate streams for the commas and path steps. The compiler
checks the entire list, including the last element. It accepts `.`, number
and string literals, and static fields or literal subscripts on `.` in arrays of up to
512 tokens. Dynamic elements, path tracking, incompatible input types
and evaluations near the stack or workspace limits use the ordinary
evaluator.

## Streams and modules

For ordinary JSON input the reader checks each complete value before
returning a result. In `--stream` mode it can emit a leaf before seeing the
end of the container. A later parse failure may follow earlier events.
Use `tostream`, `fromstream` and `truncate_stream` to convert or select
event sequences. `--seq` can recover at the next record separator.
Stream mode and explicit input use a separate reader with jq-style recovery.
When adjacent input files lack a separating newline, `input_filename` or
`input_line_number` can differ from jq at their boundary.

Use `include "name";` for local definitions, `import "name" as prefix;`
for namespaced filters or `import "name" as $data;` for JSON. Lookup
supports local files, `-L` search directories and per-import search hints.
Script modules may contain top-level definitions. Transitive imports and
environment search paths are unsupported. Each script and the combined
expanded filter must fit in 4,096 bytes.

## Bounds and diagnostics

- The scanner reads 64 KiB packed pages. The command can release a complete
  object's results before EOF. The next ordinary document reuses the arena.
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
- The strict document reader rejects invalid UTF-8, isolated surrogates,
  leading zeroes, NaN and Infinity. The decimal formatter preserves significant digits
  without binary floating point. Exponents above 1,000,000,000 in magnitude
  keep the input spelling. Extreme values can differ from jq's saturation.
- Option and file errors exit 2. Filter syntax errors exit 3. Invalid data
  or an unsupported runtime operation exits 5. For example, `J204 leading
  zero at byte 1` diagnoses `01`. A parse error leaves earlier complete
  outputs intact. Diagnostics and recovery can differ from jq.
- If writing a stream warning, selector error or filter diagnostic fails,
  ojq stops immediately with status 2, even during `--seq` recovery or
  `halt_error(0)`. With the default signal handling, a broken pipe can
  terminate ojq with `SIGPIPE` before the write returns.
- Arithmetic shares the [software binary64 engine](../oawk/number/README.md)
  with oawk. Small exact integer additions and subtractions avoid conversion.
  Other finite arithmetic uses binary64 rounding and prints the shortest
  round-tripping precision. Computed numeric nodes cache that binary value.
  The document arena can overlap the numeric scratch range at cells
  3,400,000–3,409,999. During arithmetic, the evaluator saves live cells,
  relocates overlapping operands and restores the original data before
  allocating the result. Operations need enough free space for that copy.
- Division by zero and numeric errors are catchable with `try`. Extreme
  values and nonfinite arithmetic have limited support. Transcendental
  functions such as `sin` and `log` can differ from jq in their last digits.
- The regex interpreter allows 16,777,216 work units per filter and explicit
  repetitions up to 100,000. It supports fixed-width lookbehind, POSIX sets,
  Unicode categories and simple case folding. Multi-character case folds and
  many Unicode script predicates remain unsupported.
- Some builtins and argument combinations remain unsupported. A string
  containing NUL in a diagnostic is quoted using JSON escaping.

## Compact scalar ordering

For `ojq -c sort` and `ojq -c unique`, an array that fits on one input
page can be ordered by indexing its original values. The reader first
checks the entire array. Plain ASCII strings use a common prefix and
full comparisons for ties. Numbers with up to nine integer digits and
two fractional digits use exact fixed-point keys. Longer integers use
their length and leading digits. Tied long-integer prefixes require
the general comparator.

Sorting is stable, so equal numbers retain their original spellings in
input order. For example, `unique` on `[1.00,1,0]` emits `[0,1.00]`.
Mixed arrays, split pages, escapes and unsupported number formats
use the ordinary parser. A failed attempt leaves the input cursor at
the beginning of the document.

## Repeated record projections

The first fully parsed object or array can supply a template for subsequent
records. It records the exact syntax and decoded field selection. Paths
with fixed keys or array positions can use packed output for strings and
numbers. This also works for static pipelines such as `.user | .name` and
alternatives like `.user.name // "unknown"` or `.user.name // empty` when
the result is a string or number from the input. A changed array length,
missing value or fallback result returns control to the regular evaluator.
Iteration and computed keys use the ordinary reader.

Top-level comparisons such as `.request.ms >= 50` and `50 > .samples[0]`
can use the same template. The filter must compare a static path with a
numeric literal. The sample identifies the selected number by its node,
so the last occurrence of a duplicate key wins. Short unsigned integers
can be compared directly. Other numeric spellings use the ordinary decimal
comparator, including signed zero, exponents and integers beyond binary64
precision. A changed layout or a nonnumeric field returns to the full
reader. Both true and false results wait for the entire record to validate.

For paths consisting of object keys, a selected field can alternate between
`true`, `false` and `null` within a batch. For shared boolean and null
values, the reader tracks the containing object and the last occurrence
of the selected key. Only a complete match updates the `-e` status.
Numbers are checked for signs, leading zeroes, fractions and exponents.
If a selected number needs formatting, the regular reader and printer
handle the record. Packed scans locate control bytes, non-ASCII bytes,
quotes and backslashes. For JSON output the matcher includes the verified
quotes around plain strings. It uses the regular decoder and printer for
escapes, UTF-8 and strings containing DEL, which jq escapes in JSON output.
ASCII-only and unbuffered output use the ordinary reader throughout.
Every byte must still match the template or the lexical rules. The matcher
emits only after checking the entire record, including the part after the
selected field. A changed key, unsupported value or split token returns
control to the full reader at the original offset. The matcher keeps the
template across a single miss and relearns it on a second consecutive miss.

A template has at most 256 steps. A short literal at the end of the
document is checked alongside the page boundary. The optimization reuses
the existing workspace. It flushes the output batch before a refill, a diagnostic or
a switch back to the regular reader, including on short pipe reads.

## Verify

Run `bootstrap/tools/ojq/verify.sh` from the repository root. The optional
verification tools are Bash, Python 3, GNU coreutils, readelf and jq 1.8.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to test the opposite
architecture. The verifier builds the full command and test programs with
`--must-use` and `--strict-borrows`. It checks both targets' ELF segments
and compares cross-compiled and emulated seed output byte for byte when an
emulator is available. [The compatibility suite](tests/compatibility.py)
compares stdout and exit status against jq for every repository case in
`ojq-filters`, `ojq-options` and `ojq-edge` in isolated directories.
These 158 fixtures cover specific contracts. Additional tests cover error
messages, examples, generated documents, split input and exact limits.
