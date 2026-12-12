# Checked two-dimensional arrays

Pass [grid.oil](grid.oil) alongside your program to a [Linux seed](../../).
A `GridView` describes a nonempty rectangle of caller-owned data. Use
`grid_cells(base, capacity, width, height, pitch)` for full-width unsigned
64-bit workspace cells or `grid_pixels(...)` for unsigned 32-bit pixels.
Both constructors return `result<GridView, u64>` and leave the data intact.

```oil
fn fill_tile() -> result needs { native } {
    let map = try grid_cells(100, 48, 10, 4, 12);
    let tile = try grid_subview(map, 2, 1, 3, 2);
    let changed = try grid_fill(tile, 7);
    grid_get(map, 4, 2)
}
```

This returns `ok(7)`. The tile shares the six cells at indices 114–116
and 126–128 with its parent.

## Layout and access

Count every offset and capacity in elements of the chosen storage. Reserve
`capacity` consecutive elements from `base` within the 4,194,304 workspace
cells or the separate 16,777,216 pixels. Including the pixel primitives
in this library adds the [pixel mapping](../../#packed-pixels) to the ELF.

The row stride `pitch` is the distance between consecutive row starts.
Use `pitch = width` for contiguous rows. Pitch must be at least the width
and at most the size of the storage. The final row needs no trailing
padding. The library checks `height - 1 <= (capacity - width) / pitch`
after checking the operands, before multiplying row offsets.

| Operation | Success |
| --- | --- |
| `grid_valid(g)` | Boolean layout check |
| `grid_index(g, x, y)` | Absolute index `base + y * pitch + x` for zero-based coordinates |
| `grid_subview(g, x, y, width, height)` | Nested view with the parent stride and just enough capacity to reach its last element |
| `grid_get(g, x, y)`, `grid_put(g, x, y, value)` | Value read or stored |
| `grid_fill(g, value)` | Number of visible elements filled |
| `grid_copy(dest, src)` | Number of visible elements copied between equal shapes |

Construction, validation, indexing and subviews are pure. Reads and
writes require `native`. Subviews return `result<GridView, u64>`. Numeric
operations return `result`. Errors leave all storage unchanged.

* `err(22)` indicates an invalid layout or incompatible copy dimensions.
* `err(34)` indicates an invalid coordinate, empty or overhanging subview,
  or value above 4,294,967,295 for pixels. Copies from cells to pixels
  check every visible value before writing.
* `err(16)` indicates a partial overlap during copying. Identical mappings
  succeed without writing. Two views may overlap in padding alone. Copies
  and fills skip all padding, and cells and pixels are independent.

Every public operation rechecks its descriptors. Callers manage allocation,
lifetimes and concurrent access. Keep the `_grid_` helpers private.

## Render eight readings as bars

[chart.oil](chart.oil) draws into padded cell rows, copies the plot to an
inset pixel view and passes the outer image to [Raster](../raster/) for
PPM output. Run from the repository root on Linux x64, substituting
`oil-linux-arm64` on ARM64.

```sh
cd bootstrap/lib/grid
d=$(mktemp -d)
../../seeds/oil-linux-x64 build grid.oil ../raster/surface.oil \
    ../raster/shapes.oil ../raster/paint.oil ../raster/ppm.oil \
    chart.oil -o "$d/chart"
"$d/chart" 23059451 >"$d/chart.ppm"
```

Run `bootstrap/lib/grid/verify.sh` from the repository root to build both
Linux targets and test the host. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64`
on ARM64 to the emulator path to run both and compare each seed's builds.
The suite checks boundary arithmetic, nested views, narrow conversions,
2,016 copy layouts against a reference, and valid and invalid chart input.
