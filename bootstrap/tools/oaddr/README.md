# oaddr

Resolve Oil program counters to function names, offsets and source
locations. The compiler writes a separate map on request. Readers on
Linux x64, Linux ARM64 and Apple silicon can open all three targets'
maps without the source tree or executable. Both the tool and the
compiler are freestanding Oil.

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
oaddr [--image EXE] [--load-address BASE] [--] MAP ADDRESS ...
oaddr [--image EXE] [--load-address BASE] --functions [--] MAP
oaddr [--image EXE] [--load-address BASE] --lines [--] MAP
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
* `--image` checks executable type, machine, length and a 64-bit FNV-1a
  fingerprint before printing. For Mach-O it also reconstructs the Oil
  image from the instructions and literals. All load commands, segment
  addresses and file offsets, UUID, padding, exports and ad hoc signature
  bytes must match. Each function must have the expected ARM64 frame
  instructions at both ends. A stripped or re-signed image can fail
  these checks. They cannot authenticate a map or distinguish builds
  that emit identical code from different paths or source layouts.
* Exit 0 means all queries matched or the listing succeeded. An unmapped
  address prints `??` and `??:0:0` and sets status 1 after all queries.
  Usage, input, malformed map and image mismatch errors exit 2. The tool
  checks all operands and map structure before printing results.

## Scope and limits

The map describes ordinary `build` output. It adds no executable sections,
DWARF, stack unwinding or runtime hooks. Startup, the built-in runtime,
the shared bounds exit and addresses past the image are unmapped. Within a
user function every byte belongs to a range, including embedded literals,
padding and instruction interiors. There is no instruction-boundary check
or return-address adjustment.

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

Run `bootstrap/tools/oaddr/verify.sh` from the repository root. It uses
Bash, standard command-line tools and Python 3. It builds both
targets, compares the mapped and ordinary images, independently decodes
maps, checks machine-code function boundaries and call destinations, and
tests invalid inputs and exact resource limits. Set `QEMU_AARCH64` on x64
or `QEMU_X86_64` on ARM64 to a local user-mode emulator to run the second
seed, compiler, example and reader and compare both CPUs' results.

Run `python3 -B bootstrap/targets/macos/verify_maps.py` on Linux or
Apple silicon for Mach-O tests. These include a compiler self-build,
ASLR and file offsets, both zero-fill layouts, the exact image limit
and invalid segment offsets with independently renewed signatures.
