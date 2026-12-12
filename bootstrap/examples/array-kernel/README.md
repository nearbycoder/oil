# Chase a light around eight LEDs

Pick eight brightness digits in clockwise order. Each digit sets one
LED, from `0` (off) to `9` (255). The first row shows your pattern, the
second adds a soft glow, and the next eight move the light clockwise.
The numbers beside each preview are the exact brightness values.

## Run on Linux

From the repository root, compile [main.oil](main.oil) directly with
the native seed. It loads [ring.oil](ring.oil) with `use ring;`.

```bash
case $(uname -m) in
    x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
    aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
esac
tmp=$(mktemp -d)
src=bootstrap/examples/array-kernel/main.oil
"$oil" check --json --all --must-use --strict-borrows "$src" &&
"$oil" build --must-use --strict-borrows "$src" -o "$tmp/ring" &&
"$tmp/ring"
```

```text
|@@      | 255 255   0   0   0   0   0   0
|##:    :| 191 191  64   0   0   0   0  64
|-**:   .|  80 183 171  56   0   0   4  16
|.-*+:   |  30  92 174 153  49   0   1  10
|.:=*+:  |  16  43 101 165 137  43   1   3
| .:=*=. |   6  23  54 107 156 123  38   2
|  .:=+=.|   4  10  30  64 111 147 110  34
|. ..-=+-|  31   6  15  37  72 113 138  99
|-. .:-=+|  89  28   9  20  44  79 114 129
|=-. .:-=| 120  80  26  12  25  51  84 113
```

The default is `99000000`. Try `"$tmp/ring" 90000000` to see the first
LED light up both neighbors, including the last LED. Invalid input
prints a message to stderr and exits 2 before drawing any frames.

## Read the kernel

In [ring.oil](ring.oil), `step` takes one immutable `[u64; LEDS]` and
returns another. [Native arrays](../../tests/native-arrays/) require
constant indices, so you can see all eight windows in the literal.
Every window reads the old frame. Only the next iteration of the
`fold` sees the new values.

Each [pure callback](../../tests/callbacks/) takes the left, center and
right readings. `glow` weights them 1, 2, 1. `clockwise` weights them
14, 1, 1, so most of the light comes from the previous LED. Both round
to nearest with ties up. Array reads have the full `u64` range, so
`level` caps each input at 255. The largest numerator is
`16 * 255 + 8 = 4088`, and the quotient fits in `u8`.

## Verify

Run `bootstrap/examples/array-kernel/verify.sh` with Bash and Python 3.
It builds both Linux targets and runs the host. Set `QEMU_AARCH64` on
x64 or `QEMU_X86_64` on ARM64 to the user-mode emulator path to run both
and compare the two seeds' binaries byte for byte per target.

```bash
QEMU_AARCH64=/usr/bin/qemu-aarch64 bootstrap/examples/array-kernel/verify.sh
```

The [oracle](oracle.py) distributes each input's light to three output
positions. It checks every row, stderr and exit status for all 256 on/off
patterns, intermediate brightness levels, mixed patterns and bad inputs.
