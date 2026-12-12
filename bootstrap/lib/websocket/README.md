# WebSocket frames in freestanding Oil

[frame.oil](frame.oil) reads and writes one [WebSocket frame](https://www.rfc-editor.org/rfc/rfc6455#section-5)
at a time in the packed workspace. It needs only `native`. The caller owns
the transport and supplies complete input and output buffers.

## Example

This example encodes a two-byte server message, decodes it as a client
and prints `2`. Run the commands from the repository root on Linux.

```sh
cd bootstrap/lib/websocket
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d)
cat > "$d/demo.oil" <<'OIL'
fn round_trip() -> result needs { native } {
    let first = packed_set(0, 0);
    let second = packed_set(1, 255);
    let written = try ws_encode(2, true, false, 0, 0, 2, 8, 4);
    let frame = try ws_decode(8, written, false, 16, 2);
    ok(frame.payload_size)
}

fn main() -> unit needs { native, stdout } {
    match round_trip() {
        ok(n) { print(n) }
        err(code) { let failed = fault("frame error", code); }
    }
}
OIL
"$oil" build ../codec/common.oil ../codec/wire.oil ../utf8/codec.oil \
    frame.oil "$d/demo.oil" -o "$d/demo"
"$d/demo"
```

## API

All offsets and sizes count **packed bytes** in the 33,554,432-byte
workspace. Keep the declared input `src, n` and output `dst, cap` ranges
disjoint, including unused capacity. Empty ranges may start at the
workspace end. Errors leave both buffers unchanged. No scratch space
is required.

- `ws_encode(opcode, fin, masked, key, src, n, dst, cap)` takes a payload
  and returns `ok(frame_size)` for the complete wire frame at `dst`.
  For a client frame set `masked` to true and provide a fresh, unpredictable
  32-bit key from the caller's random source. The most significant byte is
  first on the wire. For a server frame set `masked` to false and `key` to zero.
- `ws_header(src, n, expect_masked, limit)` reads only the header, including
  any mask key. It rejects announced payloads above `limit` without waiting
  for payload bytes. It accepts a header without its payload.
- `ws_decode(src, n, expect_masked, dst, cap)` checks the first complete
  frame and copies its unmasked payload to `dst`. The payload limit is
  `cap`. Advance the input by `frame_size` to process a following frame.

For both readers, set `expect_masked` to true when receiving client frames
and false when receiving server frames. The readers return
`result<WsFrame, u64>`. A successful record contains `opcode`, `fin`,
`masked`, `key`, `header_size`, `payload_size` and `frame_size`.
The last field sums the two preceding sizes. The three flags `fin`,
`masked` and `expect_masked` use `bool`. All other arguments and fields
use `u64`.

## Frame checks and limits

The codec uses the shortest legal length encoding, including two or eight
big-endian extension bytes when needed. It rejects the high bit in an
eight-byte length and requires the complete frame to fit the workspace.
Reads and writes take linear time in the payload size. Header parsing
inspects at most 14 bytes.

| Opcode | Meaning | Payload checks |
| --- | --- | --- |
| 0 | Continuation | Opaque bytes |
| 1 | Text | Strict UTF-8 when final |
| 2 | Binary | Opaque bytes |
| 8 | Close | Empty or a two-byte status followed by a UTF-8 reason |
| 9, 10 | Ping, Pong | Opaque bytes |

Controls must be final and carry at most 125 bytes. The supported Close
statuses are 1000–1003, 1007–1014 and 3000–4999. The caller handles any
role-specific status rules. Only encoding and full decoding inspect
payload contents.

| Error | Meaning |
| --- | --- |
| 1 | Invalid packed range |
| 2 | Payload limit, frame size or output capacity exceeded |
| 3 | Overlapping buffers |
| 4 | Incomplete header or payload. Retain the prefix and retry with more bytes |
| 5 | Reserved bits or unsupported opcode |
| 6 | Unexpected masking direction, oversized key or nonzero key on an unmasked frame |
| 7 | Nonminimal length or forbidden high bit |
| 8 | Fragmented or oversized control frame, or one-byte Close payload |
| 9 | Malformed UTF-8 |
| 10 | Unsupported Close status |

This library does no socket I/O, HTTP Upgrade handshake, TLS, key
generation, extension negotiation or session management. The caller
handles Ping replies, the closing handshake, fragment order, message
size limits and reassembly. A scalar can cross frame boundaries. Validate
the entire reassembled text with [UTF-8](../utf8/) before use.

## Verification

Run `bootstrap/lib/websocket/verify.sh` from the repository root. It builds
both Linux targets and runs the host tests. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to an absolute emulator path to run the other target
and compare both seeds' executables for each target.

[Tests](tests.oil) check the two “Hello” frames from
[RFC 6455 section 5.7](https://www.rfc-editor.org/rfc/rfc6455#section-5.7),
all 256 leading bytes, length transitions, mask phases, concatenated
frames, split text, control constraints, truncation and workspace bounds.
