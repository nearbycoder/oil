# Mix stereo PCM to mono

`pcm` reads raw signed 16-bit little-endian audio from stdin. Each frame
contains a left sample followed by a right sample. It writes one signed
16-bit little-endian sample per frame to stdout at the same sample rate.
Use headerless PCM. The filter does no WAV parsing or resampling.

## Run on Linux

From the repository root in Bash, build with the seed for your CPU.
The executable needs only the Linux kernel.

```bash
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
tmp=$(mktemp -d)
example=bootstrap/examples/pcm
"bootstrap/seeds/oil-$target" build --strict-borrows --must-use "$example/main.oil" -o "$tmp/pcm"

# Four stereo frames (1000, -500), (30000, 30000), (32767, -32768), (-32768, 32767)
printf '\xe8\x03\x0c\xfe\x30\x75\x30\x75\xff\x7f\x00\x80\x00\x80\xff\x7f' >"$tmp/stereo.raw"
"$tmp/pcm"        <"$tmp/stereo.raw" | od -An -td2  # 250 30000 0 0
"$tmp/pcm" 64 64  <"$tmp/stereo.raw" | od -An -td2  # 500 32767 -1 -1
"$tmp/pcm" 64 -64 <"$tmp/stereo.raw" | od -An -td2  # 1500 0 32767 -32768
```

The two optional gains are integers from `-128` through `127`, in units
of 1/64. Use one to three decimal digits with an optional leading minus.
The default `32 32` averages the channels. Use `64 0` to extract the left
channel or `64 -64` to cancel audio common to both channels.

## Where the bounds come from

In [mix.oil](mix.oil), each `i16` sample multiplies an `i8` gain. A product
has magnitude at most 4,194,304, so the sum fits in `i32` even with both
samples at −32,768 and both gains at −128. The mixer divides the sum by 64
once, rounding toward zero. For example, averaging two samples of 1 gives
1. Dividing the two products separately would lose both halves.

`clip(x: i32) -> i16` returns −32,768 below the lower limit and 32,767
above the upper limit. In the remaining branch the two guards prove that
`x` itself fits. Oil checks these [signed widths](../../tests/signed-narrow/)
at compile time and stores each value in a full word.

[s16le.oil](s16le.oil) handles the wire representation separately. It moves
eight bits between unsigned and signed values using bounded record fields.
The high byte carries the sign. Encoding adds 65,536 to negative samples
before splitting the resulting nonnegative word into two bytes.

[main.oil](main.oil) processes up to 1,024 frames in place per read,
preserving up to three trailing bytes for the next read. Clean EOF exits 0.
An incomplete final frame exits 1 after writing all complete frames.
Invalid gains, usage errors and reported I/O failures exit 2. Diagnostics
go to stderr. A failed write can leave a partial output stream.

## Verify

Run [verify.sh](verify.sh) with Bash and Python 3. It builds both Linux
targets and runs the host suite. To run both suites and compare both
seeds' output byte for byte, set `QEMU_AARCH64` on x64 or `QEMU_X86_64`
on ARM64 to the user-mode emulator path.

```bash
bootstrap/examples/pcm/verify.sh
# On Linux x64 with qemu-aarch64 installed
QEMU_AARCH64="$(command -v qemu-aarch64)" bootstrap/examples/pcm/verify.sh
```

[boundaries.oil](boundaries.oil) tests clipping directly, including both
`i32` extremes. The script checks that omitting either guard, narrowing a
product or exceeding the gain range fails to compile. [signals.py](signals.py)
checks all 65,536 sample values on each channel, compares impulses, edge
pairs and triangle waves against integer arithmetic, and exercises split
frames, incomplete input, bad arguments and I/O errors.
