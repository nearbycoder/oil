# Reserve two seats together

Pass one or more triples of `PARTY FIRST SECOND`. Each request either
holds both seats or leaves the entire row unchanged. Seats start at zero.
A dot marks a free seat. Repeating a successful request gives the same
answer, so a party can safely retry after losing a receipt.

## Try it on Linux

Run from the repository root in Bash on x64 or ARM64. The checked-in seed
can build the example after [oarray](../../tools/oarray/) lowers the
combined source.

```bash
set -euo pipefail
case $(uname -m) in
    x86_64) target=linux-x64 ;;
    aarch64) target=linux-arm64 ;;
esac
tmp=$(mktemp -d)
app=bootstrap/examples/seat-map
seed=bootstrap/seeds/oil-$target
inputs=("$app/row.oil" bootstrap/lib/{ascii,parse_u64}.oil "$app/main.oil")
strict=(--must-use --strict-borrows)
bootstrap/tools/oarray/build.sh "$tmp/oarray"
cat "${inputs[@]}" | "$tmp/oarray" > "$tmp/lowered.oil"
"$seed" check "${strict[@]}" "$tmp/lowered.oil"
"$seed" build "${strict[@]}" "$tmp/lowered.oil" -o "$tmp/seat-map" --target "$target"
requests=(11 0 6  22 1 6  22 1 2  22 1 2  33 3 18446744073709551615  33 3 4)
"$tmp/seat-map" "${requests[@]}"
```

```text
party 11 holds 0 6 | 11 . . . . . 11
party 22 blocked at 6 by 11 | 11 . . . . . 11
party 22 holds 1 2 | 11 22 22 . . . 11
party 22 holds 1 2 | 11 22 22 . . . 11
party 33 invalid seat 18446744073709551615 | 11 22 22 . . . 11
party 33 holds 3 4 | 11 22 22 33 33 . 11
```

Party 22 first asks for seats 1 and 6. Party 11 already holds seat 6,
so seat 1 stays free. Party 22 changes the second choice to 2, then
repeats the request. Party 33 retries after an out-of-range second choice.

With a [Linux compiler source](../../oil.oil) that supports `array_set`,
continue in the same shell to compile the original files directly.
The same requests produce the transcript above.

```bash
source_file=${OIL_SOURCE:-bootstrap/oil.oil}
"$seed" check "${strict[@]}" "$source_file"
"$seed" build "${strict[@]}" "$source_file" -o "$tmp/oil" --target "$target"
"$tmp/oil" check "${strict[@]}" "${inputs[@]}"
"$tmp/oil" build "${strict[@]}" "${inputs[@]}" -o "$tmp/native" --target "$target"
"$tmp/native" "${requests[@]}"
```

## How a request works

[The row](row.oil) stores a party ID per seat, with zero for a free seat.
[The reservation code](main.oil) uses `array_set(row, seat, party)` to
stage a copy. Its type is `result<[u64; SEATS], u64>`. A miss returns
`err(seat)` with all 64 bits intact. On a hit, `array_get` reads the
original row to check ownership. The current owner can renew a hold or
add seats. Use the same seat twice to hold a single seat.

`reserve` passes the first proposed row to the second hold. Only a
successful pair becomes the next row in the fold. On either error the
caller keeps the previous row and looks up the failing index there to
report a conflict or an invalid seat. The result tag takes one of eight
words, leaving room for one through seven seats.

Each invocation starts empty. Supply decimal `u64` values and a nonzero
party ID. Conflicts and invalid seats print a receipt and processing
continues with exit status 0. Missing or incomplete triples print usage
on stderr and exit 2 before processing. A malformed number, overflow or
zero party ID also exits 2, keeping any earlier receipts on stdout.

## Verify

Run [verify.sh](verify.sh) with Bash and Python 3. On x64, for example,

```bash
QEMU_AARCH64=/usr/bin/qemu-aarch64 bootstrap/examples/seat-map/verify.sh
```

On ARM64 set `QEMU_X86_64` instead. Without an emulator the verifier
builds both Linux targets and runs only the host. It tests the lowered
program first, then builds temporary native compilers when the checkout
has `array_set`. Set `OIL_SOURCE` to a compiler source path to require
the native pass with that source.

The [Python oracle](oracle.py) checks both choices against a dictionary
before assigning either seat. It compares every receipt, stderr and exit
status for every ordered seat pair at widths 1 through 7, retries,
conflicts, large owner IDs, bad indices, usage errors and the demo above.
With both CPUs available the verifier also compares the lowered source
and the two compilers' binaries byte for byte per target within each path.
