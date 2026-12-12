# One local request with scoped cleanup

[session_once](session.oil) binds a private Unix stream socket, accepts
one client, calls your handler for one complete frame and sends one reply.
It joins the session task, closes the stream and closes the listener before
returning. One [deadline](../deadline/) covers the entire call through the
last write. The freestanding executable runs on Linux x64 and ARM64.

## Try the ASCII converter

Run this from the repository root in Bash. The [example](example.oil)
uppercases ASCII letters, preserves NUL and rejects high bytes. It accepts
up to 65,536 bytes and waits at most five seconds for the exchange.

```bash
cd bootstrap/lib/session
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
d=$(mktemp -d /tmp/oil-session.XXXXXXXX)
trap 'rm -rf -- "$d"' EXIT
"../../seeds/oil-$target" build --strict-borrows \
    ../deadline/{deadline,clock}.oil ../tasks/tasks.oil \
    ../reactor/{timers,reader,writer}.oil io.oil session.oil example.oil \
    -o "$d/upper" --target "$target"
python3 - "$d" <<'PY'
import socket, subprocess, sys, time
from pathlib import Path

folder = Path(sys.argv[1])
path = folder / "upper.sock"
with subprocess.Popen([folder / "upper", path]) as server, socket.socket(socket.AF_UNIX) as client:
    client.settimeout(6)
    while server.poll() is None:
        try:
            client.connect(str(path))
            break
        except (FileNotFoundError, ConnectionRefusedError):
            time.sleep(0.005)
    client.sendall(b"\0\0\0\x04Oil\0")
    with client.makefile("rb") as reply:
        assert reply.read() == b"\0\0\0\x04OIL\0"
    assert server.wait(timeout=6) == 0
    assert not path.exists()
PY
```

The program prints `4` after cleanup.

## Supply a handler

Replace `example.oil` with your application. Define one function named
`session_handle` in the bundle. For example, this echoes any complete frame.

```oil
fn session_handle(frame: SessionFrame) -> result<u64, SessionRejection> {
    ok(frame.size)
}
```

Call `session_once(path, start, limit, d)` with a `bytes` path, two `u64`
values and a `Deadline` from `deadline_start(timeout_ms)`. The call needs
`native, local, clock` and returns `result<SessionReceipt, SessionError>`.
You can pass the same absolute budget to several calls or schedule an
earlier cancellation with `deadline_cancel_at`. Cancellation wins a tie.

* Reserve `session_cells(limit)` consecutive workspace cells at `start`.
  The pure planner returns `ok(32 + limit)` for limits 0 through 4,194,272
  and `err(22)` otherwise. The entire range must fit in 4,194,304 cells.
  Zero capacity permits an empty frame. Keep this range private, including
  overlapping packed bytes. Start with fresh cells and leave the first 19
  cells intact between calls to preserve [task generations](../tasks/).
  After 2^41 − 1 spawns the task group reports code 75 on another spawn.
  The session still closes the accepted peer and listener.
* The handler may require `native`. The compiler checks the call in a
  function with only that capability. No listener or stream handle is
  supplied. Use `frame.size` for the input length and `frame.limit` for
  the capacity. Treat `group` and `task` as opaque.
* `session_get(frame, i)` reads one initialized byte. `session_put(frame, i, byte)`
  takes a `u8` and overwrites a byte or appends at the first uninitialized
  index. Both need `native` and return `result<u64, SessionRejection>` with
  the byte on success. Indices start at zero. An invalid index gives code
  34 and a stale frame gives 116, each with the attempted index as detail.
  Copies refer to the same buffer and expire when the task ends.
* Return `ok(count)` to send that many initialized bytes from offset zero.
  The request starts out initialized, so returning its length echoes it.
  Gaps are rejected. Returning more than the initialized length rejects
  the request with code 90 and the requested count. Old storage is reused
  without erasing it. Return `err(SessionRejection(code, detail))` to close
  without a reply. Both fields retain all 64 bits, including through `try`.

## Wire protocol and cancellation

