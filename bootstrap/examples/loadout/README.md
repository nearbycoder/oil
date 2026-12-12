# Pack a three-pocket trail vest

The vest starts with a compass in pocket 0, an empty front pocket and a
radio in pocket 2. It can carry 600 g. Item IDs name kinds of gear, so
two pockets can hold two of the same item.

| ID | Gear | Weight |
| --- | --- | --- |
| 0 | Compass | 60 g |
| 1 | Headlamp | 90 g |
| 2 | Radio | 240 g |
| 3 | Flask | 450 g |

Pass one action per argument. `P` inspects pocket P, `P=I` puts item I
there (replacing any previous item), and `P=-` empties it. Each number is
one ASCII digit. Every run starts from the same partial inventory.

## Run

**Transform [main.oil](main.oil) with [oarray](../../tools/oarray/) first.**
The checked-in seeds cannot parse the array syntax. From the repository
root in Bash on Linux x64 or ARM64, run

```bash
set -euo pipefail
case $(uname -m) in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
oil=bootstrap/seeds/oil-$target
bootstrap/tools/oarray/build.sh "$tmp/oarray"
"$tmp/oarray" <bootstrap/examples/loadout/main.oil >"$tmp/loadout.oil"
"$oil" check --strict-borrows --must-use "$tmp/loadout.oil"
"$oil" build --strict-borrows --must-use "$tmp/loadout.oil" -o "$tmp/loadout" --target "$target"
"$tmp/loadout"
"$tmp/loadout" 0 1 1=1 2=3 0=2 0
"$tmp/loadout" 0=- 2=- 1=0 3
```

```text
[compass, empty, radio] 300/600 g
0 compass
1 empty
1 headlamp
2 flask
overweight 780 g
0 compass
[compass, headlamp, flask] 600/600 g
0 empty
2 empty
1 compass
unknown pocket 3
[empty, compass, empty] 60/600 g
```

In the second run the headlamp and flask bring the vest exactly to its
limit. Swapping the compass for a radio would take it to 780 g. The
next read confirms the compass stayed in place. Rejected actions print
a message on stdout, preserve the vest and let the run continue with
exit status zero.

## How the pockets work

The initial `[option<u64>; POCKETS]` is `[some(0), none, some(2)]`.
The checked read in `inspect` separates three outcomes.

| Pocket | `array_get` result | Meaning |
| --- | --- | --- |
| 0 | `ok(some(0))` | A compass contributes 60 g |
| 1 | `ok(none)` | The pocket exists and contributes 0 g |
| 3 | `err(3)` | No such pocket |

`pack` uses `array_set` to propose a copy. It checks each present ID
against the weight table and accepts the copy only if the total fits.
The fold carries the last accepted vest into the next action.
Each option takes two words inline. Three pockets fit in the seven-word
result payload available to a checked update. Four would take eight.

## Verify

Run `bootstrap/examples/loadout/verify.sh`. It builds the transform, checks
the lowered Oil with both strict flags, builds both Linux targets and
checks exact output on the host. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to the other CPU's user-mode emulator path to run
both toolchains and compare the lowered source and each target binary
byte for byte.
