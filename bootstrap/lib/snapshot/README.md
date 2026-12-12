# Immutable binary snapshots

Use [snapshot.oil](snapshot.oil) to retain a packet, key or other binary
value when the workspace buffer will be reused. If you know its packed
byte offset, use **`snapshot_take_packed`** to check for overlap with scratch
before copying. For an opaque slice, `snapshot_take` requires the caller
to supply separate scratch. Both return an immutable `Snapshot`. All byte
values survive, including leading, embedded and trailing NUL. Copies of
the snapshot share storage.

## See a buffer change

From the repository root on Linux x64, check and build [reuse.oil](reuse.oil)
with the [self-hosted compiler](../../README.md). On ARM64 use `oil-linux-arm64`.

```sh
(
set -eu
oil=bootstrap/seeds/oil-linux-x64
d=$(mktemp -d)
set -- bootstrap/lib/snapshot/snapshot.oil bootstrap/lib/snapshot/reuse.oil
"$oil" check --json --all --must-use --strict-borrows "$@"
"$oil" build --must-use --strict-borrows "$@" -o "$d/reuse"
"$d/reuse"
)
```

The example saves the two payload bytes of a three-byte frame, writes
through the frame and clears all four scratch cells. After the successful
check report, the program prints the live and saved values.

```text
live byte 7
saved byte 255
saved NUL 0
```

The frame and payload are independent descriptors of overlapping bytes.
Strict checking accepts this write. [oloan](../../tools/oloan/) reports
the overlap. Deriving the payload from the frame with `subslice` instead
lets the compiler reject the write while the borrow is live. End the
borrow before writing when possible. If you need the original bytes after
the write, read the snapshot.

## Capture before writing

The [ownership probes](../../tests/ownership-probes/) show a four-byte
field at packed offsets `[14, 18)` changing from `OPQR` to `OP12` when a
helper writes `12345678` to cell 2. That cell covers `[16, 24)`. The
[tests](tests.oil) preserve the field before the store with this helper.

```oil
fn replace_header(scratch: u64, capacity: u64) -> result<Snapshot, u64> needs { native } {
    let saved = try snapshot_take_packed(14, 4, scratch, capacity);
    let stored = put_cell(2, 4050765991979987505);
    ok(saved)
}
```

`replace_header(6, 8)` uses scratch bytes `[48, 112)`. The saved bytes
stay `OPQR` even after clearing scratch and moving the field with
overlapping `packed_copy` calls. With `replace_header(2, 8)`, scratch
would overwrite the field during capture. The call returns `err(22)`.
`try` also skips the store if capacity is short or the arena is full.
For a fallible write, handle its result separately and keep `saved`
in scope for recovery. A snapshot never rolls back a write automatically.

## API

Pass a byte count to `snapshot_cells`. Pass a **cell index and cell count**
as `scratch` and `capacity`. An empty reservation may start at cell
4,194,304. All calls return a result with a numeric error. Use `match`
or propagate the error with `try`.

| Call | Success | Effects |
| --- | --- | --- |
| `snapshot_cells(n)` | Required scratch cells for n input bytes | Pure |
| `snapshot_take_packed(start, n, scratch, capacity)` | An immutable `Snapshot` of n bytes at absolute packed byte offset `start` | `native` |
| `snapshot_take(source, scratch, capacity)` | An immutable `Snapshot` of exactly the visible slice | `native` |
| `snapshot_len(saved)` | Decoded length in bytes | Pure |
| `snapshot_get(saved, index)` | Byte at a zero-based index | Pure |
| `snapshot_unpack(saved, scratch, capacity)` | A mutable `slice` over the decoded bytes at packed offset `8 * scratch` | `native` |

**Keep the source and scratch separate during capture.** The scratch
reservation spans packed bytes `[8 * scratch, 8 * (scratch + capacity))`.
`snapshot_take_packed` validates both spans and rejects any intersection
with `[start, start + n)`, including unused reserved cells. Touching
endpoints and empty spans are disjoint. The function constructs the
source slice from the checked offsets. A slice passed to `snapshot_take`
hides its address, so overlapping scratch can silently corrupt that input.
Keep the source stable while either call runs.

After capture, reuse both buffers freely. Unpacking uses the same amount
of scratch and can reuse either buffer if it has enough space. Keep the
reservation while using the unpacked slice. Writing through that slice
leaves the snapshot unchanged. For a full traversal, unpack once and
read with `slice_get`. Capture, unpack, length and individual snapshot
reads each take O(n) time because the string primitives scan from the
start. Repeated `snapshot_get` calls for every byte take O(n²) time.

## Capacity and errors

Each byte becomes two characters in `A` through `P`, high nibble first.
This keeps zero out of the [immutable string](../../README.md#stable-strings-from-input).
For n bytes, reserve **2n scratch cells**. The source needs another n
packed bytes in the same 33,554,432-byte workspace. With both spans
placed side by side, the largest source is 1,973,790 bytes.

Each capture spends **2n + 1 bytes** from the private 8 MiB string arena,
including one terminator even for empty input. `bytes_remaining()` reports
the available space. This arena is shared with other `bytes_from_cells`
calls and has no release operation. Snapshots live until process exit.
Copying a snapshot, reading it and unpacking it consume no arena space.
Budget for the total captured over the program's lifetime.

| Error | Meaning |
| --- | --- |
| `22` | Invalid source or scratch span, overlap detected by `snapshot_take_packed`, or malformed encoding encountered |
| `27` | Input exceeds the maximum size or scratch capacity is too small |
| `28` | Insufficient immutable storage, including the terminator |
| `34` | Index outside the saved bytes |

Packed capture checks bounds and overlap before capacity and then arena
space. A failed capture leaves source, scratch and arena usage unchanged.
Use values returned by the capture functions. Oil permits direct construction of
`Snapshot.Encoded` with arbitrary strings. Length checks for complete
pairs, a read checks the requested pair and unpack checks every pair.
Malformed data can leave scratch partially decoded.

## Verification

Run `bootstrap/lib/snapshot/verify.sh` from the repository root. The
runner checks and builds the linked tests and example with `--must-use`
and `--strict-borrows` for both Linux targets and runs the host binaries.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the user-mode
emulator path to run the other target and compare both seeds' outputs
byte for byte. The [tests](tests.oil) cover every byte value, packed
byte, word, copy and cell writes, empty and invalid spans, overlap at
both edges, the maximum input and arena exhaustion. The runner also
checks diagnostics for dropped results, a tracked borrow conflict,
missing effects and incorrect argument types.