Use a four-byte unsigned big-endian payload length followed by that many
binary bytes in each direction. Both lengths must fit `limit`. The
[reader](../reactor/reader.oil) stops at the frame boundary and the
[writer](../reactor/writer.oil) retains the unsent suffix across short
writes. Each transfer uses at most 4,096 cells, one per byte.

After the request, the client can send one CAN byte (`0x18`) to cancel.
Any other trailing byte observed before completion is a protocol error.
There is no pipelining. Inside the frame `0x18` is ordinary data.
A client can also half-close its write side after a complete request and
still read the reply. Closing before sending anything cancels the session.
EOF inside a frame is truncation.

The [I/O loop](io.oil) checks for queued cancellation before calling the
handler. While sending, it polls for both control input and output space,
giving control input priority even if the writer is blocked. It samples
the monotonic clock before and after each poll and checks the cutoff again
after sending. A single wait is capped at the remaining budget or 60,000 ms,
whichever is shorter. Partial progress never resets the budget.

Cancellation is cooperative. Keep the handler bounded. The library cannot
interrupt a running handler or kernel call, undo a handler's changes or
retract sent bytes. A late cancellation can race the final send. The OS
may resume the program after the requested timeout.

## Outcomes and ownership

A success reports `request` and `reply` payload lengths. On error inspect
`kind` before interpreting `code` and `detail`.

| Kind | Meaning |
| --- | --- |
| `SESSION_IO` | Setup, task, clock, protocol or I/O error. Examples include 16 for a busy listener, 22 for invalid storage, 74 for truncation or invalid control input, and 90 for an oversized request. |
| `SESSION_REJECTED` | Handler or buffer rejection, preserving both fields even for codes such as 110 or 125. |
| `SESSION_CANCELLED` | 125 for CAN, early EOF or scheduled cancellation. A broken pipe or reset retains 32 or 104. |
| `SESSION_EXPIRED` | 110 when the exclusive cutoff has been reached. |
| `SESSION_RELEASE` | The exchange succeeded but cleanup failed. The code is the first release error. |

`sent` counts wire bytes accepted by the kernel, including any part of the
four-byte reply header. It can include the whole reply on a late failure.
It does not confirm delivery.

The public operation takes a pathname and acquires its own listener.
A failed listen leaves an existing listener alone. Each successful
acquisition surrounds its entire fallible body with one release site.
A spawned task finishes or is cancelled and gets one join. Each acquired
socket gets one close attempt, even when an earlier cleanup failed. The
body's error takes priority. The independent `task_error`, `peer_error` and
`listener_error` fields are zero unless that cleanup failed. Never retry
a close on an invalidated handle.

Use a fresh 1–107 byte pathname in a directory only you can modify. The
[Linux runtime](../../README.md#local-streams-and-time) permits one listener
per process. It checks device and inode before removing the socket. A
detected replacement survives and produces listener error 116. The check
and removal are separate system calls. Process termination, traps, forged
frames or direct interference with the task group or workspace can bypass
the library's guarantees. No compiler unwinding is involved.

## Verify

Run `bootstrap/lib/session/verify.sh` from the repository root. The verifier
requires Linux, Python 3 and access to its own child processes' file descriptor
lists in `/proc`. It builds both targets and runs the host. Set `QEMU_AARCH64`
on x64 or `QEMU_X86_64` on ARM64 to the emulator path to run both and
compare both seeds' images byte for byte.

The [socket tests](tests/verify.py) use private temporary paths. They check
[repeated use](tests/server.oil) under a 24-descriptor limit, stale frames,
overlapping listener attempts, replacement by another live listener, typed
errors, trickling input, cancellation and expiry during backpressure. The
blocked-write checks require a 2 MiB reply to exceed the Unix socket send
buffer. An additional [instrumented build](tests/probe.oil) checks handle
identity, close order and terminal task state, injects interrupted and
would-block sends, limits real sends to 37 bytes and simulates a peer close
error after the actual close. The example and ordinary server run unchanged.
