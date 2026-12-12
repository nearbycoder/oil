# Dispatch freight to loading bays

Each request checks a box or pallet against the same three bays. A box
uses one slot. A pallet uses its width times its depth. A crane needs
one extra slot for clearance. The example checks whether each load fits
without reserving space for later requests.

Run from the repository root in Bash on Linux x64 or ARM64.

```bash
set -euo pipefail
case "$(uname -m)" in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
example=bootstrap/examples/dispatch
oil=bootstrap/seeds/oil-$target
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
bootstrap/tools/oprotocol/build.sh "$tmp/oprotocol"
bootstrap/tools/oarray/build.sh "$tmp/oarray"
"$tmp/oprotocol" "$example/loads.oprotocol" > "$tmp/loads.oil"
cat "$tmp/loads.oil" "$example/space.oil" | "$tmp/oarray" > "$tmp/dispatch.oil"
"$oil" check "$tmp/dispatch.oil"
"$oil" build "$tmp/dispatch.oil" -o "$tmp/dispatch"
"$tmp/dispatch"
```

```text
bay 0 accepted, free 0
bay 1 accepted, free 1
bay 1 accepted, free 0
bay 1 insufficient space
bay 2 insufficient space
unknown bay 3
```

The third and fourth requests use the same two-by-three pallet. It
exactly fills bay 1 without a crane, so the remaining space is `some(0)`.
With a crane it needs seven slots and gets `none`. Bay 2 exists but has
no free slots. Bay 3 is outside the array, so `array_get` returns `err(3)`.
The program reports each outcome and exits successfully.

## Why the passes run in this order

1. [oprotocol](../../tools/oprotocol/) specializes the `Freight` template
   in [loads.oprotocol](loads.oprotocol) for `Box` and `Pallet`. Each
   named instance calls its own destination and footprint functions.
   Array expressions in the template body pass through unchanged.
2. The protocol parser cannot read a callback parameter such as
   `charge: fn(u64) -> u64`. Append [space.oil](space.oil) after
   specialization. It uses a [pure callback](../../tests/callbacks/)
   to calculate the required slots and returns an [option](../../tests/option/).
3. [oarray](../../tools/oarray/) needs one complete program with `main`
   and no imports. It lowers the three-element array to a record and
   generates a checked lookup. The seed compiles the resulting Oil.
   Neither extension is part of the seed syntax.

Run `python3 -IB bootstrap/examples/dispatch/verify.py` to build both
Linux targets and check the exact output. The verifier also checks that
a missing protocol method, invalid constant index, effectful callback
and missing option arm fail with the expected diagnostic and empty stdout.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to a user-mode emulator
path to run both architectures, compare the source after each pass and
compare both compilers' binaries for each target.
