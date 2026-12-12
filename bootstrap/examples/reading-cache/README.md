# Cache paired readings from four stations

Each upload contains two edits to one channel. Both must name stations 0
through 3. If either index is invalid, the display keeps the last committed
row and reports the first bad index. A repeat index takes the second value.

## Run on Linux

From the repository root in Bash, build the current compiler first. The
checked-in seeds predate generic option fields.

```bash
set -euo pipefail
case $(uname -m) in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
tmp=$(mktemp -d)
app=bootstrap/examples/reading-cache
seed=bootstrap/seeds/oil-$target
strict=(--must-use --strict-borrows)
"$seed" check "${strict[@]}" bootstrap/oil.oil
"$seed" build "${strict[@]}" bootstrap/oil.oil -o "$tmp/oil" --target "$target"
inputs=("$app/slots.oil" bootstrap/lib/{ascii,parse_u64}.oil "$app/main.oil")
"$tmp/oil" check "${strict[@]}" "${inputs[@]}"
"$tmp/oil" build "${strict[@]}" "${inputs[@]}" -o "$tmp/reading-cache" --target "$target"
"$tmp/reading-cache" count 0 0 3 42
"$tmp/reading-cache" alarm 0 false 3 true
"$tmp/reading-cache" note 0 "" 3 hot  3 - 4 cold  3 - 1 cold
```

```text
ok | 0 - - 42
ok | false - - true
ok | 0: - - 3:hot
invalid 4 | 0: - - 3:hot
ok | 0: 4:cold - -
```

Station 0 has a present, empty note. The second note upload tries to clear
station 3, then fails at station 4. Retrying with station 1 clears station 3.

Start each run with `count` (decimal `u64`), `alarm` (`true` or `false`) or
`note` (raw argument bytes), then one or more `INDEX VALUE INDEX VALUE`
groups. Each run starts empty. A lone `-` clears a slot on any channel.
Notes print their byte length, a colon and the original bytes. Invalid
station numbers within `u64` allow later uploads and exit 0. Malformed
values or decimal overflow exit 2 after earlier receipts. Wrong argument
counts or channels exit 2 before processing.

## Reuse the container

[slots.oil](slots.oil) has no effects or dependencies. Four `option<T>`
fields fill eight words. Check a dynamic index with `slot(i)` once. Its
`result<Slot, u64>` carries a bounded index or the full rejected number.
The typed getters can then reserve `none` for absence. The setters return
a new row, so [the caller](main.oil) can discard a staged edit on failure.

Use `Slots<u64>`, `Slots<bool>` or `Slots<bytes>`. The compiler requires
concrete option payloads in function signatures and excludes generic
records from results. The example needs no array lowering.

## Verify

Run [verify.sh](verify.sh) with Bash and Python 3. It rebuilds the host
compiler in a temporary directory and builds both Linux targets. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to a user-mode emulator
path to run both compilers and programs and compare images per target.
The [oracle](oracle.py) checks every station pair, clears, rollback,
retries, full-width indices and values, raw notes, errors and the demo.
