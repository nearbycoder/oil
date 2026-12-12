# Signed fixed-point coordinates in freestanding Oil

Compile [fixed.oil](fixed.oil) before the caller with the
[Linux bootstrap seed](../../README.md). The arithmetic is pure Oil and
uses no globals, workspace cells or heap. It has no native dependencies.

## Run the slider

Build [the example](example.oil) from the repository root on Linux x64.
On ARM64 substitute `oil-linux-arm64` for `oil-linux-x64`.

```sh
cd bootstrap/lib/fixed
d=$(mktemp -d)
../../seeds/oil-linux-x64 build fixed.oil decimal.oil example.oil -o "$d/slider"
"$d/slider"
```

The pointer lands 15% of the way from −12.25 to 23.75, at −6.85.
The example snaps to −6.875 in steps of 0.125 and animates from the
lower bound to that target in four equal intervals.

## Representation

A coordinate is a `u64` with a bias of 1,000,000,000,000 and a scale of
1,000,000. This matches Crude's spring **position** encoding. Spring
velocities have a different bias and require conversion first.

| Coordinate | Encoding |
| --- | ---: |
| −1,000,000 | 0 |
| −0.25 | 999,999,750,000 |
| 0 | 1,000,000,000,000 |
| 1 | 1,000,001,000,000 |
| +1,000,000 | 2,000,000,000,000 |

A zero-filled cell therefore means the minimum coordinate. Initialize
a neutral position with `fixed_zero()`. Validate untrusted encodings with
`fixed_valid(x)` before comparing them. Ordinary unsigned comparison
preserves coordinate order. The bootstrap type checker sees a `u64`,
so it cannot distinguish a raw pixel count from an encoded coordinate.

## Construction and arithmetic

`fixed_scale()` returns the number of ticks in one pixel. `fixed_zero()`
and `fixed_one()` return encoded constants. All functions below return
`result`. Error 1 means an invalid coordinate encoding, 2 means the
rounded result exceeds the coordinate range, and 3 means division by zero.
Invalid encodings take priority over arithmetic errors.

| Call | Value in the success arm |
| --- | --- |
| `fixed_from_ticks(negative, n)` | Coordinate with unsigned magnitude `n` millionths and the specified sign |
| `fixed_from_int(negative, n)` | Coordinate with unsigned magnitude `n` pixels and the specified sign |
| `fixed_magnitude(x)` | Unsigned number of millionths in the magnitude of `x` |
| `fixed_neg(x)`, `fixed_abs(x)` | Negated or absolute coordinate |
| `fixed_add(a, b)`, `fixed_sub(a, b)` | Exact sum or difference |
| `fixed_mul(a, b)`, `fixed_div(a, b)` | Product or quotient rounded to a millionth |
| `fixed_round(x)`, `fixed_trunc(x)` | Encoded whole pixels rounded to nearest or toward zero |
| `fixed_floor(x)`, `fixed_ceil(x)` | Encoded whole pixels rounded down or up |

`negative` is a `bool`. Both signs of zero have one representation.
Nearest rounding breaks ties away from zero. For example, −0.5 rounds
to −1 and 0.5 to 1. To avoid a potentially 24-digit intermediate,
multiplication splits one operand into whole and fractional pixels,
then rounds only once. All partial products are bounded by 10¹⁸.

## Sliders and animation

All five calls return a checked, encoded coordinate. Error 4 indicates
an invalid interval or step. Error 5 indicates progress outside the
permitted window.

| Call | Behavior |
| --- | --- |
| `fixed_clamp(x, lo, hi)` | Clip to the closed interval. Reject reversed endpoints. |
| `fixed_snap(x, lo, hi, step)` | Clip and select the closest stop starting at `lo`. Ties go to the higher stop. The encoded step must be positive and divide the span exactly. |
| `fixed_normalize(x, lo, hi)` | Clip and map to the encoded interval [0, 1]. Require `lo < hi`. |
| `fixed_lerp(a, b, t)` | Interpolate in either direction with an encoded fraction `t` from zero to one. |
| `fixed_lerp_ratio(a, b, elapsed, duration)` | Interpolate from raw unsigned counts in matching units. Require `elapsed <= duration`. Zero duration returns error 3. |

