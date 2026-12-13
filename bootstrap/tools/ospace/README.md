# Named workspace reservations

`ospace` assigns nonoverlapping ranges in Oil's 32 MiB workspace at build
time. Declare a size in packed bytes or eight-byte cells. Use the name for
the starting index and its `_SIZE` constant for the count. Both use the
declared unit. The pass emits ordinary Oil constants, so the native checker
can reason about addresses without a runtime allocator.
The [combined driver](../oextend/) runs this pass automatically when
checking or building extended Oil.

```oil
workspace PACKET: bytes(3);
workspace COUNT: cells(1);
```

Here `PACKET` starts at byte 0 and `COUNT` at cell 1 (byte 8).
[The example](examples/borrow.oil) writes that cell while borrowing the
packet. Moving the write to cell 0 would overlap the live borrow.

## Run a single file

Run from the checkout root with Python 3.8+ and Linux x64. Use
`oil-linux-arm64` on Linux ARM64.

```sh
(
set -eu
tool=bootstrap/tools/ospace
oil=bootstrap/seeds/oil-linux-x64
d=$(mktemp -d)
"$tool/ospace" "$tool/examples/borrow.oil" > "$d/borrow.oil"
"$oil" check --json --all --checked "$d/borrow.oil"
"$oil" build --checked "$d/borrow.oil" -o "$d/borrow"
"$d/borrow"
)
```

Expect a successful check and `42`. One input defaults to stdout. Source
without workspace declarations passes through byte for byte.

## Plan a layout across files

Lower all declarations together in compiler order. The [packet
decoder](examples/packet.oil) writes a three-byte value and reads it into
an aligned word. [The caller](examples/main.oil) protects an existing
status cell and gives a separate range to the [arena](../../lib/arena/).
The decoder's reservations move around the status cell even though the
caller appears second.

```sh
(
set -eu
tool=bootstrap/tools/ospace
oil=bootstrap/seeds/oil-linux-x64
d=$(mktemp -d)
"$tool/ospace" --map "$d/layout.json" --out-dir "$d/src" \
    "$tool/examples/packet.oil" "$tool/examples/main.oil"
cat "$d/layout.json"
set -- bootstrap/lib/codec/common.oil bootstrap/lib/codec/wire.oil \
    bootstrap/lib/arena/arena.oil bootstrap/lib/arena/buffer.oil \
    "$d/src/packet.oil" "$d/src/main.oil"
"$oil" check --json --all --checked "$@"
"$oil" build --checked "$@" -o "$d/packet"
"$d/packet"
)
```

The program prints `42`. Each input keeps its file name and private
functions. Supply distinct file names, a new output directory and an
optional new map path. The pass reads only the listed files. Include
siblings that need lowering or define a constant used by a reservation.
Do not lower two workspace users independently and link the results,
since each invocation starts from an empty layout.

| Name | Start | Size | Packed byte interval |
| --- | ---: | ---: | --- |
| PACKET | 8 | 3 bytes | [8, 11) |
| DECODED | 16 | 8 bytes | [16, 24) |
| STATUS | 0 | 1 cell | [0, 8) |
| STORAGE | 3 | 12 cells | [24, 120) |

The `oil.workspace.v1` map records input paths and SHA-256 digests in
order. Each allocation records its zero-based file index and source byte
offset, name, unit, start, size, byte alignment, fixed placement flag and
half-open byte interval. In this example `usedBytes` is 115 and
`highWaterBytes` is 120. A later request can reuse bytes 11 through 15.

## Layout rules

```oil
const MAX_FRAME: u64 = 64;
workspace INPUT: bytes(MAX_FRAME) align(16);
workspace SCRATCH: cells(2 * INPUT_SIZE);
workspace LEGACY: cells(4) at(0);
```

- Place declarations alongside constants before functions. Each creates
  two public `u64` constants. The native compiler allows 2,048 constants
  in total. Keep both names unique across files.
- Use positive sizes. `at(index)` fixes a reservation at the given byte or
  cell index. `align(n)` always counts **bytes**. Use a power of two up to
  33,554,432. The minimum and default are 1 for bytes and 8 for cells.
- Size, alignment and index expressions allow decimal literals, parentheses,
  earlier unsigned constants and earlier generated sizes. Use Oil's
  `+ - * / % & ^ |` operators. All intermediate values must fit `u64`.
  Addresses are assigned after sizing, so layout expressions cannot depend
  on them. Expression nesting is limited to 128.
- Fixed reservations go first. Each remaining request gets the lowest
  available aligned start in file and declaration order. Placement never
  moves an earlier automatic request to fit a later one. A fragmented
  layout can fail even when enough bytes remain in total.
- Overlap, bad alignment, duplicate names, invalid expressions and
  exhaustion fail before writing source or a map. Errors go to stderr.
  Source positions use one-based lines and byte columns.

## Checking and limits

The pass checks units for direct named arguments of the workspace operations
listed in `SPANS` in [ospace](ospace). For example, `put_cell(INPUT, 1)`
mixes a byte index and a cell index. The pass checks fixed-width accesses
and counts given by supported constant expressions against the named range.
For example, `packed_word(PACKET)` needs eight bytes and the decoder's packet
has only three.

These checks cover direct references. Derived addresses, dynamic counts,
aliases, callbacks and arbitrary library signatures still need their own
bounds and unit checks. Use `at` to reserve storage used by existing raw
offsets. The pass does not discover those offsets or enforce ownership,
lifetimes or per-call isolation. Keep the normal native check and library
error handling. An [arena](../../lib/arena/) or
[region](../../lib/regions/) can manage reuse inside one reservation.

Run `bootstrap/tools/ospace/verify.sh` on Linux. It checks deterministic
maps, mixed-unit placement against an independent byte occupancy table,
rejections, unchanged source and the examples with `--checked`. It builds
both Linux targets and runs the host programs. Set `QEMU_AARCH64` on x64
or `QEMU_X86_64` on ARM64 to run the second target too. Set `OSPACE_OIL`
to a host compiler path to test a particular revision.
