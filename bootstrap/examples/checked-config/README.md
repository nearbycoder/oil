# Check a port setting

Validate a single `port=NUMBER` argument before starting a server. The value
must contain one to five ASCII decimal digits. Leading zeros are allowed.
The default policy accepts 1024 through 65535. Pass `--allow-low` to lower
the minimum to 1. The example only checks the setting and opens no sockets.

From the repository root on Linux x64 or ARM64, build with the host seed.

```sh
cd bootstrap/examples/checked-config
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
d=$(mktemp -d)
"../../seeds/oil-$target" build main.oil port.oil errors.oil \
    ../../lib/effect/failure.oil -o "$d/checked-config"
"$d/checked-config" port=08080           # 8080
"$d/checked-config" --allow-low port=80  # 80
"$d/checked-config" port=80              # LowPortDenied at byte 5
"$d/checked-config" port=80x0            # ExpectedDigit at byte 7
```

Success prints the port on stdout and exits 0. An invalid setting writes
one diagnostic to stderr and exits 1. Incorrect argument counts exit 2.

## Reading a failure

[errors.oil](errors.oil) names four numeric kinds. The parameter of
`config_error` has type `u64[1..=4]`. The [failure library](../../lib/effect/failure.oil)
packs that kind and a zero-based byte offset into the error payload of
a `result`. The names are local to this application. A caller can use
`fx_kind(cause)` and `fx_detail(cause)` without parsing the message.

| Kind | Name | Offset in the argument |
| --- | --- | --- |
| 1 | `ExpectedKey` | First missing or incorrect byte in `port=` |
| 2 | `ExpectedDigit` | First non-digit, or the end of `port=` if the value is missing |
| 3 | `PortOutOfRange` | Digit that exceeds 65535 or the five-digit limit, or the start of a zero value |
| 4 | `LowPortDenied` | Start of a nonzero port below the configured minimum |

[main.oil](main.oil) calls functions defined later in [port.oil](port.oil).
`let first = try value_start(text);` skips the rest of `check_config` if
the key fails. Otherwise the plan captures the first digit's offset.
`run(plan, text, allow_low)` supplies the two services in order, a `bytes`
setting and a `bool` policy flag.

Inside the decimal fold, `let prefix = try state;` propagates the first
error through later iterations. The guard on the decoded digit proves
that it fits `u64[0..=9]` before calling `append_digit`. Both the configured
minimum and the return value of `minimum_port` must fit `u64[1..=65535]`.

Run `./verify.sh` here to check the diagnostics, output streams and exit
statuses. It also tests that the compiler rejects an unknown kind, an
invalid minimum and missing or swapped services. The script builds both
Linux targets and runs the host. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64`
on ARM64 to an absolute emulator path to run both.
