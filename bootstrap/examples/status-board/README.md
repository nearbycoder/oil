# Can I rent a bike?

At 08:00 the Pier counter and the Park gate have yet to report. Five
minutes later, Pier is open but empty. Park has four bikes behind a
closed gate.

```text
08:00
Pier | bikes ? | open
Park | bikes 4 | unknown
08:05
Pier | bikes 0 | open
Park | bikes 4 | closed
```

[main.oil](main.oil) uses the same two stations for two kinds of reading.
`Stations<u64>` holds bike counts and `Stations<bool>` holds gate states.
Each field is an `option<T>`. The `none` arm handles a missing report.
Both `some(0)` and `some(false)` reach the `some` arm.

In `Stations(pier: some(0), ..bikes)`, the label picks the count to
replace. The new board keeps Park's count from `bikes`. Both displays
run after the updates, so you can still see the original readings.

Try changing `some(false)` to `some(true)`. Only Park's second line
should change. Which station can rent you a bike now?

## Run it

From the repository root on Linux or Apple silicon, use the native seed.

```sh
(
    set -eu
    case $(uname -sm) in
        'Linux x86_64') oil=bootstrap/seeds/oil-linux-x64 ;;
        'Linux aarch64') oil=bootstrap/seeds/oil-linux-arm64 ;;
        'Darwin arm64') oil=bootstrap/seeds/oil-macos-arm64 ;;
        *) exit 1 ;;
    esac
    src=bootstrap/examples/status-board/main.oil
    tmp=$(mktemp -d)
    "$oil" check --json --all --must-use --strict-borrows "$src"
    "$oil" build --must-use --strict-borrows "$src" -o "$tmp/board"
    "$tmp/board"
)
```

The same file works with the [Windows x64 compiler](../../targets/windows/)
and both [Wasm modes](../../targets/wasm/#host-output). It needs only
stdout. The [Node host](../../tests/portable/run.mjs) supplies
`oil.emit_byte` and calls `main`.

## Verify

Run `bootstrap/examples/status-board/verify.sh` on Linux with Bash and Node.
It compares stdout with [expected.txt](expected.txt), requires empty
stderr and a successful exit on the host and both Wasm modes, and
cross-builds Windows x64, macOS ARM64 and the other Linux target.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the emulator
path to run both Linux compilers and programs and compare their images
byte for byte per target.
