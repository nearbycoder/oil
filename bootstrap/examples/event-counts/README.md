# Count events from a binary stream

Each byte on stdin is one event ID from 0 through 7. For example, a
device with eight buttons can send the button number on every press.
ID 0 is a NUL byte. The ASCII digit `0` would send ID 48. There are no
separators or trailing newlines.

## Run on Linux

From the repository root in Bash, build the current [native compiler](../../oil.oil)
in a temporary directory. Older seeds can build this compiler but may
lack `array_get`. Compile [main.oil](main.oil) directly.

```bash
(
    set -euo pipefail
    case $(uname -m) in
        x86_64) target=linux-x64 ;;
        aarch64) target=linux-arm64 ;;
    esac
    tmp=$(mktemp -d)
    trap 'rm -rf -- "$tmp"' EXIT
    flags=(--must-use --strict-borrows)
    src=bootstrap/examples/event-counts/main.oil
    "bootstrap/seeds/oil-$target" build "${flags[@]}" bootstrap/oil.oil -o "$tmp/oil"
    "$tmp/oil" check --json --all "${flags[@]}" "$src"
    "$tmp/oil" build "${flags[@]}" "$src" -o "$tmp/counts"
    printf '\x07\x00\x07\x03\x07\x00' | "$tmp/counts"
)
```

At EOF the filter prints each ID and its count, then the total. An empty
stream gives nine rows of zero counts. The six events above produce

```text
0 2
1 0
2 0
3 1
4 0
5 0
6 0
7 3
total 6
```

The first invalid ID stops the filter immediately, with empty stdout and
status 1. For example, `printf '\x07\x00\xff\x08'` produces
`invalid event ID 255 at byte 2` on stderr. Offsets start at zero and
include previous reads. A stream exceeding the `u64` event limit also
exits 1. Reported I/O failures exit 2. A failed write can leave partial
output.

## Follow one press

Only `main` needs stdin. It reads up to 4096 bytes and passes a borrowed
slice of the bytes received to `count_block`. A fold carries an immutable
`[u64; 8]`. For each byte, `array_get(table, id)` returns `ok(previous)`
or `err(id)`. The pure `increment` helper selects one of eight constant
slots for [array_with](../../tests/array-with/). Only the next iteration
sees the updated table. On failure, `reject` uses stdout capture to format
the ID in memory and `fault_status` to send the diagnostic to stderr.

The zeroed workspace holds eight counters and the total between reads.
The input buffer and diagnostic scratch space follow them. Checking the
new total before the fold bounds every counter and offset, so none of
the additions can saturate.

## Verify

Run [verify.sh](verify.sh) with Bash and Python 3. By default it builds
temporary compilers from source. Pass a directory of already staged
`oil-linux-x64` and `oil-linux-arm64` binaries to exercise them directly.

```bash
QEMU_AARCH64=/usr/bin/qemu-aarch64 bootstrap/examples/event-counts/verify.sh
```

On ARM64 set `QEMU_X86_64` instead. Without an emulator the verifier builds
both targets and runs the host. With one it runs both and compares each
target's binaries byte for byte. The [Python oracle](oracle.py) checks
stdout, stderr and status for all 256 input bytes, mixed streams spanning
many reads, errors around block boundaries, bytewise pipes and I/O failures.
