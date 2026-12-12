# Bounded binary key map

Use [keymap.oil](keymap.oil) with [the collections arena](../collections/arena.oil)
to map short byte sequences to full-width unsigned integers. The map takes
a read-only loan of each input slice. It copies the key into its own slot
on insertion, so callers can immediately reuse the input buffer. Keys have
0 to 32 bytes. Comparison is byte-for-byte and case-sensitive, including
NUL, leading zeroes and non-UTF-8 bytes.

## Count repeated lines

From the repository root on Linux x64, run the following commands. On ARM64
use `oil-linux-arm64`.

```bash
cd bootstrap/lib/keymap
d=$(mktemp -d)
../../seeds/oil-linux-x64 build ../collections/arena.oil keymap.oil occurrences.oil -o "$d/count"
printf 'red\nblue\nred\nred\nblue' | "$d/count"
```

[The example](occurrences.oil) prints the running count for each line,
giving `1`, `1`, `2`, `3`, `2` on separate lines. It accepts a missing final LF,
treats CR as data and counts empty lines. A 33rd byte before LF or a 129th
distinct line produces a diagnostic on stderr and exits 1. Earlier counts
remain on stdout.

## Allocate and use

Call `keymap_cells(n)` for the exact reservation in 64-bit cells.
A map with capacity n needs `4 + 8 × n` cells. The arena itself needs three
more cells, shared with any other collections. For a standalone 128-entry
map, use `coll_arena(start, 1031)` and pass the successful arena handle to
`keymap_new(arena, 128)`. The full workspace allows up to 524,287 entries.
Allocation happens once. Later operations require no extra reservations.

The [public functions](api.txt) return `result<T, KeyMapError>`. Only
`keymap_cells` is pure. All other functions require `needs { native }`.
Here `m` is the `KeyMap` returned by `keymap_new`, and `k` is a
[borrowed or ordinary slice](../../tests/borrows/).

| Function | Success |
| --- | --- |
| `keymap_cells(n)` | Required cells for the map alone |
| `keymap_new(arena, n)` | Empty map with room for n distinct keys |
| `keymap_len(m)` | Current number of keys |
| `keymap_put(m, k, value)` | `true` for a new key, `false` after replacing a value |
| `keymap_get(m, k)` | Stored value |
| `keymap_add(m, k, amount)` | New value after checked addition, starting at zero for a new key |
| `keymap_take(m, k)` | Removed value, with the slot immediately reusable |
| `keymap_clear(m)` | Number of keys removed |

A full map still accepts replacements and increments of existing keys.
A failed call preserves the entries. Both reads and removals can return
any `u64`, including 0 and 18,446,744,073,709,551,615.

| Error | Meaning |
| --- | --- |
| `InvalidCapacity(n)` | Capacity outside 1 through 524,287 |
| `Allocation(code)` | Arena reservation rejected, including 2 for an invalid arena and 3 for insufficient space |
| `BadMap(base)` | Bad descriptor, inconsistent header or broken chain encountered in a probe |
| `InvalidKey(code)` | Invalid slice, normally 22 |
| `TooLong(n)` | Key has n bytes, exceeding 32 |
| `Full(n)` | All n slots are occupied and the key is new |
| `Missing(n)` | No matching key of the requested n bytes |
| `Overflow(value)` | Addition would overflow the previous value |

## Storage and lifetime

Each bucket heads a chain of slots, and each slot holds a link, length,
four packed key words and a value. The deterministic hash selects a bucket.
Equality checks every key word and the length. Construction and clearing
take O(n) time. Lookups and updates visit only the selected chain, up to
n entries in the worst case. The hash gives no collision-resistance guarantee.

Treat the descriptor as opaque. Copies refer to the same map. Use one caller
at a time because probes share a scratch cursor. Keep workspace writes and
other allocations outside the reservation. Stop using all copies before
reusing the arena. Descriptors lack generations, and clearing or removing
entries does not securely erase the old bytes.

## Verify

Run `bootstrap/lib/keymap/verify.sh` from the repository root. Set
`QEMU_AARCH64` on Linux x64 or `QEMU_X86_64` on Linux ARM64 to run both
targets and compare both seeds' executable output byte for byte.

[Contract tests](tests/contracts.oil) cover the workspace boundary,
invalid inputs, full-width values, collision chains, deletion and reuse.
[A direct-index model](tests/model.oil) checks 16,384 deterministic
operations on binary keys. The runner also tests the stream example and
rejects callers with incorrect types or missing effects.
