# Receiving fragmented WebSocket messages

[session.oil](session.oil) reassembles text and binary messages from
[WebSocket frames](README.md). It checks frame order, the total message
size and UTF-8 across fragment boundaries. Ping and Pong events arrive
immediately without interrupting the current message. The receiver needs
only `native` and works on packed workspace bytes.

## Example

Run this example from the repository root on Linux. It splits the two
bytes of π across two server frames, then prints the byte count `2`
from the completed text event.

```sh
cd bootstrap/lib/websocket
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d)
cat > "$d/example.oil" <<'OIL'
fn receive_text() -> result needs { native } {
    let a = packed_set(0, 207);
    let b = packed_set(1, 128);
    let first = try ws_encode(1, false, false, 0, 0, 1, 8, 3);
    let last = try ws_encode(0, true, false, 0, 1, 1, 11, 3);
    let s = try ws_session_init(32, 2, false);
    let pending = try ws_session_next(s, 8, wrap_add(first, last));
    let text = try ws_session_next(s, wrap_add(8, pending.consumed), last);
    if pending.opcode == 0 && text.opcode == 1 { ok(text.size) } else { err(11) }
}

fn main() -> unit needs { native, stdout } {
    match receive_text() {
        ok(n) { print(n) }
        err(code) { let failed = fault("receive error", code); }
    }
}
OIL
"$oil" build ../codec/common.oil ../codec/wire.oil ../utf8/codec.oil \
    frame.oil session.oil "$d/example.oil" -o "$d/example"
"$d/example"
```

## Allocation and input

- `ws_session_space(limit)` returns the required packed byte count,
  `143 + limit`. Reserve that entire range starting at `base`. The 143 bytes
  cover 18 bytes of receiver state and a 125-byte control buffer. The
  message buffer holds at most `limit` unmasked payload bytes across all
  fragments. A zero limit permits empty messages and all controls.
- `ws_session_init(base, limit, expect_masked)` returns
  `result<WsSession, u64>`. Supply `true` for client frames arriving at a
  server and `false` for server frames arriving at a client. Keep the
  allocation exclusive and the returned handle intact. Copies of the
  handle share state. Reinitializing discards that state.
- `ws_session_next(s, src, n)` returns `result<WsEvent, u64>` for the first
  frame in the input. Keep the entire input range disjoint from the
  allocation, including unused space and any following frames. On
  success, advance by `event.consumed` wire bytes. On `err(4)`, keep the
  entire prefix and retry when more bytes arrive. The caller buffers
  incomplete wire frames.
- `ws_session_finish(s)` checks for an unfinished message after the last
  complete frame. It returns `ok(0)` at a message boundary, `ok(8)` after
  receiving Close, or `err(13)` while awaiting a continuation. It leaves
  state intact. At EOF, any retained incomplete frame is also an error.

The size and offset arguments use `u64`. All ranges must fit the
33,554,432-byte workspace, including room outside the allocation for the
incoming frame. The payload limit excludes headers, mask keys and control
frames. Processing time is linear in the received bytes. No extra
workspace is required.

## Events

Every successful call consumes one frame. Read `event.opcode` to decide
whether `event.offset` and `event.size` describe an available payload.

| Opcode | Event |
| --- | --- |
| 0 | A fragment was accepted. Both payload fields are zero |
| 1 | Complete UTF-8 text, possibly empty |
| 2 | Complete binary message, possibly empty |
| 8 | Close with its validated payload. Any unfinished message was discarded |
| 9, 10 | Ping or Pong with its unmasked payload |

The payload aliases the receiver allocation. Process or copy it before
the next call. For a message ending with a continuation, the event carries
the original text or binary opcode. A non-final text fragment may end
inside a scalar. Validation resumes on the next continuation, rejecting
invalid prefixes as soon as the offending frame arrives. A final
fragment must end on a scalar boundary.

## Errors and transport responsibilities

The receiver preserves the [frame error codes](README.md#frame-checks-and-limits).
Error 1 also covers an invalid receiver allocation or state, error 2 covers
an oversized aggregate message, and error 9 covers invalid fragmented
text. Failed calls leave the receiver allocation and input unchanged.

| Error | Meaning |
| --- | --- |
| 11 | Unexpected continuation or a new data frame during a fragmented message |
| 12 | Further input after Close |
| 13 | End of input during a fragmented message |

Stop processing the connection on a protocol error. The receiver does no
socket I/O, handshake, key generation or automatic replies. The caller
handles Pong and Close responses, transport shutdown, deadlines and any
frame-count limits. A byte limit alone allows arbitrarily many empty
fragments.

## Verification

Run `bootstrap/lib/websocket/verify-session.sh`. Set `QEMU_AARCH64` on x64
or `QEMU_X86_64` on ARM64 to an absolute user-mode emulator path to execute
both targets and compare both seeds' binaries. The
[tests](session-tests.oil) cover all splits in a mixed UTF-8 message,
all multibyte leads and second bytes, mask phase changes, control
interleaving, malformed input, aggregate limits and workspace boundaries.