For a timeline use `fixed_lerp_ratio` directly, with timestamps or frame
numbers. It rounds the final position once. Even when the span multiplied
by elapsed time exceeds a 64-bit word, it keeps the full precision of the
fraction. The fallback compares two-word products at up to 41 thresholds.
This covers the whole coordinate range and the full unsigned timestamp
range, including reversed timelines and exact half ticks below zero.

## Exact decimal text

For decimal input and output compile [decimal.oil](decimal.oil) after
`fixed.oil`.

* `fixed_parse(text: bytes) -> result` accepts an optional ASCII sign,
  one or more whole digits, and an optional period followed by one to
  six digits. It accepts leading zeros. It rejects malformed input or
  more than 32 bytes with error 6 and excess fractional digits with
  error 7. Even a seventh zero is rejected. A syntactically valid value
  outside the coordinate range returns error 2.
* `fixed_format(x: u64, start: u64, capacity: u64) -> result needs { native }`
  writes one ASCII byte per cell. The result gives the number of bytes
  written, with no terminator and no redundant sign or trailing fractional
  zeros. Reserve 14 cells for the longest spelling, `-999999.999999`.
  The full capacity must lie within the 4,194,304-cell workspace. An
  invalid encoding returns error 1. An invalid or insufficient span
  returns error 8. Neither failure modifies the destination.

For output pass the returned count to `write_cells(start, count)`. For
a stable copy use `bytes_from_cells(start, count)` after checking
`count < bytes_remaining()`. Only formatting uses caller-owned cells.

## Verification

Run `bootstrap/lib/fixed/verify.sh` from the repository root. Python 3
provides an independent oracle using exact rational numbers, boundary
cross-products and deterministic random values. Decimal tests also check
canonical round trips, exact fits at the workspace boundary and failed
writes against unchanged sentinel cells. Both Linux targets are
compiled. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the
second seed and check byte-identical executables for each target.

## Geometry

Compile [geometry.oil](geometry.oil) after `fixed.oil`. The routines below
use the same coordinate representation and return `result`. They require
the bootstrap seed with `leading_zeros` support.

* `fixed_sqrt(x)` gives the nearest millionth of the square root. Error 9
  means a negative radicand. The largest accepted input gives 1,000.
* `fixed_hypot(x, y)` returns the Euclidean length of a vector.
  `fixed_distance2(ax, ay, bx, by)` measures the distance between two
  points. Both round only the final length. A two-word fallback handles
  squared distances up to 8 × 10²⁴ ticks². Error 2 signals that the
  rounded length exceeds the coordinate range.
* `fixed_dot2(ax, ay, bx, by)` and `fixed_cross2(ax, ay, bx, by)` give
  the scalar dot product and determinant. `fixed_affine_axis(a, b, x, y, t)`
  evaluates one matrix row `a*x + b*y + t`. Call it for each output axis
  with that row's coefficients and translation. Both products and the
  translation are combined before rounding. Large opposing terms may
  cancel even when either individual product would exceed the range.
* `fixed_unit_axis(x, y)` returns the x component of the normalized
  vector. `fixed_direction_axis(ax, ay, bx, by)` gives the corresponding
  direction from A to B. Swap x and y in each pair for the y component.
  Both handle a span wider than the largest coordinate, compare squared
  thresholds for exact rounding and reject a zero vector with error 3.

### Collision and hit testing

These queries return `ok(1)` for a hit or `ok(0)` for a miss.

* `fixed_circles_touch(ax, ay, ar, bx, by, br)` includes tangency.
  `fixed_circle_hit(x, y, cx, cy, radius)` tests a point against a closed
  circle. Negative radii return error 9. Both compare squared magnitudes
  directly, so a gap smaller than half a tick still counts as a miss.
* `fixed_box_hit(x, y, left, top, right, bottom)` includes left and top
  edges and excludes right and bottom edges. Empty boxes miss every
  point. Inverted bounds return error 4.

## Motion curves

Compile [motion.oil](motion.oil) after `fixed.oil`. Progress functions
accept an encoded value in [0, 1], return an encoded fraction and report
error 5 for out-of-range progress.

* `fixed_ease_in(t)`, `fixed_ease_out(t)` and `fixed_ease_in_out(t)`
  provide quadratic acceleration, deceleration and a symmetric transition.
