# Bounded binary channels for freestanding Oil

[Channel](channel.oil) passes whole messages in FIFO order between
cooperative producers and consumers. A sender can reuse its input as
soon as the message is accepted. An empty message, NUL and every other
byte value are valid.

Run one operation at a time. The caller schedules each turn. Calls
never sleep, start workers or wait for a peer. The implementation uses
ordinary workspace reads and writes and provides no synchronization
for concurrent threads.

## Queue frames for checksumming

[The example](examples/frame-crc.oil) reads a stream of frames with
four-byte big-endian lengths and prints one decimal CRC-32 per payload.
Build it from the repository root on Linux using Bash.

```bash
cd bootstrap/lib/channel
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d)
"$oil" build channel.oil ../streams/{page,input,output,frames}.oil \
    ../codec/{common,checksum}.oil examples/frame-crc.oil -o "$d/frame-crc"
printf '\000\000\000\003abc\000\000\000\000' | "$d/frame-crc"
```

The output is `891568578` for `abc`, then `0` for the empty frame.

The producer submits up to eight messages or 8,192 payload bytes.
When a send would block, it leaves the frame in the
[stream reader](../streams/) and gives the consumer a turn. The consumer
empties the queue, then the producer retries that frame. At EOF the
producer closes the channel and the consumer drains the last batch.
A truncated frame or a length above 4,096 bytes cancels the pending batch
and reports the frame's starting offset on stderr with exit status 2.
Completed batches remain visible. The example uses blocking stdin, so
it can wait for more input between turns.

## Reserve storage

For a standalone channel, pass only `channel.oil` before your application
to a [Linux seed](../../README.md). The [public signatures](api.txt)
use `u64` arguments and return `result`. Match `ok(value)` or `err(code)`
on each call. Only the planner is pure. Other calls need `native`.

1. Call `channel_cells(slots, capacity)` to calculate the exact reservation
   in 64-bit **cells**. It is `8 + slots + ceil(capacity / 8)`.
   The message limit `slots` must be positive. The total payload budget
   `capacity` counts **bytes** and may be zero for empty signals.
2. Reserve that many cells within `[0, 4194304)`. An empty message
   occupies one slot even when all payload bytes are in use. For
   example, eight slots and 8,192 bytes require 1,040 cells.
3. Call `channel_new(start, slots, capacity)` with the first cell index.
   Share the returned handle with each participant. Keep this entire
   allocation separate from other channels, buffers and scratch cells.

The handle contains the start cell and a generation. Reinitializing the
same allocation discards pending messages. Retire old handles before
reuse. The generation wraps after 2²⁶ initializations with an intact
first cell. The library checks the header, ring bounds and first live
length. It cannot detect unrelated allocations or guard against arbitrary
writes to the workspace. Removing messages leaves the old bytes in memory.

## Transfer a message

All transfer offsets and lengths count **packed bytes**. Byte 8 starts
cell 1. The complete source or destination span must fit within
`[0, 33554432)` and avoid the channel, including padding. Empty spans
may start anywhere through 33,554,432 inclusive.

| Call | Successful result |
| --- | --- |
| `channel_try_send(h, start, size)` | Copy one message into the channel and return its byte length. |
| `channel_peek(h)` | Return the next length without consuming anything. |
| `channel_try_recv(h, dest, limit)` | Copy and remove the oldest message, returning its byte length. |
| `channel_len(h)` | Number of queued messages, including empty ones. |
| `channel_bytes(h)` | Total queued payload bytes. |
| `channel_state(h)` | 0 for open, 1 for closed, 2 for cancelled. |
| `channel_close(h)` | Stop accepting sends and return the number still queued. Repeated closes return the current backlog. |
| `channel_cancel(h)` | Discard the backlog immediately and return the number dropped. Repeated cancellations return zero. |

A successful receive with `ok(0)` consumes one empty message. A peek
describes the front only until another participant changes the queue.
The two rings wrap independently. Each transfer needs at most two
contiguous copies and constant scratch space.

## Retry, drain and cancel

A failed call leaves the channel and the destination unchanged.
Handle and span checks run before state and capacity checks.

| Error | Meaning and next step |
| --- | --- |
| 11 | An open channel lacks a free slot or enough free bytes, or a reader found it empty. Give the other side a turn and retry. |
| 22 | Invalid layout, handle, metadata or span. Check cell and byte units and overlap. |
| 32 | Send after close. Stop producing. |
| 61 | Peek or receive after close with no messages left. Draining is complete. |
| 90 | The message exceeds the entire payload budget. Waiting cannot make it fit. |
| 105 | The next message exceeds the receive limit. Peek for its size and retry with a larger buffer. |
| 125 | Cancellation ended the channel. Send, peek, receive and close report this code. |

With multiple producers, let a coordinator close the channel after the
last producer finishes. Continue receiving until error 61. To abandon
queued work, call `channel_cancel` on an open channel or during a drain.
It takes effect at the next operation and leaves earlier deliveries intact.

## Verify

Run `bootstrap/lib/channel/verify.sh` from the repository root with
Python 3.9 or newer. The verifier checks the seed hashes and signatures,
builds both Linux targets and runs the host binaries. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the absolute path of
the other architecture's user-mode emulator to run both targets and
compare their binaries across both compilers.

[Boundary tests](tests/check.oil) cover workspace edges, overlaps, stale
handles, corrupted metadata, cancellation and draining.
[Deterministic traces](tests/trace.oil) compare 102,400 operations across
25 layouts with a flat queue that shifts on removal. The verifier also
compares the example with Python's CRC-32 and checks partial input and
cancellation after completed batches.
