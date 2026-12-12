# Cooperative local stream reactor

[reactor.oil](reactor.oil) runs [cooperative tasks](../tasks/) alongside
a private Unix socket on either Linux seed. Each call to `reactor_step`
dispatches one task or attempts one accept, read or write. An I/O turn
transfers at most 4,096 bytes and can make one bounded readiness wait.
The application owns the outer loop.

The [runtime](../../README.md#local-streams-and-time) has one listener and
**one nonblocking accepted stream**. Further connections stay in the
kernel backlog until that stream closes. A peer can send multiple requests
on the same connection. An application that wants a per-peer quota can
cancel the peer after a chosen number of replies. The reactor leaves the
separate blocking slot free. It needs no TCP bridge or foreign library.

## Try the echo server

From the repository root on Linux, run this smoke test in Bash. The only
Python code is the test client.

```bash
cd bootstrap/lib/reactor
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
d=$(mktemp -d /tmp/oil-echo.XXXXXXXX)
trap 'rm -rf -- "$d"' EXIT
"../../seeds/oil-$target" build ../tasks/tasks.oil timers.oil scheduler.oil \
    reader.oil writer.oil reactor.oil ../ascii.oil ../parse.oil example.oil \
    -o "$d/example"
python3 -B test_local.py "$d/example"
```

To run [the example](example.oil) yourself, use
`"$d/example" "$d/echo.sock" 3 1000` in the same shell. Supply a fresh
path of 1–107 bytes in a directory only you can change. The server prints
`ready`, then echoes three frames across one or more connections. Each
request and its reply share a 1,000 ms budget. The last two arguments
accept 1–65,536 replies and 1–60,000 ms respectively, in up to five
decimal digits. A service timer stops the example after ten seconds.
A one-shot task prints `tick` about 50 ms after the first accept if still
running. Only the first frame timeout prints `timeout`. Successful
completion exits 0. Invalid arguments, service expiry and fatal errors
exit 2.

Frames use the [streams](../streams/frames.oil) four-byte unsigned
big-endian payload length, followed by that many bytes. For example,
`00 00 00 02 48 69 00 00 00 00` sends “Hi” followed by an empty request.
The echo server accepts up to 262,144 payload bytes, including NULs.

## Drive a reactor

Build the first six sources in the command above with your own main.
All arguments below are `u64`. Reserve `reactor_cells(limit, slots)`
cells starting at `r`. Its success value is `36 + limit + 6 * slots`.
Use at least one task slot. A zero payload limit permits only empty
frames. The span must fit within the 4,194,304-cell workspace and stay
private, including any overlapping packed storage.

1. Call `local_listen(path)`. Pass its fresh listener handle to
   `reactor_start(r, listener, limit, frame_ms, slots)`. It returns
   `ok(r)` on success, including at cell zero. On failure the caller
   still owns the listener and must close it. Use a positive budget
   whose sum with the current monotonic millisecond tick fits 63 bits.
2. Use `g = reactor_tasks(r)` for `task_spawn`, cancellation, timers and
   joins. Let the reactor dispatch this group exclusively. Handle each
   successful `reactor_step(r, cap_ms)` result using the table below.
3. Call `reactor_shutdown(r)` on every exit after successful startup,
   including errors. It closes the peer, closes the listener, cancels
   unfinished tasks and joins all remaining slots. It attempts all cleanup
   before returning a failure. Release any application-owned resources
   separately. Listener error 116 means the socket name was replaced and
   the replacement was preserved. An abrupt process exit can leave a path.

| Event | Action |
| --- | --- |
| 0 | Partial progress or idle wait. Dispatch again. |
| 1 | New connection. Save `reactor_peer(r)` if later work might cancel it. |
| 2 | A complete frame is available. Reply or cancel before the next I/O turn. |
| 3 | The whole reply was sent. The next request budget has started. |
| 4 | The peer has closed. Inspect `reactor_reason(r)`. Dispatch again to accept a new peer. |
| Above 4 | A running task handle. Execute one bounded step and end its turn. |

For event 2, `reactor_data(r)` gives the first payload cell and
`reactor_size(r)` gives the byte count. Use one byte per cell. The echo
handler calls `reactor_reply(r, reactor_size(r))`. To change the response,
initialize every outgoing byte in that same area, then call
`reactor_reply(r, count)` with at most `limit` bytes. It returns
`ok(count)` and takes back the buffer. These two accessors return zero
outside event 2. Payload storage is reused without erasing old bytes.

`reactor_cancel(r, peer)` closes only the matching current stream,
discards any partial frame, records reason 125 and immediately returns
`ok(1)`. It produces no later event. An absent or stale peer returns
`err(116)`, so a delayed task cannot close a successor. Independent
tasks survive the disconnect. Use `task_cancel(g, task, reason)` and
`task_join(g, task)` to release a task that is no longer needed.

Peer reasons include 0 for clean EOF, 74 for truncation, 90 for a length
over the limit, 110 for expiry and kernel errors such as 32 for a broken
pipe. A malformed peer only ends its own session. A failed step returns
`err(code)` for a caller, clock, listener, wait or cleanup error.
Common caller errors are 22 for invalid dimensions or inactive state,
16 for an unfinished turn or a misplaced reply, and 75 for time overflow.
The step requires `native, local, clock`. Startup, peer cancellation and
shutdown require `native, local`. Accessing the payload and queueing a
reply require `native`.

## Scheduling and backpressure

Runnable tasks alternate with I/O in FIFO order. End a task turn with
`task_yield`, `task_sleep_until`, `task_finish` or `task_cancel`.
`reactor_sleep(g, task, now, delay)` checks the sum and arms a task timer.
Use `monotonic_ms()` for real time. The group promotes expired tasks in
deadline order, breaking ties in sleep order. Promotion and cancellation
work is bounded by the configured slot count. The application must keep
its own work bounded too. A blocking handler holds up the entire loop.

The deadline starts on accept or completion of the previous reply.
Partial reads, request processing and short writes all consume that same
budget. At or beyond the deadline the next I/O turn closes the peer.
A wait ends at the earliest of the next task, frame deadline, caller cap
or 60 seconds. Ready work and a zero cap suppress waiting.

The [reader](reader.oil) stops at each frame boundary. The [writer](writer.oil)
keeps a single pending reply and its unsent suffix. Pipelined input stays
in the kernel until the reply drains. After a blocked send the reactor
paces retries two milliseconds apart. `local_wait` reports input, hangup
and errors only. When input keeps one socket readable, the reactor yields
and tries waiting on the other. **If both stay readable**, for example
with pipelined data and a queued connection, polls can return immediately
and consume a CPU until progress, cancellation or expiry. Keep deadlines
short for slow receivers.

The [scheduler](scheduler.oil) and [timer helpers](timers.oil) also work
with synthetic ticks. Reserve `reactor_schedule_cells(slots)` cells,
initialize `s` with `reactor_schedule(start, slots)`, and use
`reactor_group(s)` for tasks. `reactor_turn(s, now)` returns zero for
I/O or a task handle. Supply nondecreasing 63-bit ticks. Between turns,
`reactor_wait_ms(g, now, io_deadline, cap)` computes the bounded wait.

## Verification

Run `bootstrap/lib/reactor/verify.sh` from the repository root. It checks
the seed hashes and a missing clock capability, builds both targets and
runs the host tests. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64
to the absolute emulator path to run each seed and target and compare
the two binaries for each program and target byte for byte.

[Unit tests](test_units.oil) use deterministic ticks for ordering,
cancellation and deadline boundaries. [Cancellation tests](test_cancel.oil)
use the otherwise free blocking slot as a private test client. The
[local suite](test_local.py) checks stalled and trickling clients, timer
progress, queued connections, binary frames, disconnects, backpressure
and socket cleanup. Its single-frame write timeout and mid-write disconnect
case is skipped if the kernel default send buffer exceeds 262,144 bytes.