* `fixed_smoothstep(t)` uses the cubic with zero endpoint velocities.
  `fixed_smootherstep(t)` uses the quintic with zero endpoint velocities
  and accelerations. Both evaluate the polynomial with one final rounding.

### Repeating motion

* `fixed_wrap(x, lo, hi)` maps to [lo, hi). `fixed_ping_pong(x, lo, hi)`
  folds the return leg onto the closed interval. Both handle negative
  coordinates and require strictly increasing endpoints.
* `fixed_move_toward(x, target, step)` advances at most the encoded step
  without overshoot. A negative step returns error 9.
* `fixed_repeat(a, b, elapsed, duration)` restarts the timeline at each
  multiple of duration. `fixed_alternate` with the same arguments
  reverses each successive leg. Elapsed and duration are raw unsigned
  counts. Even a duration greater than half the largest u64 is valid.
  A zero duration returns error 3.

### Bézier paths

`fixed_bezier2(a, b, c, t)` and `fixed_bezier3(a, b, c, d, t)` evaluate
one axis of a quadratic or cubic Bézier path. Pass control coordinates
in order, including start and end. Use the same encoded progress `t`
for each axis. Integer Bernstein weights preserve sub-tick contributions
until the final rounding, including on curves crossing the origin.

`fixed_bezier_parameter(time, x1, x2)` inverts a cubic timing curve from
(0, 0) to (1, 1). Both x controls must lie in [0, 1] or the call returns
error 4. It resolves the nearest millionth of the parameter using 20
exact comparisons. `fixed_bezier_ease(time, x1, y1, x2, y2)` then evaluates
y at that parameter. Y controls may overshoot. Very large y controls
can amplify the half-tick parameter rounding error.

## Cubic splines

Compile [splines.oil](splines.oil) after `fixed.oil`, `geometry.oil` and
`motion.oil`. These functions use no workspace or heap. Supply one axis
per call and use the same progress on all axes.

* `fixed_hermite(a, b, tangent_a, tangent_b, t)` interpolates from A
  to B with prescribed endpoint derivatives. Tangents measure signed
  displacement per unit of progress. To start and stop at rest, use
  `fixed_zero()` for both tangents.
* `fixed_catmull_rom(a, b, c, d, t)` interpolates from B to C along a
  uniform Catmull–Rom spline. The endpoint tangents are (C−A)/2 and
  (D−B)/2, including half ticks. Slide the four-point window forward
  one knot per leg to maintain a continuous tangent for equal durations.

Both paths can overshoot the interval between the endpoints. They round
only the final coordinate. Error 1 indicates an invalid encoding, 5
indicates progress outside [0, 1] and 2 indicates overflow.

### Path velocity

`fixed_hermite_derivative`, `fixed_catmull_rom_derivative`,
`fixed_bezier2_derivative` and `fixed_bezier3_derivative` in
`splines.oil` take the same arguments as the corresponding position
functions. They evaluate the analytic derivative at the given progress,
including the endpoints. Each returns signed displacement per unit of
progress. For constant progress over two seconds, divide by an encoded
2 for units per second. Feed both components to `fixed_atan2(vy, vx)`
from `angles.oil` for a heading when the velocity is nonzero.

The derivatives follow the same validation and rounding rules as the
splines. A velocity component can overflow even if the position fits.
For example, a quadratic starting at 0 with a first control of 600,000
has initial derivative 1,200,000 and returns error 2.

[The track example](examples/track.oil) follows a spline over one terrain
triangle and checks contact with a gate from (4, 2) to (4, 3) at a radius
of 0.5. Each of 17 frames reports the tangent and samples the height at the
rounded position.
The example uses cells 0 through 13 for decimal output. Run it from
the repository root on Linux x64.

```sh
cd bootstrap/lib/fixed
d=$(mktemp -d)
../../seeds/oil-linux-x64 build fixed.oil decimal.oil geometry.oil motion.oil splines.oil \
    examples/track.oil -o "$d/track"
"$d/track"
```

## Angles and shortest paths

Compile [angles.oil](angles.oil) after `fixed.oil`. Angles are encoded
turns. One tick is 0.00036 degrees.

* `fixed_wrap_turn(angle)` returns a value in [0, 1). `fixed_from_degrees`
  and `fixed_to_degrees` convert encoded values without wrapping. Degree
  conversion returns error 2 when the result is too large.
