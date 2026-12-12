# Route binary room readings

This Oil program reads four-byte sensor frames from stdin. It sends
open doors and humidity at or above 80% to the `alert` topic and other
readings to `log`. Both topics share stdout. A downstream consumer can
select a room or reading by its path.

From the repository root, run this example in Bash on Linux.

```bash
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
example=bootstrap/examples/frame-router
tmp=$(mktemp -d)
"bootstrap/seeds/oil-$target" build "$example/main.oil" -o "$tmp/router"
printf '\x03\x01\x4f\x4d\x03\x01\x50\x52\x0f\x02\x01\x0c\x01\x02\x00\x03' | "$tmp/router"
```

The first two frames cross the humidity threshold in room 3.

```text
log/3/humidity 79
alert/3/humidity 80
alert/15/door open
log/1/door closed
```

## Wire format

Frames follow each other without separators. Each field occupies one
unsigned byte. For the first frame, `03 ^ 01 ^ 4f` gives `4d` in hex.

| Offset | Field | Allowed values |
| --- | --- | --- |
| 0 | Room | 1 through 15 |
| 1 | Kind | 1 for relative humidity, 2 for a door switch |
| 2 | Value | Humidity from 0 through 100, or 0 for closed and 1 for open |
| 3 | Check | Bitwise XOR of the preceding three bytes |

The router buffers one frame and emits a line as soon as it validates
the whole frame. A clean EOF, including empty input, exits 0. An incomplete
frame, bad check byte or invalid field stops the stream at the first error
with status 1. Earlier lines remain on stdout. The diagnostic on stderr
includes the offending byte in decimal or the number of bytes received
for an incomplete frame. For example, the following frame has a correct
check byte but reports `invalid humidity 101`.

```bash
printf '\x01\x01\x65\x65' | "$tmp/router"
```

A read failure reports the Linux error number and exits 2. A write
failure can leave a partial line. The XOR check can miss errors that
cancel each other. The router assumes the stream begins on a frame
boundary and makes no attempt to resynchronize.

## Implementation and verification

[protocol.oil](protocol.oil) defines the checked constants and pure
validation functions. A valid `Frame` carries the proven room range.
Decoding gives `result<Reading, Problem>`. In [main.oil](main.oil),
`try` propagates either validation error before any output. Guarded
match arms select the alert cases. `escalate<T>` updates only the
`alert` field of a `Message<u64>` or `Message<bool>`, preserving the
room and typed reading. Routing needs only `stdout`. The input loop
uses `stdin` and `native` to assemble short reads in four workspace
cells plus one count cell.

Run `bootstrap/examples/frame-router/verify.sh` from the repository root.
The script accepts an optional directory of Linux seeds. It builds both
x64 and ARM64 images and runs the host tests. Set `QEMU_AARCH64` on x64
or `QEMU_X86_64` on ARM64 to the guest emulator path to build with both
seeds, compare the images byte for byte per target and run both suites.
The checks cover all 1,545 valid frames, split input before EOF, malformed
frames, unreadable stdin and a failed output write when `/dev/full` exists.
