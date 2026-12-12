# Replay clock corrections from a packet log

Two devices send signed corrections in microseconds. Replay a capture on
stdin to see each device's running offset after every batch. If any packet
names an unknown device, repeats or goes backwards in sequence, or takes
an offset outside `i32`, the entire batch is rejected. The output still
shows the last accepted readings. The next batch can retry the correction.

## Run

From the repository root on Linux x64 or ARM64, use Bash and Python 3.
[The array tool](../../tools/oarray/) takes one complete program. Put the
[declarations](schema.oil) before the [signed wire library](../../lib/wire/),
then lower the combined source before passing it to the native seed.

```bash
set -euo pipefail
case $(uname -m) in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
app=bootstrap/examples/packet-log
oil=bootstrap/seeds/oil-$target
bootstrap/tools/oarray/build.sh "$tmp/oarray"
cat "$app/schema.oil" bootstrap/lib/wire/wire.oil "$app/log.oil" "$app/main.oil" |
    "$tmp/oarray" > "$tmp/packet-log.oil"
"$oil" check --strict-borrows --must-use "$tmp/packet-log.oil"
"$oil" build --strict-borrows --must-use "$tmp/packet-log.oil" -o "$tmp/packet-log" --target "$target"

python3 - "$tmp/packet-log" <<'PY'
import struct, subprocess, sys

batches = [
    [(0, 0, 0)],
    [(1, 9, -20), (0, 1, 5)],
    [(1, 10, 100), (0, 1, 1)],
    [(1, 10, 4)],
]
data = bytearray([len(batches)])
for batch in batches:
    data.append(len(batch))
    for packet in batch:
        data.extend(struct.pack(">BHi", *packet))
journal = subprocess.check_output([sys.argv[1]], input=data)
for code, source, mask, a, x, b, y in struct.iter_unpack(">BBBHiHi", journal):
    status = ("accepted", "unknown", "stale", "overflow")[code]
    print(status if code == 0 else f"{status} {source}",
          (a, x) if mask & 1 else "-", (b, y) if mask & 2 else "-")
PY
```

Each pair gives the last sequence and cumulative offset. A dash means the
device has no accepted packet in this capture.

```text
accepted (0, 0) -
accepted (1, 5) (9, -20)
stale 0 (1, 5) (9, -20)
accepted (1, 5) (10, -16)
```

In batch three, device 1 would move from −20 to +80. Device 0 then repeats
sequence 1, so both changes are discarded. Retrying sequence 10 on device 1
adds 4 to the original −20.

## Binary format

All multi-byte fields are big-endian. Concatenate any number of captures.
Start each with a one-byte batch count. Start each batch with a one-byte
packet count followed by that many seven-byte packets. An empty batch
requests a snapshot. Each capture starts with both devices unseen.

| Packet offset | Type | Meaning |
| --- | --- | --- |
| 0 | `u8` | Device 0 or 1 |
| 1 | `u16` | Sequence, strictly increasing per device within a capture |
| 3 | `i32` | Correction to add in microseconds |

Gaps are allowed. Sequence 65535 has no successor within a capture. Start
a new capture to reset both sequences and offsets.

[The filter](main.oil) writes one 15-byte row per complete batch on stdout,
in input order, with no other headers.

| Row offset | Type | Meaning |
| --- | --- | --- |
| 0 | `u8` | 0 accepted, 1 unknown device, 2 stale sequence, 3 offset overflow |
| 1 | `u8` | First failing device ID, or 0 on success |
| 2 | `u8` | Bit 0 for device 0 present, bit 1 for device 1 present |
| 3, 9 | `u16` | Last accepted sequence for devices 0 and 1 respectively |
| 5, 11 | `i32` | Running offset for devices 0 and 1 respectively |

An absent reading occupies six zero bytes. The mask distinguishes this
from a real sequence 0 with offset 0. Rejections let processing continue.
Clean EOF between captures exits 0. Truncation exits 1 after any completed
rows. Reported I/O or buffer errors exit 2. A failed write can leave a
partial row.

## How the edits work

[The log](log.oil) is a `[Reading; 2]`. Each nongeneric record holds an
inline `option<u64>` for the sequence and an `i32` offset. Two words for
the option and one for the offset make six words per log, within the
seven-word limit for a checked update's result.

`array_get` checks the device ID before looking at the option. The addition
uses a wider signed intermediate and checks both endpoints. `array_set`
returns a new log. The inner fold carries `result<[Reading; SOURCES], Rejection>`
so every packet sees the previous tentative edit. On the first error the
outer fold keeps its original log. Only the input and reply buffers and a
short-read counter use mutable workspace.

## Verify

Run `bootstrap/examples/packet-log/verify.sh`. It builds both Linux targets
and runs [a Python oracle](oracle.py) on the host. Set `QEMU_AARCH64` on
x64 or `QEMU_X86_64` on ARM64 to a user-mode emulator path to run both
toolchains and compare the lowered Oil and each target image byte for byte.

The oracle uses a dictionary, Python integers and network-order structs.
It checks all source bytes and batch lengths, rejection at every position
in a full batch, signed endpoints, retries, capture boundaries, bytewise
input, truncated prefixes and I/O failures.