* `fixed_turn_delta(a, b)` returns the shortest signed rotation from A
  to B. Opposite headings choose the positive half turn.
  `fixed_lerp_turn(a, b, t)` follows that route with encoded progress
  and returns a wrapped angle. Exact half-tick positions round toward
  increasing turns.
* `fixed_sin(angle)` and `fixed_cos(angle)` return encoded values in
  [−1, 1]. The implementation reduces the phase in integer turns and
  uses a sine expansion through degree 17 on one quadrant. It keeps
  12 fractional decimal places internally. Allow one tick of absolute
  output error. Cardinal angles have exact values.
  The verifier compares all 250,001 first-quadrant samples with rounded
  host sine values and checks monotonicity.
* `fixed_atan2(y, x)` and `fixed_heading(ax, ay, bx, by)` return a signed
  angle in [−0.5, 0.5] turns, with +0.5 on the negative x axis. They
  reject a zero vector with error 3. The comparison uses 18 bisection
  steps on half-tick angles. Allow one tick of angular error.
* `fixed_rotate_x(x, y, cx, cy, angle)` and `fixed_rotate_y` with the same
  arguments rotate a point around a pivot. Positive angles move +x
  toward +y. Both calls need the original x and y. They use 12-place
  coefficients so long radii retain precision. Quarter turns are exact.
  For other angles the tests allow one tick on offsets up to 10,000
  units and 32 ticks across the entire range. A rotated coordinate outside
  the range returns error 2 independently for each axis.

## Inverse transforms

[geometry.oil](geometry.oil) also provides `fixed_inverse_x` and
`fixed_inverse_y` with arguments `(a, b, c, d, tx, ty, x, y)`.
Given a screen point `(x, y)`, solve for its local coordinates under
the matrix with rows `(a, b)`, `(c, d)` and translation `(tx, ty)`.
The functions divide exact two-word determinants before rounding.
Error 3 means a singular transform. Error 2 means the requested local
coordinate cannot be represented. If the forward mapping rounded the
screen point, that rounding can still affect the inverse.

## Paths and intersections

Use [geometry.oil](geometry.oil) to project a pointer or a game object
onto a straight path. `fixed_line_progress(ax, ay, bx, by, x, y)` returns
the signed fraction along the infinite line from A to B.
`fixed_segment_progress` with the same arguments clips that fraction
to [0, 1] before checking for overflow. It is suitable for a diagonal
slider or a bounded rail. Coincident endpoints return error 3.

`fixed_closest_line_axis(ax, ay, bx, by, x, y)` gives the x coordinate of
the point on the line nearest to (x, y). `fixed_closest_segment_axis`
with the same arguments limits the point to the segment. Swap each x and
y pair for the other component. The exact fraction is applied before
rounding, even on rails so long that one tick of progress spans two
whole pixels. A point segment returns its endpoint. A line through
coincident endpoints returns error 3. A line projection can return
error 2 on one axis independently of the other.

`fixed_segment_distance(ax, ay, bx, by, x, y)` measures the shortest
distance to the closed segment, rounding the length only once. Error 2
means that length exceeds the range after rounding.
`fixed_capsule_hit(x, y, ax, ay, bx, by, radius)` tests a round-ended
stroke or a disk swept from A to B. A negative radius returns error 9.
An exact three-word comparison includes tangency and rejects every gap
without rounding. For example, at radius zero a distance of less than
half a tick still misses unless the point lies exactly on the segment.
If A and B coincide, these calls reduce to point distance and circle hit.

`fixed_segments_touch(ax, ay, bx, by, cx, cy, dx, dy)` checks the closed
segments AB and CD. Shared endpoints, collinear overlaps and point segments
count as contact. `fixed_triangle_hit(x, y, ax, ay, bx, by, cx, cy)` checks
the point against the closed triangle ABC in either winding order. A
zero-area triangle returns error 4. Both calls return `ok(1)` or `ok(0)`
using exact orientation signs even for subpixel areas.

`fixed_line_intersection_axis(ax, ay, bx, by, cx, cy, dx, dy)` returns
the x coordinate of the crossing of infinite lines AB and CD. Swap
all x and y pairs for the y component. Parallel or degenerate lines
return error 3. An unrepresentable component returns error 2.
`fixed_segment_intersection_axis` with the same arguments restricts
both lines to their closed segments. Disjoint segments return error 10.
A collinear overlap of positive length returns error 3. A unique shared
point succeeds, including contact at a single collinear endpoint or
with a point segment. Both functions round only the final coordinate.

