# oaddr

Resolve Linux Oil program counters to function names, offsets and source
locations. The compiler writes a separate map on request. An x64 or ARM64
`oaddr` reads maps for either CPU, even without the source tree or a copy
of the executable. Both the tool and the compiler are freestanding Oil.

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

## Commands

```text
oil build --map FILE sources... -o EXE [--target linux-x64|linux-arm64]
oaddr [--image EXE] [--] MAP ADDRESS ...
oaddr [--image EXE] --functions [--] MAP
oaddr [--image EXE] --lines [--] MAP
```

* Supply absolute virtual addresses in decimal (1–20 digits) or with
  `0x` or `0X` (1–16 hex digits). Values must fit a u64. For a file offset
  in the RX segment add `0x400000`. Each tab-separated row gives the
  address, `name+offset`, and `path:line:column`. Queries retain their order.
* `--functions` lists user functions in address order. `--lines` subdivides
  them at statement starts. Both print four tab-separated fields giving
  start address, exclusive end address, function and location. Lines and
  byte columns start at one. Only LF starts a new line. Backslashes and
  bytes outside printable ASCII in paths become `\xHH`.
* `--image` checks ELF identification, executable type, machine, length
  and a 64-bit FNV-1a fingerprint before printing. This catches accidental
  image mismatches. It cannot authenticate a map or distinguish builds
  that emit identical code from different paths or source layouts.
* Exit 0 means all queries matched or the listing succeeded. An unmapped
  address prints `??` and `??:0:0` and sets status 1 after all queries.
  Usage, input, malformed map and image mismatch errors exit 2. The tool
  checks all operands and map structure before printing results.

## Scope and limits

The map describes ordinary Linux `build` output. It adds no ELF sections,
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

The existing 4 MiB combined-source and 16 MiB image limits apply. Mapped
builds accept up to 2,048 files including imports. After import ordering,
each distinct statement start consumes one spare token slot. The tokens
still in use, including builtins and EOF, plus these rows must fit
1,048,576 slots. A normal build can therefore fit when a mapped build
reports `too many source map entries`. The reader accepts up to 24 MiB of
map data and paths of 1–4,095 bytes.

## Binary format

`oil.map1` uses little-endian integers with no inter-record padding.
All integers are u64 unless marked otherwise. Combined source offsets
are zero-based and include one separator byte between files.

| Section | Contents in order |
| --- | --- |
| Header | Eight ASCII bytes `oil.map1`, ELF machine (62 or 183), executable length, FNV-1a-64 of the executable, combined source length, file count, function count, statement count |
| Files | For each input in read order, exclusive combined end, path length, raw path bytes |
| Functions | For each user function in emission order, virtual start, combined offset of its name, name length, ASCII name bytes |
| Statements | In ascending address order, u32 virtual start and u32 combined offset |
| Lines | One u64 for each 64 source bytes, bit 0 for the first byte. Set bits mark LF. Unused high bits are zero. |

The last function ends at `0x400000 + executable length`. File starts are
zero for the first file and the preceding exclusive end plus one thereafter.

## Verification

Run `bootstrap/tools/oaddr/verify.sh` from the repository root. It uses
Bash, standard command-line tools and Python 3. It builds both
targets, compares the mapped and ordinary images, independently decodes
maps, checks machine-code function boundaries and call destinations, and
tests invalid inputs and exact resource limits. Set `QEMU_AARCH64` on x64
or `QEMU_X86_64` on ARM64 to a local user-mode emulator to run the second
seed, compiler, example and reader and compare both CPUs' results.
