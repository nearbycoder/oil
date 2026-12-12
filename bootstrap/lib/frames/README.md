# Length-prefixed messages over Oil slices

Compile [frames.oil](frames.oil) with your program. It uses only the
[checked slice builtins](../../README.md#checked-slices), needs no scratch
storage and performs no I/O. The format matches [streams](../streams/#length-prefixed-frames)
and [reactor](../reactor/). A four-byte unsigned big-endian length counts
the payload bytes that follow it. Payloads can contain any bytes. For
example, `00 00 00 02 00 ff 00 00 00 00` carries two messages, one with
bytes `00 ff` and one empty.

## Read and write one frame

All offsets and sizes are `u64` byte counts relative to the supplied slice.
The caller chooses an inclusive payload `limit`. Zero permits only empty
messages. `FRAME_HEADER` is 4 and `FRAME_MAX_PAYLOAD` is 33,554,428, the
largest payload that fits alongside its header in the packed workspace.

| Call | Operation |
| --- | --- |
| `frame_size(size, limit)` | Pure. Returns `ok(4 + size)` or `err(FrameError.Malformed(size))`. |
| `frame_read(data, at, limit)` | Borrows `data`, reads only the header and checks that the entire payload is visible. Ignores trailing bytes. |
| `frame_write(data, at, payload, limit)` | Copies the entire borrowed `payload` slice into a frame in a separate writable `data` slice. |
| `frame_write_within(data, at, from, size, limit)` | Frames `size` bytes starting at `from` in the same writable slice. Supports overlap in either direction. |

The last three calls need `native` and return `result<FrameSpan, FrameError>`.
On success, `span.payload` is the offset of the first payload byte,
`span.size` is the payload length and `span.next` is the first offset
after the frame. Pass `span.next` as the next `at`, even for empty frames.
Use `subslice(data, span.payload, span.size)` while the buffer is stable.
The span holds offsets only. Moving or overwriting the bytes invalidates
their meaning.

| Error | Meaning and recovery |
| --- | --- |
| `Incomplete(n)` | Read needs `n` more bytes to finish the header, or to finish the payload once the header is complete. Retain the frame and retry. |
| `Malformed(size)` | The declared or requested payload exceeds the caller's limit or the workspace maximum. A complete header suffices to reject it. |
| `Full(n)` | Write needs `n` additional bytes at the end of the destination. Make room and retry. |
| `Invalid(22)` | Invalid slice, including an out-of-bounds source range for `frame_write_within`. |
| `Invalid(34)` | Cursor beyond the end of a valid slice. A cursor exactly at the end is allowed. |

Both writers validate the slices, cursor, length and capacity before
changing any byte. A rejected call leaves all storage intact. Length
limits take precedence over incomplete bodies and short destinations.
On success only the range from `at` up to `span.next` changes. Writes
use separate stores and require exclusive access during the call.

**Keep the two slices passed to `frame_write` disjoint.** Oil's
[strict borrow checks](../../tests/exclusive/) cannot detect overlapping
bytes in independently constructed descriptors. For shared storage use
`frame_write_within`. It moves the payload before installing the header.
If the payload is already at `at + 4`, it only writes the header.

## Stream example

[clip.oil](examples/clip.oil) keeps up to eight bytes of each message and
writes a new frame. From this directory on Linux x64, run the following
commands. On Linux ARM64 use `oil-linux-arm64`.

```sh
d=$(mktemp -d)
../../seeds/oil-linux-x64 build --must-use --strict-borrows \
    frames.oil examples/clip.oil -o "$d/clip"
printf '\000\000\000\0120123456789\000\000\000\000' | "$d/clip" | od -An -tx1
```

Expected bytes are `00 00 00 08 30 31 32 33 34 35 36 37 00 00 00 00`.

Expose only initialized input to `frame_read`. The example buffers up
to 4,100 bytes for a 4,096-byte payload limit. It drains complete frames,
moves any unfinished suffix to the front, then reads more and retries
at offset zero. EOF with no suffix ends the stream. A truncated or
oversized message exits with status 2 after earlier replies. The library
keeps no stream state and requires one complete frame in contiguous
storage. It does no payload validation or resynchronization.

## Verification

Run `bootstrap/lib/frames/verify.sh` from the repository root with Bash and
Python 3.9 or newer. It checks the seed hashes, checks and builds with
`--must-use --strict-borrows`, builds both Linux targets and runs the host
tests. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the emulator
executable to run both targets and compare both seeds' images per target.

The [Oil contracts](tests/contracts.oil) use independently populated bytes,
every short prefix of a 260-byte frame, guard bytes, 1,183 in-place layouts
and the workspace boundaries. The [driver](tests/verify.py) checks compiler
rejections and compares the example's binary output, diagnostics and exit
status against Python-generated streams, including split headers, empty
messages, truncated tails and oversized lengths.
