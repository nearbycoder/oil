# Immutable binary snapshots

Use [snapshot.oil](snapshot.oil) to retain a packet, key or other binary
value across reuse of a workspace buffer. `snapshot_take` reads an ordinary
or borrowed slice and returns a `Snapshot` backed by immutable storage.
All byte values, including leading, embedded and trailing NUL, survive.
Copies of the snapshot share that immutable storage.

## See a buffer change

From the repository root on Linux x64, build [reuse.oil](reuse.oil) with
the [self-hosted compiler](../../README.md). On ARM64 use `oil-linux-arm64`.

```sh
cd bootstrap/lib/snapshot
d=$(mktemp -d)
../../seeds/oil-linux-x64 build snapshot.oil reuse.oil -o "$d/reuse"
"$d/reuse"
```

The example saves the two payload bytes of a three-byte frame, writes
through the parent slice and clears all four scratch cells. The live
borrow follows the write. The saved value still holds the original bytes.

```text
live byte 7
saved byte 255
saved NUL 0
```

## API

Pass a byte count to `snapshot_cells`. Pass a **cell index and cell count**
as `scratch` and `capacity`. An empty reservation may start at cell
4,194,304. All calls return a result with a numeric error. Use `match`
or propagate the error with `try`.

| Call | Success | Effects |
| --- | --- | --- |
| `snapshot_cells(n)` | Required scratch cells for n input bytes | Pure |
| `snapshot_take(source, scratch, capacity)` | An immutable `Snapshot` of exactly the visible slice | `native` |
| `snapshot_len(saved)` | Decoded length in bytes | Pure |
| `snapshot_get(saved, index)` | Byte at a zero-based index | Pure |
| `snapshot_unpack(saved, scratch, capacity)` | A mutable `slice` over the decoded bytes at packed offset `8 * scratch` | `native` |

**Keep the source and scratch separate during capture.** The scratch
reservation spans packed bytes `[8 * scratch, 8 * (scratch + capacity))`.
Oil hides the source address, so the library cannot check overlap.
Overlapping buffers can corrupt the input during encoding. Keep the source
stable while the call runs. Other aliases can still write it.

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
| `22` | Invalid source slice, invalid scratch span or malformed encoding encountered |
| `27` | Input exceeds the maximum size or scratch capacity is too small |
| `28` | Insufficient immutable storage, including the terminator |
| `34` | Index outside the saved bytes |

Capture checks bounds and capacity before writing scratch. Use values
returned by `snapshot_take`. Oil permits direct construction of
`Snapshot.Encoded` with arbitrary strings. Length checks for complete
pairs, a read checks the requested pair and unpack checks every pair.
Malformed data can leave scratch partially decoded.

## Verification

Run `bootstrap/lib/snapshot/verify.sh` from the repository root. The
runner builds both Linux targets and runs the host suite and example.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the user-mode
emulator path to run the other target and compare both seeds' outputs
byte for byte. The [tests](tests.oil) exercise every byte value, copies,
buffer reuse, empty and invalid slices, the maximum input and exhaustion
of the immutable arena.
