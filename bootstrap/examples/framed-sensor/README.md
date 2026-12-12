# Expand a linear encoder stream

A sensor sends a starting position and a batch of small movements in
micrometres. This Oil filter reads those batches from stdin and writes
one frame of absolute positions to stdout per batch. Each batch starts
fresh, so sensors can share a stream.

From the repository root in Bash on Linux, try sensor 7 starting at −2
and moving +5, −4 and +256.

```bash
cd bootstrap/examples/framed-sensor
case $(uname -m) in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
tmp=$(mktemp -d)
"../../seeds/oil-$target" build --strict-borrows --must-use \
    ../../lib/wire/wire.oil ../../lib/frames/frames.oil main.oil -o "$tmp/sensor"
printf '\x00\x00\x00\x0b\x07\xfe\xff\xff\xff\x05\x00\xfc\xff\x00\x01' \
    | "$tmp/sensor" | od -An -tx1 -w32
```

The reply contains 3, −1 and 255.

```text
00 00 00 0d 07 00 00 00 03 ff ff ff ff 00 00 00 ff
```

Both directions use a [four-byte big-endian payload length](../../lib/frames/).
The first payload byte is the sensor ID (1–255).

| After the ID | [Signed fields](../../lib/wire/) | Payload bytes including ID |
| --- | --- | --- |
| Request | Little-endian `i32` start, then 1–128 little-endian `i16` movements | 5 + 2 per movement |
| Reply | One big-endian `i32` position after each movement | 1 + 4 per movement |

[main.oil](main.oil) requests only the bytes missing from the header or
payload. It rejects lengths above 261 immediately. [sensor.oil](sensor.oil)
borrows the request and stages the reply in a separate buffer. If any
position exceeds the signed 32-bit range, the typed error carries its
one-based step number and the whole batch is discarded.

EOF between frames exits 0. Truncation, invalid input or overflow stops
the stream at the first error with status 1 and a diagnostic on stderr.
Earlier replies remain intact. Reported I/O failures exit 2 and a write
failure can leave a partial reply.

Run `./verify.sh` here with Bash and Python 3 on Linux. It checks strict
borrow rejection, builds both Linux targets and runs the host against
[an independent oracle](oracle.py), including bytewise pipe reads and
every truncated prefix of a maximum frame. Set `QEMU_AARCH64` on x64
or `QEMU_X86_64` on ARM64 to the emulator path to run both targets and
compare both seeds' output byte for byte.
