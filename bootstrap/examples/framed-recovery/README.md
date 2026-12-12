# Recover from a bad controller message

This Oil filter turns two analog sticks into four digital directions.
It reads a stream of binary messages on stdin and replies on stdout.
All samples in one message take effect together. If a sample fails, the
reply identifies it and reports the last committed directions. The next
message can retry immediately.

## Try it

Run from the repository root with Bash and Python 3 on Linux x64 or ARM64.

```bash
set -euo pipefail
case $(uname -m) in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
oil=bootstrap/seeds/oil-$target
app=bootstrap/examples/framed-recovery
sources=(bootstrap/lib/wire/wire.oil bootstrap/lib/frames/frames.oil "$app"/{pad,main}.oil)
flags=(--must-use --strict-borrows)
"$oil" check "${flags[@]}" "${sources[@]}"
"$oil" build "${flags[@]}" "${sources[@]}" -o "$tmp/pad" --target "$target"

python3 - "$tmp/pad" <<'PY'
import struct, subprocess, sys

def frame(*samples):
    payload = b"".join(struct.pack(">Bh", *s) for s in samples)
    return struct.pack(">I", len(payload)) + payload

stream = (frame((0, 700), (3, -600)) +
          frame((0, 0), (4, 900)) +
          frame((0, 500), (3, -400)) + frame())
output = subprocess.check_output([sys.argv[1]], input=stream)
for size, status, detail, *axes in struct.iter_unpack(">IBB4b", output):
    print(status, detail, axes)
PY
```

Each line shows the status, detail and four directions.

```text
0 0 [1, 0, 0, -1]
2 2 [1, 0, 0, -1]
0 0 [1, 0, 0, 0]
0 0 [1, 0, 0, 0]
```

The second message centers axis 0, then names a nonexistent axis 4.
The first edit rolls back. At +500 in the third message, axis 0 stays
positive because it was already held. Starting from neutral, +500 would
leave it neutral. The empty fourth message polls the current directions.

## Protocol

Both directions use a [four-byte big-endian payload length](../../lib/frames/).
A request carries 0–16 consecutive three-byte samples, up to 48 payload
bytes. Each sample has a one-byte axis ID followed by a [signed big-endian
`i16`](../../lib/wire/) position in thousandths of full travel, −1000 to
+1000 inclusive. Axes 0–3 are left X, left Y, right X and right Y.

All axes start neutral. A magnitude of at least 600 engages the indicated
direction. A held direction persists while the sign stays the same and
the magnitude exceeds 400. Otherwise the axis returns to neutral. Samples
run in order, so repeated axes see earlier changes in the same message.

Each complete request within the size limit gets a six-byte reply payload.
Two unsigned bytes give the status and detail, followed by four signed
`i8` directions (−1, 0 or +1) in axis order. Length is checked first,
then each sample's axis and position. Only the first error is reported.

| Status | Meaning | Detail |
| --- | --- | --- |
| 0 | Accepted, including a poll | 0 |
| 1 | Payload length not divisible by three | Payload bytes |
| 2 | Unknown axis | One-based sample number |
| 3 | Position outside the allowed range | One-based sample number |

[The decoder](pad.oil) uses `array_get` and `array_set` to update a copy.
The fold carries `result<Pad, PadError>` so a rejection discards every
tentative edit. [The driver](main.oil) keeps the committed state in four
cells. It gives `frame_feed` separate 31-byte input and 52-byte frame
buffers. A pending frame survives the next read. After a complete frame
the driver resumes at `frame.next` in the same input, even after rejection.
Replies use a separate ten-byte buffer.

EOF between frames exits 0. A length above 48 stops the stream as soon
as its header arrives. At EOF, `frame_finish` rejects a partial header or
payload. Both failures exit 1 with a diagnostic on stderr and preserve
earlier replies. The filter assumes an initial frame boundary and never
scans for a new one. Reported I/O or buffer errors exit 2. A failed write
can leave a partial reply.

## Verify

Run `bootstrap/examples/framed-recovery/verify.sh`. It checks the seed
hashes, builds both Linux targets with both strict flags and runs the
[Python oracle](oracle.py) on the host. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to a user-mode emulator path to run both seeds
and both targets and compare each target's binaries byte for byte.

The oracle checks all axis bytes, every allowed position from each prior
direction, every payload size through 48, rollback at each of 16 sample
positions, all splits and truncations of a full frame, oversized headers
and I/O errors. A live pipe forces single-byte reads, then supplies several
messages together and requires their replies before EOF.
