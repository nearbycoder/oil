# oaddr

Resolve Oil program counters to function names, offsets and source
locations. Read a whole stack from a file or pipe, inspect neighboring
instructions and check saved return addresses. To place breakpoints,
look up statement starts by path, line and optional byte column against a
saved build snapshot. The compiler writes a separate map on request.
Readers on Linux x64, Linux ARM64 and Apple silicon can open all three
targets' maps. Ordinary address lookups need only the map. Both the tool
and the compiler are freestanding Oil.

## Try it

From the repository root on Linux x64, build the reader and use the
Linux seed to generate a map. On Linux ARM64 set `host=linux-arm64`.

```sh
host=linux-x64
work=$(mktemp -d)
dir=bootstrap/tools/oaddr
"$dir/build.sh" "$work/oaddr" "$host"
"bootstrap/seeds/oil-$host" build --map "$work/demo.map" bootstrap/smoke.oil -o "$work/demo" --target "$host"
"$work/demo" test
"$work/oaddr" --image "$work/demo" --functions "$work/demo.map"
"$work/oaddr" --lines "$work/demo.map"
```

To look up the first statement in this example, take its start address
from the second row of the source listing.

```sh
pc=$("$work/oaddr" --lines "$work/demo.map" | awk 'NR == 2 { print $1 }')
"$work/oaddr" --image "$work/demo" "$work/demo.map" "$pc"
```

For the current x64 compiler the result is

```text
0x4045e3	cost+0xb	bootstrap/smoke.oil:2:5
```

Always use addresses from the matching build. The executable is identical
with and without the map. When cross-compiling, change the compiler's
`--target` argument and keep the reader built for the host.

