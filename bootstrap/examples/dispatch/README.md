# Dispatch freight to loading bays

Each request checks a box or pallet against the same three bays. A box
uses one slot. A pallet uses its width times its depth. A crane needs
one extra slot for clearance. The example checks whether each load fits
without reserving space for later requests.

## Run on Linux

Run from the repository root in Bash on x64 or ARM64. The Linux seeds
compile [`array_get`](../../tests/array-get/) directly. Only the protocol
needs a preprocessing step.

```bash
(
    set -euo pipefail
    case "$(uname -m)" in
        x86_64) target=linux-x64 ;;
        aarch64) target=linux-arm64 ;;
    esac
    example=bootstrap/examples/dispatch
    oil=bootstrap/seeds/oil-$target
    tmp=$(mktemp -d)
    trap 'rm -rf -- "$tmp"' EXIT
    bootstrap/tools/oprotocol/build.sh "$tmp/oprotocol"
    "$tmp/oprotocol" "$example/loads.oprotocol" > "$tmp/loads.oil"
    flags=(--must-use --strict-borrows)
    sources=("$tmp/loads.oil" "$example/space.oil")
    "$oil" check "${flags[@]}" "${sources[@]}"
    "$oil" build "${flags[@]}" "${sources[@]}" -o "$tmp/dispatch"
    "$tmp/dispatch"
)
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

## Why the compiler takes two files

[oprotocol](../../tools/oprotocol/) specializes the `Freight` template
in [loads.oprotocol](loads.oprotocol) for `Box` and `Pallet`. Both
`send_box` and `send_pallet` keep the three-element array and the
`array_get(free, bay)` call. Each uses its own destination and footprint
functions.

The protocol parser cannot read a callback parameter such as
`charge: fn(u64) -> u64`. Pass [space.oil](space.oil) to the seed as
the second source file. Its `remaining` function uses a
[pure callback](../../tests/callbacks/) to calculate the required slots
and returns an [option](../../tests/option/).

## Verify

Run `python3 -IB bootstrap/examples/dispatch/verify.py` to build both
Linux targets and check the exact output on the host. For comparison
the verifier also joins the two files and runs [oarray](../../tools/oarray/)
to replace the array with a record and generate a lookup function.
Both versions must print the six lines above and exit successfully.

The verifier checks that `oprotocol` rejects a missing method. Both the
seed and `oarray` must reject an out-of-bounds constant subscript, an
effectful callback and a missing option arm with the expected diagnostic,
byte offset, empty stdout and exit status 2.

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to a user-mode emulator
path to run both architectures. The verifier then compares the generated
source across hosts and checks that both seeds produce identical binaries
for each version and target.
