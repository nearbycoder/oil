# Native string interpolation

The Linux and Darwin compilers read interpolated strings directly.
Use `print` to append a newline or `write` to continue on the same line.
Both require `stdout`.

```oil
fn report(stop: bytes, count: u64) -> unit needs { stdout } {
    print(f"{{{stop}}} has {count} {if count == 1 { "rider" } else { "riders" }}")
}
```

Calling `report("West", 2)` prints `{West} has 2 riders`. Each field
accepts one expression yielding `bytes`, `u64` or `i64`. Use an `if` for
booleans. The fields run once from left to right before any part of the
message is written. In [messages.oil](messages.oil), `trace` writes its
argument and returns it, so `print(f"order {trace(7)}{trace(8)}")`
prints `78order 78`.

Put `f` immediately before the opening quote. Double literal braces as
`{{` and `}}`. The usual escapes `\n`, `\r`, `\t`, `\"` and `\\` work in
the text. Ordinary strings, comments and balanced blocks inside fields
follow the normal Oil grammar. Format specifiers such as `{n:02}` are
unsupported. Use the interpolated string as a direct argument to
`print`, `write` or `format`. A trailing comma is allowed.

## Keep the result

Use `format(start, capacity, f"...")` to produce a
`result<bytes,u64>`. It requires `native` and `stdout`. A normal call
to a user function named `format` keeps its meaning when it has no
direct interpolated string argument.

```oil
fn ticket(line: bytes, n: u64) -> result<bytes,u64> needs { native, stdout } {
    let label = try format(100, 24, f"{line} #{n}");
    format(100, 26, f"[{label}]")
}
```

Reserve `capacity` workspace cells beginning at `start`, one cell per
output byte. The arguments run in order, then the fields, then the
[capture](../../README.md#capturing-stdout). In a `format` field,
`{try expression}` unwraps a result with a `u64` error. An error skips
the remaining fields and becomes the result of this `format`. Earlier
side effects remain. The [ticket examples](tickets.oil) also nest
formatting calls and show how to keep an outer capture open.

The capture commits only the bytes it produced. A successful snapshot
uses that many bytes plus one terminator in the process's 8 MiB string
arena. Reusing the cells leaves earlier snapshots intact.

| Error | What happened |
| --- | --- |
| 16 | An existing capture remains open. |
| 22 | The requested workspace span is invalid. |
| 27 | The text exceeds capacity. No prefix is committed. |
| 28 | The capture committed, but the arena has no room for the copy. |

Each field consumes one of the 64 live local slots until the call
finishes. A `format` call uses two more slots for the workspace
arguments. Literal fragments use no local slots. With `--checked`, keep
the output disjoint from live slice borrows. When a field's output
length is unknown, the checker can use the entire capacity as a bound.

## Verify

From the repository root on Linux, run
`bootstrap/tests/native-interpolation/verify.sh` or pass a directory
containing staged `oil-linux-x64` and `oil-linux-arm64` compilers.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run both.
A staged `oil-macos-arm64` also runs through the Linux ARM64 adapter
when available. The adapter does not test the macOS kernel.

The suite compares native output with the older
[osyntax lowering](../../tools/osyntax/), checks plain, `--checked`
and `--checked --reachable` builds, and compares executable and map
bytes across compiler hosts. It tests imports, callbacks, workspace
reuse, arena exhaustion and the local slot limit. Rejected programs
must report the original file and byte, exit 2 and create neither
an executable nor a map.
