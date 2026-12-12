# Cooperative local stream reactor

[reactor.oil](reactor.oil) runs [cooperative tasks](../tasks/) alongside
up to 16 nonblocking streams on either Linux target. Each call to `reactor_step`
dispatches one task or attempts one accept, read or write. An I/O turn
transfers at most 4,096 bytes and can make one bounded readiness wait.
The application owns the outer loop.

The reactor owns one Unix-domain or loopback listener. Each client has
an independent buffer and deadline. A client partway through a request
or unable to receive a reply leaves other clients free to progress.
When all configured slots fill, new connections stay in the kernel
backlog until a slot opens. The [runtime](../../README.md#local-streams-and-time)
also has a separate blocking stream slot.

## Try the echo servers

The [multiplex example](../../examples/multiplex/) accepts eight peers
and serves them in round-robin order. Its walkthrough holds back half a
frame header until a second client has received a complete reply.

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
"../../seeds/oil-$target" build ../../oil.oil -o "$d/oil"
"$d/oil" build ../tasks/tasks.oil timers.oil scheduler.oil \
    reader.oil writer.oil reactor.oil ../ascii.oil ../parse.oil example.oil \
    -o "$d/example"
python3 -B test_local.py "$d/example"
```

To run [the one-peer example](example.oil) yourself, use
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
All arguments below are `u64`. Reserve `reactor_multi_cells(limit, slots, peers)`
cells starting at `r`. Its success value is
`23 + 6 * slots + (13 + limit) * peers`. Use at least one task slot
and 1–16 peers. A zero payload limit permits only empty
frames. The span must fit within the 4,194,304-cell workspace and stay
private, including any overlapping packed storage.

For one peer, `reactor_cells(limit, slots)` and
`reactor_start(r, listener, limit, frame_ms, slots)` retain the original
storage requirement of `36 + limit + 6 * slots` and the same events.

1. Pass a fresh `local_listen(path)` or `loopback_listen(port)` handle to
   `reactor_start_multi(r, listener, limit, frame_ms, slots, peers)`. It returns
   `ok(r)` on success, including at cell zero. On failure the caller
   still owns the listener and must close it. Use a positive budget
   whose sum with the current monotonic millisecond tick fits 63 bits.
2. Use `g = reactor_tasks(r)` for `task_spawn`, cancellation, timers and
   joins. Let the reactor dispatch this group exclusively. Handle each
   successful `reactor_step(r, cap_ms)` result using the table below.
3. Call `reactor_shutdown(r)` on every exit after successful startup,
   including errors. It closes every peer, closes the listener, cancels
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
| 4 | The peer has closed. Inspect `reactor_closed_peer(r)` and `reactor_reason(r)`. |
| Above 4 | A running task handle. Execute one bounded step and end its turn. |

For events 1–3, `reactor_peer(r)` identifies the stream for that event.
On event 4 it returns zero, and `reactor_closed_peer(r)` identifies the
invalidated stream. Read event data before dispatching again.

For event 2, `reactor_data(r)` gives the first payload cell and
`reactor_size(r)` gives the byte count. Use one byte per cell. The echo
handler calls `reactor_reply(r, reactor_size(r))`. To change the response,
initialize every outgoing byte in that same area, then call
`reactor_reply(r, count)` with at most `limit` bytes. It returns
`ok(count)` and takes back the buffer. These two accessors return zero
outside event 2. Payload storage is reused without erasing old bytes.

`reactor_cancel(r, peer)` closes the matching stream in any slot,
discards any partial frame, records reason 125 and immediately returns
`ok(1)`. It preserves any other peer's borrowed frame and produces no
later event. An absent or stale peer returns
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
budget. At or beyond its deadline a peer's next turn closes it.
A wait ends at the earliest of the next task, any frame deadline, caller cap
or 60 seconds. Ready work and a zero cap suppress waiting.

The [reader](reader.oil) stops at each frame boundary. The [writer](writer.oil)
keeps one pending reply and its unsent suffix per stream. During a
reply, the reactor polls that stream for output only. Pipelined input
stays in the kernel until the reply drains. Every vacant slot polls the
listener. The reactor chooses the next ready or expired slot after the
previous turn, wrapping at the end of the table.

## Linux stream primitives

`local_try_accept(listener)` returns a fresh nonblocking handle when a
connection is queued. It returns `err(11)` for an empty queue and
`err(16)` when all 16 nonblocking slots are occupied. A full table
leaves the next connection queued. Closing a listener leaves its accepted
streams usable. Closing a stream frees its slot and invalidates the handle.

`local_poll(start, count, timeout_ms)` requires
`native, local`. Reserve 1–18 consecutive triples of cells starting at
`start`, each holding a handle, a requested event mask and a result
mask. Request 1 for input, 4 for output or 5 for both. A successful call
returns the number of ready entries and replaces every result mask,
including zeros for idle entries. Duplicate handles count separately.
Error (8) and hangup (16) can appear even when unrequested. Attempt I/O to
distinguish EOF, progress and errors. A timeout of zero polls immediately,
and the maximum wait is 60,000 ms. Invalid spans, counts, event masks or
timeouts return `err(22)`. Any stale handle returns `err(9)`. On failure
all result cells retain their previous values.

## Standalone scheduling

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
use the otherwise free blocking slot as a private test client. They cover
cancelling another stream during a borrow, stale handles and cleanup
after a failed close with all 16 slots occupied. The
[local suite](test_local.py) checks stalled and trickling clients, timer
progress, queued connections, binary frames, disconnects, backpressure
and socket cleanup. Its single-frame write timeout and mid-write disconnect
case is skipped if the kernel default send buffer exceeds 262,144 bytes.
Run `python3 -B bootstrap/tests/local/listener.py` from the repository
root for the [multiplex tests](../../tests/local/multiplex.py), including
concurrent progress, capacity, expiry and slot reuse. Both verification
scripts use the checked-in seeds. The example commands above and in the
[multiplex walkthrough](../../examples/multiplex/) build a temporary
compiler from source so they also work before the seeds are refreshed.
