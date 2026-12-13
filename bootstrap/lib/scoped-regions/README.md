# Checked sibling byte regions

Use [scoped.oil](scoped.oil) to give two helpers independent access to
parts of one allocation. The library checks disjointness when opening the pair.
Each helper can then read, write and copy through its own view repeatedly.
Finishing the pair invalidates **both** views and all their aliases.
Reset can revoke a live pair immediately.

## Try it

From the repository root on Linux x64, run this in Bash. On Linux ARM64,
choose `oil-linux-arm64`.

```bash
set -e
d=$(mktemp -d)
oil=bootstrap/seeds/oil-linux-x64
src=(bootstrap/lib/regions/regions.oil bootstrap/lib/scoped-regions/{scoped,weave}.oil)
flags=(--must-use --strict-borrows)
"$oil" check --json --all "${flags[@]}" "${src[@]}"
"$oil" build "${flags[@]}" "${src[@]}" -o "$d/weave"
"$d/weave" ace bdf
```

[weave.oil](weave.oil) prints `abcdef`. It fills the siblings from the
arguments, then alternates reads. A combined length above 256 bytes fails
at the split with exit status 34. Unequal lengths within that limit fail
inside the pair with status 22. Both failures leave stdout empty.

## Acquire and release

`scoped_open(base, size)` returns a `ScopedArena` in a result. Reserve
`24 + size` packed bytes starting at `base`. The 24-byte prefix stores
the active pair generation and two range descriptors. The positive
`size` counts only the zeroed payload. The shared [region directory](../regions/)
protects the whole reservation against overlap with other owners. Keep
its last 385 workspace cells exclusively for that library. Each successful
open, pair acquisition or reset consumes one of its 2⁵⁷ − 1 generations.

Each arena supports one active `ScopedPair`. All offsets below count
bytes from zero. A span contains its start and excludes its end. An
empty span can start anywhere through the end of the payload.

| Operation | Successful result |
| --- | --- |
| `scoped_split(arena, at, count, cut)` | Pair covering `count` bytes from `at`, with `cut` bytes on the left and the remainder on the right |
| `scoped_pair(arena, a, n, b, m)` | Pair of disjoint spans of lengths `n` and `m` at `a` and `b`, in argument order, including reversed or separated ranges |
| `scoped_left(pair)`, `scoped_right(pair)` | A `ScopedView` for that side. These pure selectors can copy a stale handle. Access checks its generations |
| `scoped_len(view)` | Length of the view |
| `scoped_get(view, at)`, `scoped_put(view, at, byte)` | Byte read or stored relative to the view |
| `scoped_copy(dest, at, source, start, count)` | Bytes copied after checking both spans. Overlap within a view is allowed |
| `scoped_finish(pair, body)` | Release both siblings and return the scalar body result |
| `scoped_finish_view(pair, body)` | Release both siblings and return a still-live view from another scope |
| `scoped_reset(arena)` | Fresh arena over the same zeroed storage. All previous owner, pair and view handles become stale |
| `scoped_close(arena, body)` | Release the reservation, including any active pair, and return the scalar body result |

Except for the selectors, all calls need `native` and return a result
with a `u64` error. Pass the **complete** body result into finish or close.
A `try` on the body before cleanup would skip release on failure. Release
errors take precedence. Writes completed before a later failure persist.

```oil
fn copy_half(arena: ScopedArena, count: u64) -> result needs { native } {
    let pair = try scoped_split(arena, 0, count, count / 2);
    scoped_finish(pair, scoped_copy(scoped_right(pair), 0, scoped_left(pair), 0, count / 2))
}
```

| Error | Cause |
| --- | --- |
| 1 | Returning either local sibling through `scoped_finish_view`, including a copied alias. The pair has ended |
| 16 | Overlapping spans, overlapping reservation or an already active pair |
| 22 | Empty allocation or reservation outside the workspace |
| 28 | All 64 region directory slots in use |
| 34 | Invalid range, cut, index or byte |
| 75 | Generation exhaustion. A failed reset leaves all live handles and bytes intact |
| 116 | Stale owner, pair or view, including an expired view from a different scope |

## Where checking happens

The compiler rejects passing a view to the scalar finish operation and
already rejects escaping a native `borrow` of a slice. The library checks
the lifetime of a `ScopedView` **at runtime**. It validates both generations
at each access and compares the returned view with the ending pair at
`scoped_finish_view`. A scalar can have the same bits as a generation
without being mistaken for a view.

Oil 0.2 does not statically require a finish call or prevent returning
a copied record from an arbitrary function. Use these explicit boundaries
on every exit. Treat the handles as opaque, use one caller at a time and
keep raw workspace operations and `region_*` calls off the reservation.
Forging records, extracting keys or overwriting metadata bypasses the API.
No function here lends a raw slice.

## Verification

Run [verify.sh](verify.sh) from the repository root. It checks six
caller refusals and their controls, builds both Linux targets with
`--must-use --strict-borrows` and runs the host programs. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the other
compiler and programs and compare both seeds' images per target.

[The Oil tests](tests/contracts.oil) cover nested returns, stale releases,
generation exhaustion and storage reuse. [The independent model](tests/model.py)
uses byte sets and a six-byte buffer. It supplies 11,826 binary requests
to [the probe](tests/probe.oil), including full-width inputs, empty spans
and unknown copy lengths. It compares result tags, bytes, guards and
aliased accesses after a reset or release followed by immediate reuse.
