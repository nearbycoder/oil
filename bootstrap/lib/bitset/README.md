# Checked bit sets on packed slices

Build [bitset.oil](bitset.oil) with your program using either
[Linux seed](../../README.md). The library needs no dependencies, header,
allocator or scratch cells. Its `bitmap_` names can share a program with the
[arena-backed bit sets](../collections/README.md#dense-integer-keys).

## Find the first unreserved slot

This example packs three 65-bit sets into 25 bytes. Adjacent sets share
a byte. Each write preserves the other set's bits.

```oil
fn first_free(data: slice) -> result needs { native } {
    let open = try bitmap_view(data, 0, 65);
    let busy = try bitmap_view(data, 65, 65);
    let free = try bitmap_view(data, 130, 65);
    let opened = try bitmap_set_range(data, open, 0, 65);
    let reset = try bitmap_clear_range(data, busy, 0, 65);
    let booked = try bitmap_set_range(data, busy, 0, 4);
    let count = try bitmap_difference(data, free, open, busy);
    bitmap_first(data, free)
}
```

Calling `first_free(packed_slice(100, 25))` returns `ok(4)`. The difference
contains 61 slots. The last five bits of the slice keep their original values.

## Storage and bounds

`BitSet(start, bits)` describes a contiguous interval of bits relative to
the supplied [slice](../../README.md#checked-slices). Index `i` uses byte
`(start + i) / 8`, bit `(start + i) % 8`, with bit zero least significant.
The slice owns no memory. Reserve its bytes for as long as you need them
and coordinate access through other aliases. Reusing a descriptor on a
different slice selects the same relative interval there.

The following functions are pure. All sizes and indices are `u64`.
Creating a view preserves existing data. Clear its range to start empty.

| Call | Result |
| --- | --- |
| `bitmap_bytes(n)` | `ok(ceil(n / 8))` for a set starting at bit zero, up to 268,435,456 bits in 33,554,432 bytes |
| `bitmap_valid(data, set)` | Boolean indicating whether the entire set fits a valid slice |
| `bitmap_view(data, start, bits)` | Checked `result<BitSet, u64>` for the interval beginning at bit `start` with length `bits` |
| `bitmap_range(data, set, lo, hi)` | Checked subview of `[lo, hi)` with index zero at the parent's `lo` |

Each public operation checks the descriptor against its slice before access.
An empty set may start anywhere through the end of the slice. A valid
empty slice works, including at the workspace end. Empty ranges are valid
through `set.bits`. Empty counts and changes are zero and touch no bytes.

## Read and update

The remaining calls require `needs { native }`. Reads take `borrow data: slice`.
Writes need an ordinary mutable slice. Pass `data, set` first, followed by
the arguments shown below. Apart from `bitmap_get`, all return `result`
with a `u64` success value.

| Call after `data, set` | Success |
| --- | --- |
| `bitmap_get` with `i` | `result<bool, u64>` with the bit at `i` |
| `bitmap_set`, `bitmap_clear`, `bitmap_toggle` with `i` | 1 for a changed bit, 0 if already in the requested state |
| `bitmap_set_range`, `bitmap_clear_range`, `bitmap_toggle_range` with `lo, hi` | Number of bits changed in `[lo, hi)` |
| `bitmap_popcount` | Number of set bits |
| `bitmap_first` | Lowest set index, or `set.bits` when empty |
| `bitmap_next` with `start` | Lowest set index at or after `start`, or `set.bits` when exhausted |
| `bitmap_find` with `lo, hi, value` | First index matching the boolean in `[lo, hi)`, or `hi` on a miss |

Resume iteration at the previous hit plus one. Stop at `set.bits`.
Searching from that index is valid. Looking up a bit there returns
`err(34)`. Searches ignore padding even when all its bits are set.

## Combine sets

Pass `data, dst, left, right` to `bitmap_union`, `bitmap_intersection`,
`bitmap_difference` (left minus right) or `bitmap_xor`. All three views must
have the same bit length and use one common slice so their offsets can
be checked for overlap. Each operation replaces the destination and returns
its new popcount. Either input can be the exact destination. The two inputs
may overlap each other. A partial overlap between the destination and
either input fails before any write. Disjoint bits can share a byte.

| Error | Reason |
| --- | --- |
| `err(22)` | Invalid slice or view, excessive storage request or unequal bit lengths |
| `err(34)` | Index outside the set, reversed range or endpoint beyond the set |
| `err(16)` | Partial destination overlap |

Errors preserve storage. Single-bit operations take constant time. Range
edits, popcount and combinations visit each affected output or view byte
once. Searches examine bytes in doubling blocks, stop reading on the first
hit and use at most 26 blocks. All operations use constant auxiliary space.

## List primes

[primes.oil](primes.oil) uses the sieve of Eratosthenes and walks the
remaining bits in order. Run from the repository root on Linux x64,
substituting `oil-linux-arm64` on ARM64.

```sh
cd bootstrap/lib/bitset
d=$(mktemp -d)
../../seeds/oil-linux-x64 build --strict-borrows --must-use \
    bitset.oil ../ascii.oil ../parse.oil primes.oil -o "$d/primes"
"$d/primes" 13
```

The output is 2, 3, 5, 7 and 11 on separate lines. Supply one to seven
decimal digits for an exclusive limit from 0 through 1,000,000. Invalid
input prints usage on stderr and exits 2.

## Verification

Run [verify.sh](verify.sh) with Bash and Python 3. It builds x64 and ARM64,
runs the host programs and checks rejected calls. Set `QEMU_AARCH64` on
x64 or `QEMU_X86_64` on ARM64 to a local user-mode emulator to run both
and compare both seeds' executables and source maps for each target.

The [small-set model](tests/exhaustive.oil) checks every set, interval
and ordered pair through eight bits, including 87,381 pairs in total.
[Boundary tests](tests/boundaries.oil) check every alignment of three
65-bit sets, in-place combinations, shared bytes, dirty tails and sparse
searches. [Contract tests](tests/contracts.oil) cover invalid and empty
views, overlap errors and the last workspace bit. The verifier compares
all primes below one million with an independent odd-only Python sieve.
Pass `--stress` to also search, fill, count and subtract a 268,435,456-bit
set spanning the entire workspace.
