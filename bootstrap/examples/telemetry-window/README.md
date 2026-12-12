# Watch CPU load over the last three seconds

For each packet at second `t`, print the second, peak CPU load and whether
any sample showed throttling in seconds `t-2` through `t`. Each column uses
only the readings available for that measurement. A dash means there were
none. An idle CPU can report both `0` and `false`.

## Try it

Run from the repository root in Bash on Linux. The filter is a standalone
Oil executable. This example uses small timestamps with seven high bytes
of zero.

```bash
(
    set -euo pipefail
    case $(uname -m) in
        x86_64) target=linux-x64 ;;
        aarch64) target=linux-arm64 ;;
    esac
    tmp=$(mktemp -d)
    trap 'rm -rf -- "$tmp"' EXIT
    oil=bootstrap/seeds/oil-$target
    src=bootstrap/examples/telemetry-window/main.oil
    flags=(--must-use --strict-borrows)
    "$oil" check --json --all "${flags[@]}" "$src"
    "$oil" build "${flags[@]}" "$src" -o "$tmp/monitor" --target "$target"
    printf '%b\0\0\0\0\0\0\0%b%b' \
        '\0'   '\xff' '\xff'  '\x01' '\0'   '\0'   \
        '\x02' '\x5f' '\xff'  '\x03' '\xff' '\x01' \
        '\x05' '\xff' '\xff'  '\x06' '\0'   '\0'   \
        '\x09' '\xff' '\xff' | "$tmp/monitor"
)
```

After the successful check, the monitor prints

```text
0 - -
1 0 false
2 95 false
3 95 true
5 - true
6 0 false
9 - -
```

At second 5 the load from second 2 has expired. The throttle flag from
second 3 still counts. By second 9 both readings from second 6 have expired.

## Packet format and errors

Concatenate ten-byte packets on stdin with no separators.

| Offset | Field | Encoding |
| --- | --- | --- |
| 0–7 | Second | Little-endian unsigned 64-bit integer, strictly increasing |
| 8 | CPU load | 0–100 percent, or 255 for missing |
| 9 | Throttling | 0 for false, 1 for true, or 255 for missing |

[The driver](main.oil) reads just the bytes missing from one packet. It
keeps two previous packets because at most three distinct seconds fit in
the window. [The pure Oil functions](window.oil) check each packet with
`result<Sample, Problem>` and use `Window<u64>` and `Window<bool>` to
compute the two columns. Each window holds three `option<T>` fields.

EOF between packets exits 0. A partial packet at EOF, a repeated or decreasing
second, an invalid load or an invalid flag stops the stream with status 1.
Checks run in that order. Earlier rows stay on stdout and the diagnostic
goes to stderr, for example `stale second 9`. Read errors report the Linux
error number and exit 2. The native text writer exits 2 on a reported write
failure and can leave a partial row without a diagnostic.

## Verify

Run `bootstrap/examples/telemetry-window/verify.sh` with Bash and Python 3.
An optional directory argument selects staged Linux compilers. Both Linux
targets build with strict checks. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64`
on ARM64 to a user-mode emulator path to run both targets and compare
images from both compilers. The [oracle](oracle.py) indexes readings by
second and checks output, diagnostics and exit status, including gaps,
full-width timestamps, invalid bytes, truncation, bytewise pipes and I/O
errors.
