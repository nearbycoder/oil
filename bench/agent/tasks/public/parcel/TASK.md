# Migrate parcel construction

A schema update reordered three dimensions. The old layout was width,
height, depth, fragile. Refactor both functions in solution.oil so another
reorder cannot break them. Preserve their signatures and use field labels.

`pack` must preserve each input in its namesake field. `tilt` exchanges
height and depth, leaving width and the fragile flag unchanged. For example,
a 2 by 3 by 4 parcel tilts to 2 by 4 by 3. The evaluator will also build
against another ordering of the same named fields.