For [Apple silicon builds](../../targets/macos/#optional-source-maps)
use the compiler from `bootstrap/targets/macos/rebuild.sh --maps`.
The checked-in Mac seed can build the reader directly with
`bootstrap/tools/oaddr/build.sh "$work/oaddr" macos-arm64`.

## Commands

```text
oil build --map FILE sources... -o EXE [--target linux-x64|linux-arm64]
oil-macos build --map FILE sources... -o EXE
oaddr [--image EXE] [--load-address BASE] [--json] [--] MAP ADDRESS ...
oaddr --image EXE [--load-address BASE] [--json] --stack FILE [--] MAP
oaddr --image EXE [--load-address BASE] --json --neighbors [--stack FILE] [--] MAP [ADDRESS ...]
oaddr --image EXE --expect SHA256 --source FILE ... [--load-address BASE] [--json] --break PATH LINE[:COLUMN] ... [--] MAP
oaddr [--image EXE] [--load-address BASE] --functions [--] MAP
oaddr [--image EXE] [--load-address BASE] --lines [--] MAP
oaddr --image EXE --snapshot --source FILE [--source FILE ...] [--] MAP
```

* Supply absolute virtual addresses in decimal (1–20 digits) or with
  `0x` or `0X` (1–16 hex digits). Values must fit a u64. For a file offset
  in the Linux RX segment add `0x400000`. Each tab-separated row gives the
  address, `name+offset`, and `path:line:column`. Queries retain their order.
* Mach-O addresses default to the preferred `__TEXT` base `0x100000000`.
  For ASLR pass the actual load address of the image with
  `--load-address BASE`. It applies to queries and listings. Use
  `--load-address 0` to work with instruction file offsets. The reader
  rejects this option for ELF and checks the rebased range for overflow.
* `--functions` lists user functions in address order. `--lines` subdivides
  them at statement starts. Both print four tab-separated fields giving
  start address, exclusive end address, function and location. Lines and
  byte columns start at one. Only LF starts a new line. Backslashes and
  bytes outside printable ASCII in paths become `\xHH`.
* Different files can declare a `private fn` with the same name. The
  reader prints the original name for each. Within a build, use the
  function start address to identify a function and the declaration path
  to find its source. JSON exposes these as `functionStart` and
  `files[declaration.fileIndex].path`.
* `--image` checks executable type, machine, length, a 64-bit FNV-1a
  fingerprint and every mapped function's prologue and epilogue before
  printing. For ELF it checks the entire header and both load segments,
  including the workspace size. For Mach-O it reconstructs the Oil
  image from the instructions and literals. All load commands, segment
  addresses and file offsets, UUID, padding, exports and ad hoc signature
  bytes must match. A stripped or re-signed image can fail
  these checks. They cannot authenticate a map or distinguish builds
  that emit identical code from different paths or source layouts.
* Exit 0 means all queries matched or the listing succeeded. An unmapped
  address prints `??` and `??:0:0` and sets status 1 after all queries.
  Usage errors, input errors and failed checks exit 2 with a diagnostic
  on stderr and empty stdout, including for a malformed last frame. The
  tool validates the entire request before printing results. As with any
  stream, an output failure can leave a prefix.

## Crash stacks

Capture frames from one executable in the order you want them reported.
Use a plain address or `pc ADDRESS` for an instruction pointer. Use
`return ADDRESS` for a saved return address. This looks up the last byte
of the call at `ADDRESS - 1` so a boundary does not move the caller into
the next statement. Zero is invalid for a return address. Only
`--neighbors` checks whether a call actually ends at that address.

For the smoke build above, these commands exercise the file and pipe forms
with the same PC twice. Duplicate frames keep their positions.

```sh
printf 'pc %s\n%s\n' "$pc" "$pc" > "$work/stack"
"$work/oaddr" --image "$work/demo" --stack "$work/stack" "$work/demo.map"
"$work/oaddr" --image "$work/demo" --stack - --json "$work/demo.map" < "$work/stack"
```

* `--stack FILE` requires `--image EXE`. Use `-` for stdin. Supply
  1–8,192 rows, each ending in LF or CRLF. The final newline is optional.
  A tag takes exactly one ASCII space before the number. Blank lines,
  comments, extra fields, NUL, lone CR and surrounding whitespace fail.
  The longest accepted input is 237,568 bytes.
* Do not combine a stack with positional addresses or a listing. The
  default TSV shows the original address and the offset and location
  for the lookup address. JSON gives both addresses explicitly.

## Neighboring instructions

Add `--neighbors` to an address or stack query with `--image` and `--json`.
For example, compare two interpretations of the address where a second
call starts. This example works on both Linux hosts.

```sh
printf 'fn tick()->unit{}\nfn main()->unit{tick();tick()}\n' > "$work/calls.oil"
"bootstrap/seeds/oil-$host" build --map "$work/calls.map" "$work/calls.oil" -o "$work/calls" --target "$host"
second=$("$work/oaddr" --lines "$work/calls.map" | awk 'END { print $1 }')
printf 'return %s\npc %s\n' "$second" "$second" |
    "$work/oaddr" --image "$work/calls" --json --neighbors --stack - "$work/calls.map"
```

The `return` frame selects the first call and reports `callReturn: true`.
The `pc` frame selects the second call. Both retain the same `address`.

* The report uses `oil.neighbors.v1` with the usual address fields.
  Each hit adds `instructions` with `previous`, `current` and `next`.
  Current is the instruction containing `lookup`, even for an interior
  byte. Each instruction gives its `address`, exclusive `end`, lowercase
  hex `bytes` in file order and a boolean `call` for direct or callback
  calls. Neighbors follow contiguous bytes within one function. A missing
  neighbor is null. Inside an inline string or its alignment padding the
  whole `instructions` field is null.
* A mapped `return` also has `callReturn`. It is true only when a decoded
  call ends exactly at the supplied address. False leaves the ordinary
  source mapping and exit status intact. This checks instruction layout
  only. It cannot establish which instructions ran or unwind a stack.
* This mode recognizes the current Oil compiler's x64 and ARM64 output.
  It indexes instruction starts once per batch and checks each statement
  starts on one. Unsupported layouts, an unaligned Mach-O load address or
  a combined image and map over 24 MiB fail before output. The usual
  `--expect` and `--source` checks work here too.

## Exact build and source context

Maps contain paths, line breaks, names and offsets. They carry no digest
of the original source bytes. To retain source context, generate a
snapshot **at build time** from the trusted image, map and original
files. Save its 64 lowercase hex digits with the build record. For
the smoke build, run

```sh
stamp=$("$work/oaddr" --image "$work/demo" --snapshot \
    --source bootstrap/smoke.oil "$work/demo.map")
```

At lookup time supply that saved digest with `--expect`. The same options
work for positional addresses and listings with `--image`.

```sh
"$work/oaddr" --image "$work/demo" --expect "$stamp" \
    --source bootstrap/smoke.oil --stack "$work/stack" --json "$work/demo.map"
```

* Repeat `--source FILE` for **every input in map order**, including
  imports, repetitions and empty files. Use each path exactly as compiled.
  For example, if a single input `app.oil` imported `dep.oil`, pass
  `--source app.oil --source dep.oil` even when the first emitted function
  is in the dependency. The JSON `files` array gives the order.
* Only explicitly supplied paths are opened. Never feed untrusted map
  paths to the reader automatically. It checks all spellings before
  reading the sources, requires regular files, rejects final symlinks
  and checks lengths, NUL, LF positions, function names and statement
  starts. Keep the files and their parent directories stable and trusted
  during the command. There is no lock or filesystem sandbox.
* The digest is `SHA256(SHA256(image) || SHA256(map) || SHA256(source))`.
  Inner digests are raw 32-byte values. Join source files with a single
  NUL between adjacent files, with no extra trailing byte. The map binds
  path spellings and file boundaries. This detects same-length edits,
  including changes in files absent from the trace. A fresh digest made
  from suspect files cannot establish that they came from the build.
* A source list requires either `--snapshot` or `--expect SHA256`. A
  mismatched digest fails the whole request. No source files are opened
  in ordinary map or image lookups.

## Breakpoints

Use the saved `stamp` from the smoke build above to find the first
statement of `cost`. Its token begins at byte column 5. A second request
selects the only statement on line 6.

```sh
"$work/oaddr" --image "$work/demo" --expect "$stamp" \
    --source bootstrap/smoke.oil --break bootstrap/smoke.oil 2:5 \
    --break bootstrap/smoke.oil 6 "$work/demo.map"
```

On the same x64 build this prints

```text
0x4045e3	resolved	1	bootstrap/smoke.oil:2:5	cost	bootstrap/smoke.oil:2:5
0x4045f8	resolved	1	bootstrap/smoke.oil:6	main	bootstrap/smoke.oil:6:5
```

The six TSV fields are address, status, match count, requested position,
function and resolved location. Use the first field of a `resolved` row
for a debugger breakpoint, for example `break *0x4045e3` in GDB. On a
miss, the address and function are `??` and the location is `??:0:0`.

| Status | What the count means |
| --- | --- |
| `resolved` | Exactly one recorded statement starts at this position. |
| `missing-path` | Zero input paths match the supplied bytes. |
| `ambiguous-path` | Multiple inputs have that exact path, even if some are empty. |
| `no-statement` | The path is unique and zero statement starts match. |
| `ambiguous-statement` | Multiple statement starts match. Try a byte column to narrow a line. |

* Supply the matching image, trusted build digest and **all** sources in
  map order, including imports. `--break` takes the exact compiled path
  as a separate argument, so a colon in a filename is unambiguous.
  The reader never opens a path on the strength of a breakpoint request.
  It does no basename matching, normalization or symlink resolution.
* Each coordinate takes 1–7 ASCII decimal digits and starts at one.
  A column counts bytes from the start of the line, including indentation.
  Only LF starts a line. Leave out the column to search the entire line.
  An exact column must match the first byte of a statement token.
  Neither form advances to a nearby statement. A declaration alone,
  whitespace, a position outside the file and code omitted by
  `--reachable` yield no statement. Even an exact column can be ambiguous
  if separate addresses name the same token.
* Repeat `--break PATH LINE[:COLUMN]` up to 8,192 times, subject to the
  host's command-line size limit. The reader checks one snapshot and
  scans the map's statement rows once for the batch. It preserves order
  and duplicate requests. Keep stack, positional and listing queries
  separate. Mach-O breakpoint load addresses must be four-byte aligned.
* Exit 0 means every request resolved. Exit 1 delivers the whole batch,
  withholding addresses for every missing or ambiguous request. A malformed
  request, stale source, wrong image or mismatched map exits 2 with empty
  stdout, even when an earlier request would have resolved.

The addresses come from the compiler's statement table. The reader
checks the build against the saved snapshot and never derives an address
by adding a column to a PC. It does no disassembly, cannot establish
whether a statement will execute and cannot verify the running process's
load address. Keep the original snapshot and its build inputs trusted.

## Agent JSON

`--json` works with stack and positional lookups. It writes one
`oil.addr.v1` object followed by LF. Addresses, offsets and FNV-1a values
are lowercase `0x` strings so readers can preserve all 64 bits.

* `target`, `loadAddress`, `imageBytes` and `imageFnv1a64` identify the
  mapping. `imageChecked` records whether `--image` matched. `snapshot`
  is the checked SHA-256 string or null. `files` holds each input's
  `path` and byte length `bytes` in map order.
* `frames` contains one object per request with zero-based `index`,
  `kind` (`pc` or `return`), original `address`, effective `lookup` and
  boolean `mapped`. An unmapped frame ends there. Exit 1 still delivers
  the complete report, including all later matches.
* A hit adds `function`, function-relative `offset`, half-open
  `functionStart`/`functionEnd` and `rangeStart`/`rangeEnd`, and two
  independently resolved positions. `declaration` points at the function
  name. `location` points at the statement when `statement` is true and
  otherwise at the declaration. They can span different files for one
  function. Each has zero-based `fileIndex` into `files`, zero-based
  file-relative `byte`, and one-based `line` and byte `column`.
* With a matching `--expect`, `location` also has `textByte` and `text`.
  The excerpt starts at that file byte and includes up to 80 bytes
  before and 160 bytes from the token, stopping at file and LF boundaries.
  Invalid UTF-8, including a clipped sequence, yields null for `text` or
  `path` and the original bytes in `textHex` or `pathHex`. Reports can
  disclose source text and paths. Treat their contents as untrusted data.

With `--break`, `--json` writes one `oil.breakpoints.v1` object with
the same image, snapshot and file fields. Its `breakpoints` array has one
entry per request. Each includes zero-based `index`, `request` with
`path`, `line` and nullable `column`, the TSV `status` and `matches`
count, and boolean `mapped`. The same `pathHex` fallback applies.
Only a resolved entry adds `address` and the function, range, declaration
and source fields of a PC hit. Its `statement` is true and its `address`
equals `rangeStart`. Missing and ambiguous entries contain no candidate
addresses or excerpts.

## Scope and limits

The map describes ordinary `build` output. It adds no executable sections,
DWARF, stack unwinding or runtime hooks. Startup, the built-in runtime,
the shared bounds exit and addresses past the image are unmapped. Within a
user function every byte belongs to a range, including embedded literals,
padding and instruction interiors. Ordinary lookups use only map ranges.
Only explicit `return` rows receive an address adjustment.

A function begins at its prologue and points to the name in its declaration.
From each statement's first emitted byte the location points to its first
token, including nested block statements and final expressions. If several
starts coincide the last wins. Generated jumps, loop bookkeeping, epilogues
and multi-line expressions inherit the most recent location in code order.
This gives statement-level context, with no exact attribution of individual
subexpressions. Source files retain their original paths and byte positions
across imports, split inputs and forward-call reordering.

The two output paths must be new and distinct. The compiler checks the
program before creating either file, writes the executable first and then
creates the map as data (0666 subject to umask). A failed map creation can
leave the executable in place. A write error can leave a partial file.
Use the pair only after a successful build. Maps disclose source paths
and function names.

The existing 4 MiB combined-source limit applies. Linux images can be up
to 16 MiB. On Apple silicon the header, instructions and literals must
fit in 1 MiB. Mapped builds accept up to 2,048 files including imports.
After import ordering,
each distinct statement start consumes one spare token slot. The tokens
still in use, including builtins and EOF, plus these rows must fit
1,048,576 slots. A normal build can therefore fit when a mapped build
reports `too many source map entries`. The reader accepts up to 24 MiB of
map data and paths of 1–4,095 bytes.

## Binary format

Both formats use little-endian integers with no inter-record padding.
All integers are u64 unless marked otherwise. Combined source offsets
are zero-based and include one separator byte between files.

Linux uses `oil.map1`.

| Section | Contents in order |
| --- | --- |
| Header | Eight ASCII bytes `oil.map1`, ELF machine (62 or 183), executable length, FNV-1a-64 of the executable, combined source length, file count, function count, statement count |
| Files | For each input in read order, exclusive combined end, path length, raw path bytes |
| Functions | For each user function in emission order, virtual start, combined offset of its name, name length, ASCII name bytes |
| Statements | In ascending address order, u32 virtual start and u32 combined offset |
| Lines | One u64 for each 64 source bytes, bit 0 for the first byte. Set bits mark LF. Unused high bits are zero. |

The last function ends at `0x400000 + executable length`. File starts are
zero for the first file and the preceding exclusive end plus one thereafter.

Apple silicon uses `oil.map2` and the Mach-O CPU type `0x0100000c`.
The length and fingerprint cover the complete signed executable. Two
additional u64 fields after the statement count give the exclusive
`__text` end file offset and the `__const` byte count. File records
start at byte 80. Function and statement starts are offsets relative to
`__TEXT`, which starts at file offset zero. This preserves 32-bit
statement keys even when runtime PCs exceed 4 GiB. The last function
ends at the recorded `__text` end. Constants, alignment padding,
zero-fill and link-edit data never have source locations.

## Verification

Run `bootstrap/tools/oaddr/verify.sh` from the repository root on Linux.
It uses Bash, standard command-line tools and Python 3. It builds both
Linux targets and a signed Mach-O reader, compares mapped and ordinary
images, independently decodes maps and checks real call destinations.
The [private function fixture](fixtures/private/) declares `helper` and
`note` at matching positions in two imports. The tests follow both
call chains from `main`, check PC and return locations with instruction
neighbors, and reject swapped declarations against the saved snapshot.
A separate fixture checks PC and saved-return windows at every byte of
consecutive calls, a callback, call-like immediate bytes and a string.

The [generic option fixture](fixtures/generic-options/) passes two
eight-word records through separate imports. Each import has a private
`copy` at the same source coordinates. The helpers alias a record and an
optional field, then clear and replace different fields. The verifier
follows each direct call from `main`, checks all 16 argument slots and
the returned payload and tag pairs, and compares instruction windows
with the image. It checks exact breakpoints and source excerpts for both
copies. Only the start of stack cleanup qualifies as a saved return.

The [layout program](../../tests/route-cross/layout.py) exercises array
records from 9 through 16 words and both arms of results with 8 through
15 payload words plus a tag. The verifier checks the executable output,
then inspects every byte of selected projections, labeled updates, calls
and tag shifts. On x64 the extra lanes occupy `r11` and `xmm0`–`xmm6`.
On ARM64 they occupy `x8` and `x10`–`x16`, leaving `x9` for far locals.
The tests check the error jump from `try` to the epilogue and the saved
return from the update call. They also move a statement into an x64
`movq` and corrupt its encoding, checking the image fingerprint, pinned
snapshot and instruction diagnostics separately.

The [binary32 fixture](fixtures/binary32.oil) calls add, subtract, multiply
and divide with ordinary inputs and with inputs that produce NaN. When
the checkout includes `lib/float32/native.oil`, each function must have
the native arithmetic, comparison, ordered return and fallback call to
the corresponding software routine. The tests check instruction bytes
and source locations through both paths. Earlier checkouts exercise the
software calls alone.

The native array fixtures use compilers rebuilt from [oil.oil](../../oil.oil).
The [array_get fixture](fixtures/array_get.oil) checks every byte from a
direct or callback index call through the bounds check, indexed load and
stack cleanup. The [array_set fixture](fixtures/array_set.oil) checks
positional PCs and stack frames at every byte of the near and far updates
and the update inside `mirror_last`. The verifier recognizes both compiler
layouts for a bare binding and requires the same layout at all three sites.
For a direct update it checks the branch over the copy, all seven frame
addresses, the indexed store and the result registers. A second build
passes each receiver through a function call to exercise the stack copy
and the final x64 `cmovae` or ARM64 `csel` on both compiler revisions.
Both builds follow the index and replacement calls, the callback and
the eight-word result passed to and returned from the helper.
Only the address immediately after each call is a valid saved return.
The tests reconstruct both the hit and miss stacks from the helper back
to `main` and check signed Mach-O lookups at file offsets and a slid base.

The Linux [collection loop fixture](fixtures/iteration.oil) visits
arrays, optional elements, UTF-8 bytes and a packed slice with 0, 11
and 56 local slots already in use. The middle case puts an option's
tag and payload on opposite sides of the short displacement limit.
The last case uses all 64 slots. The verifier checks the empty-loop
jump, the back edge and the source location and instruction neighbors
at every byte of each item load, including the return from `slice_get`.
It also resolves breakpoints on each `for` and its body.

The suite also compares source snapshots with Python, tests corruptions
and exact limits, and checks file and pipe results byte for byte. Breakpoint
checks compare TSV and JSON against decoded rows and forward lookups,
including split functions, identical images with different maps, repeated
paths, Mach-O slides and 8,192 queries on a single line of over 200,000
statements. A 2,048-file build checks every imported breakpoint against a
decoded direct call and checks that pruned functions return no address.
Set `QEMU_AARCH64` on x64
or `QEMU_X86_64` on ARM64 to a local user-mode emulator to run the second
seed, compiler, example and reader and compare both CPUs' results.
With Linux ARM64 execution, the syscall adapter runs the freshly built
signed Darwin compiler, generic option program and reader. The image and
map must match the cross-compiler's output byte for byte. The reader
must match the Linux readers on snapshot-checked breakpoints and stack
queries. Separate I/O tests cover interrupted and seven-byte reads and
writes. Native Apple silicon testing requires a Mac.

Run `python3 -B bootstrap/targets/macos/verify_maps.py` on Linux or
Apple silicon for Mach-O tests. These include a compiler self-build,
ASLR and file offsets, both zero-fill layouts, the exact image limit
and invalid segment offsets with independently renewed signatures.