### Sampling a triangle

`fixed_triangle_sample(x, y, ax, ay, bx, by, cx, cy, va, vb, vc)`
interpolates an encoded scalar at (x, y) from values at vertices A, B
and C. Use a call per texture coordinate, color channel or terrain
height. For example, a triangle (0, 0), (4, 0), (0, 4) with heights
−2, 6, 2 has height 1 at (1, 1). The plane extends outside the
triangle. Call `fixed_triangle_hit` first to restrict the domain.

`fixed_barycentric_a(x, y, ax, ay, bx, by, cx, cy)` returns the weight
of A. Rotate the vertex pairs to obtain weights B and C. Rounding can
keep the three returned weights from summing to exactly one.
`fixed_triangle_sample` retains exact weights until rounding the final
value. Both calls accept either winding order and report error 4 for
a zero-area triangle or error 2 for a rounded result outside the range.

### Reflecting a velocity

`fixed_reflect_axis(vx, vy, nx, ny)` returns the horizontal component of a
velocity reflected across a surface whose normal is (nx, ny). Swap the
velocity and normal axes for the vertical component. Supply the original
values to both calls. The normal can have any nonzero magnitude. A zero
normal returns error 3. The function evaluates the exact reflection
before rounding, so even a one-tick normal works.

## A deterministic game loop

[The bouncing point](examples/bounce.oil) keeps four state cells and
14 temporary text cells. Its fixed step is smaller than each box dimension.
Frame 8 hits a corner exactly. Later frames keep the distance traveled
past each wall. The final output column tests a circular trigger centered
on the origin. The [reference check](tests/bounce.py) derives every frame
from elapsed time using independent rational triangle waves.

```sh
cd bootstrap/lib/fixed
d=$(mktemp -d)
../../seeds/oil-linux-x64 build fixed.oil decimal.oil geometry.oil motion.oil \
    examples/bounce.oil -o "$d/bounce"
"$d/bounce"
```

## Picking a moving control

[The rotating card](examples/pick.oil) takes a screen-space pointer as
two decimal coordinates. It eases a card along a quadratic path while
rotating from 0.875 to 0.125 turns through zero. Each frame maps the
pointer into local space and tests the half-open rectangle. The example
uses cells 0 through 13 to print coordinates. The [pointer tests](tests/pick.py)
include all four edges at frame 10.

```sh
cd bootstrap/lib/fixed
d=$(mktemp -d)
../../seeds/oil-linux-x64 build fixed.oil decimal.oil geometry.oil motion.oil angles.oil \
    examples/pick.oil -o "$d/pick"
"$d/pick" -1.5 -1
```

### Eight-direction timing check

Axis-aligned and diagonal headings have exact answers. The optimized
`fixed_atan2` and `fixed_heading` detect those cases before bisection.
[The workload](tests/headings.oil) computes 65,536 directions. A second
workload samples arbitrary slopes. [The harness](tests/headings.py)
checks full output equality between implementations, compares every
heading with host math and verifies each timed checksum.

On one Linux x64 run pinned to logical CPU 6, the median of seven fresh
processes after warmup fell from 276.78 ms to 2.99 ms for the eight-way
workload. Free headings measured 323.36 ms and 323.01 ms respectively.
Both implementations returned the same angles. One free vector
(x = 25,453 ticks, y = 21,092 ticks) differed from host math by one tick
close to the half-tick threshold. The general tests retain that case.
These timings include startup and digest updates and only cover this
library workload. Reproduce from the repository root, choosing an
available CPU.

```sh
cd bootstrap/lib/fixed
d=$(mktemp -d)
git show 87fed0d:bootstrap/lib/fixed/angles.oil > "$d/prior.oil"
../../seeds/oil-linux-x64 build fixed.oil "$d/prior.oil" tests/headings.oil -o "$d/before"
../../seeds/oil-linux-x64 build fixed.oil angles.oil tests/headings.oil -o "$d/after"
taskset -c 6 python3 tests/headings.py "$d/before" "$d/after"
```
