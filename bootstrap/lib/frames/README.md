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
[strict borrow checks](../../tests/exclusive/) can reject direct writes
to a known borrowed range. Two separate descriptors passed into a
function can still overlap. For shared storage use
`frame_write_within`. It moves the payload before installing the header.
If the payload is already at `at + 4`, it only writes the header.

## Feed chunks as they arrive

Use `frame_feed(buffer, used, input, at, limit)` when a read can contain
part of a frame or several frames. It returns `result<FrameFeed, FrameError>`
and needs only `native`. Keep one writable `buffer` and one `u64` count
`used` per stream. Start with `used = 0`. Reserve at least four bytes for
the header. A capacity of `4 + limit` covers every permitted frame when
the limit fits the workspace and leaves room for separate input.

Pass only initialized bytes in the borrowed `input` slice. Start each new
chunk at `at = 0`. **Keep the entire input and buffer disjoint**, including
any unread tail. The same aliasing restriction as for `frame_write` applies.
Each successful call copies only the bytes it consumes, appending at
`used`. It inspects at most four header bytes before the copy.

| Successful event | Caller action |
| --- | --- |
| `FrameFeed.Pending(part)` | All bytes from `at` to the end of `input` were consumed. Save `part.used` and keep that many bytes at the start of `buffer` intact. Reuse the input storage for the next read. `part.missing` counts bytes to finish the header or, once known, the payload. |
| `FrameFeed.Ready(frame)` | One complete wire frame starts at byte zero of `buffer`. Use `subslice(buffer, FRAME_HEADER, frame.size)` before reusing it. Reset `used` to zero. Continue at `frame.next` in the **same input** if bytes remain. |

For example, feed `00 00 00 02 ff` to get `Pending` with five bytes
retained and one missing. Feeding `80 00 00 00 00` completes payload
`ff 80` at input offset 1. A second call with `used = 0` and `at = 1`
delivers an empty frame with `next = 5`. Each delivery advances the
input cursor, even for an empty message.

If a read would block, keep the prefix and count for the next turn.
An empty input suffix yields `Pending` without advancing. At EOF,
after draining the last chunk, call `frame_finish(buffer, used, limit)`.
It borrows the buffer and returns `ok(0)` at a frame boundary or
`err(FrameError.Incomplete(n))` with the same missing count as `Pending`.
It leaves the prefix available for inspection or retry.

Both calls validate the retained prefix and capacity. On error no bytes
are consumed or changed by that call. Earlier successful calls stand.

* `Full(n)` means the buffer needs another `n` bytes for the header or
  the entire declared frame once known. Preserve the prefix, grow the
  buffer and retry with the same input and cursor.
* `Malformed(size)` takes precedence over `Full` as soon as the header
  is available, even across a split. Stop the stream or restart at an
  independently known boundary. The library cannot resynchronize it.
* `Invalid(22)` means an invalid slice. `Invalid(34)` means a cursor or
  count out of bounds, including a `used` count that already contains
  a complete frame. Only unfinished prefixes can be resumed.

[echo.oil](examples/echo.oil) uses 257-byte reads and a 4,100-byte
frame buffer. It writes each complete frame before reusing the buffer.
Its stdin and stdout calls are blocking. A nonblocking caller can pause
between deliveries by retaining the unread input and cursor, and must
keep the frame stable until any pending output has finished.

## Read one frame from stdin

On Linux, compile [input.oil](input.oil) after `frames.oil` for
`frame_next(reader, capacity, limit) -> result<option<u64>, u64>`.
It needs `native, stdin` and reads only as far as the next frame boundary.
It repeats short reads and can block until the whole frame arrives.

* `ok(none)` means EOF between frames.
* `ok(some(size))` delivers a complete payload, including `some(0)` for
  an empty frame. Use it before the next call.
* `err(FRAME_TRUNCATED)` means EOF inside a header or payload.

Reserve two cells starting at cell index `reader`, followed by `capacity`
packed bytes for the wire frame, including at least four bytes for the
header. Initialize the first cell to zero. It
counts retained bytes and resets on delivery. The second cell is scratch.
The payload starts at byte `8 * (reader + 2) + FRAME_HEADER`. For example,
[lengths.oil](examples/lengths.oil) uses cells 0 and 1 and a 4,100-byte
buffer starting at byte 16. It prints one length per complete frame.

On error, keep the count and prefix intact. With `FRAME_NO_ROOM`, grow
the buffer in place and retry. The reader checks room for the header
before reading it and room for the whole payload before reading any of
it. `FRAME_TOO_LARGE` means the declared length exceeds the payload limit
or workspace maximum. Raise the limit only if the message is acceptable.
An invalid workspace range or count above capacity gives `err(22)`.
Read errors pass through as Linux errno values. After `err(11)` (EAGAIN),
wait for more input before retrying. The example stops on any error.

## Stream example with contiguous input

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
oversized message exits with status 2 after earlier replies. Both
examples require room for one complete frame and leave payload validation
to the caller.

## Verification

Run `bootstrap/lib/frames/verify.sh` from the repository root with Bash and
Python 3.9 or newer. It checks the seed hashes, checks and builds with
`--must-use --strict-borrows`, builds both Linux targets and runs the host
tests. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the emulator
executable to run both targets and compare both seeds' images per target.

The [Oil contracts](tests/contracts.oil) use independently populated bytes,
every short prefix of a 260-byte frame, guard bytes, 1,183 in-place layouts
and the workspace boundaries. They retry each split after capacity and
limit failures and reuse a one-byte input buffer. The [driver](tests/verify.py)
checks compiler rejections and compares the clip and echo filters' binary output,
diagnostics and exit status against Python-generated streams, including
split headers, empty messages, truncated tails and oversized lengths.
For `frame_next`, it checks [retries](tests/retry.oil) at the workspace
end, bytewise reads, delivery before EOF, truncation, EAGAIN, a closed
output pipe and failed writes to `/dev/full`.
