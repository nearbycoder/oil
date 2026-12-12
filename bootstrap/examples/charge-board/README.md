# Check three devices before leaving home

Track a phone (slot 0), watch (1) and earbuds (2) in one terminal run.
Give each slot a percentage, `get` its last reading or `clear` a stale one.
The board flags readings of 20% or less. A missing reading never triggers
the reminder.

## Run on Linux

From the repository root in Bash, lower the program with
[oarray](../../tools/oarray/) and build it with the host seed.

```bash
set -euo pipefail
case $(uname -m) in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
app=bootstrap/examples/charge-board
seed=bootstrap/seeds/oil-$target
inputs=(bootstrap/lib/{ascii,parse_u64}.oil "$app/main.oil")
strict=(--must-use --strict-borrows)
bootstrap/tools/oarray/build.sh "$tmp/oarray"
cat "${inputs[@]}" | "$tmp/oarray" > "$tmp/lowered.oil"
"$seed" check "${strict[@]}" "$tmp/lowered.oil"
"$seed" build "${strict[@]}" "$tmp/lowered.oil" -o "$tmp/charge-board" --target "$target"
commands=(0 get  0 0  1 65  2 100  1 101  1 get  3 50  0 clear  2 get)
"$tmp/charge-board" "${commands[@]}"
```

```text
phone no reading
phone 0% (charge now)
watch 65%
earbuds 100%
invalid percentage 101
watch 65%
invalid slot 3
phone no reading
earbuds 100%
```

Each run starts with three missing readings. In [main.oil](main.oil),
`array_get` returns `result<option<u64>, u64>`. Reading the phone first
gives `ok(none)`. After recording zero it gives `ok(some(0))`.
Reading slot 3 gives `err(3)`. An update uses `array_set` and keeps the
new board only on success. Clearing a slot writes `none`.

Supply one or more pairs. Numbers must be unsigned decimal `u64` values.
Percentages above 100 are rejected before the slot lookup. Bad percentages
and out-of-range slots leave all readings intact and processing continues
with exit status 0. Missing or incomplete pairs print usage on stderr and
exit 2 before any commands run. Malformed numbers and overflow also exit 2,
preserving output from earlier pairs.

## Run with native option arrays

This step needs a [Linux compiler](../../oil.oil) with support for
`[option<u64>; 3]`. Continue in the same shell to build temporary drivers
and run the original sources directly. If you already have staged drivers,
set `compilers` to their directory and start at `oil=...`.

```bash
compilers=$tmp
"$seed" check "${strict[@]}" bootstrap/oil.oil
for cpu in linux-x64 linux-arm64; do
    "$seed" build "${strict[@]}" bootstrap/oil.oil -o "$compilers/oil-$cpu" --target "$cpu"
done
oil=$compilers/oil-$target
"$oil" check "${strict[@]}" "${inputs[@]}"
"$oil" build "${strict[@]}" "${inputs[@]}" -o "$tmp/native" --target "$target"
"$tmp/native" "${commands[@]}"
```

## Verify

Run [verify.sh](verify.sh) with Bash and Python 3. On x64, set
`QEMU_AARCH64` to run ARM64 too. On ARM64 use `QEMU_X86_64` for x64.
Without an emulator both targets build and only the host runs.

```bash
export QEMU_AARCH64=/usr/bin/qemu-aarch64
"$app/verify.sh"                # Lowered program
"$app/verify.sh" "$compilers"   # Also compile the original source directly
```

The [tests](oracle.py) compare stdout, stderr and exit status against the
transcript above and independent expectations for all 101 percentages on
each device, clears, bad indices up to the largest `u64` and input errors.
When both CPUs run, the verifier also compares the lowered sources and
each pair of compiler outputs for the same target and build mode.
