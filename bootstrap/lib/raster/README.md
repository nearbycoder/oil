# Integer raster graphics in Oil

Draw into the self-hosted compiler's [pixel buffer](../../README.md#packed-pixels).
Each surface is a value describing a rectangle of pixels. A view reuses
the parent's storage, which lets a game cut sprites from a sheet, draw
into a viewport, or move an area of the screen in place. The library
uses integer math throughout and has no runtime dependencies outside Oil.

## Render Dusk Relay

[Dusk Relay](dusk.oil) is a static 480 × 270 scene with a sunset,
a drilling platform, two courier drones and reflections on the water.
From the repository root on Linux, run the following in a shell.

```sh
cd bootstrap/lib/raster
case "$(uname -m)" in
    x86_64) seed=../../seeds/oil-linux-x64 ;;
    aarch64) seed=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d)
"$seed" build surface.oil shapes.oil paint.oil sprites.oil ppm.oil dusk.oil -o "$d/dusk"
"$d/dusk" >"$d/dusk.ppm"
echo "$d/dusk.ppm"
```

The output is a binary P6 portable pixmap. Open it in a PPM viewer.
Both Linux targets produce the same frame. To use your own program,
replace `dusk.oil` and keep the other sources in this order. You may omit
`sprites.oil` or `ppm.oil` if you do not call their functions.

## Render Solstice

[Solstice](solstice.oil) draws a 640 × 360 spaceflight HUD. It clips a
shaded planet to a circular alpha mask, draws antialiased orbital rings,
scales a ship sprite, screen-blends its exhaust and stretches a 24 × 24
panel skin to two different sizes. Run these commands in the same shell
and directory as the Dusk Relay example.

```sh
"$seed" build surface.oil shapes.oil paint.oil sprites.oil layers.oil \
    smooth.oil sampling.oil ppm.oil solstice.oil -o "$d/solstice"
"$d/solstice" >"$d/solstice.ppm"
echo "$d/solstice.ppm"
```

The example uses 294,713 pixels, including the screen and all temporary
surfaces, plus 1,920 packed bytes for PPM output. The three optional
modules `layers.oil`, `smooth.oil` and `sampling.oil` can each follow
`sprites.oil` independently. None allocates scratch space.

## Surfaces and clipping

All numeric arguments are `u64`. Use `raster_surface(base, width, height, pitch)`
to construct a checked surface. Its `ok(s)` payload is an ordinary `u64`.
Base and pitch are in **pixels**. Pitch is the distance between consecutive
row starts. The constructor checks all of the following before encoding
the layout.

* Width and height each fall in 1–8192. Width ≤ pitch ≤ 8192.
* The first pixel is at `base`. The last is at
  `base + (height - 1) * pitch + width - 1`, below 16,777,216.
* `raster_view(s, x, y, w, h)` returns a nonempty, fully contained subrectangle
  with the original pitch. Drawing coordinates in a view start at (0, 0).

The pure functions `raster_valid(s)`, `raster_base(s)`, `raster_width(s)`,
`raster_height(s)` and `raster_pitch(s)` inspect a handle. The first returns
a boolean. Use the other four on valid surfaces. Zero encodes a valid
1 × 1 surface at pixel 0. A surface has no ownership or lifetime tracking.
The application assigns space to its surfaces. The pixel buffer starts
at zero and is independent of workspace cells.

Drawing accepts coordinates from −32768 to 32767. Use `raster_minus(4)`
for −4. It returns an invalid coordinate for magnitudes above 32768.
Nonnegative extents and stroke widths can reach 65535. Empty or fully
clipped draws succeed with `ok(0)`. All coordinates are local to the
destination with positive X to the right and positive Y downwards.

## Drawing

Pixel operations require `needs { native }`. They return a `result`.
A successful draw reports the number of covered destination pixels
after clipping, including samples with zero alpha. Each draw checks
all inputs before changing pixels. The helper functions used internally
by the library assume those checks have run. Use the entry points below.

| Call | Coverage and output |
| --- | --- |
| `raster_get(s, x, y)` | Read a pixel. Out-of-bounds reads report an error. |
| `raster_put(s, x, y, color)` | Replace one pixel if visible. |
| `raster_fill(s, x, y, w, h, color)` | Replace a rectangle, excluding its right and bottom edges. |
| `raster_stroke(s, x, y, w, h, thickness, color)` | Inward frame. Clip after positioning the borders. |
| `raster_line(s, x0, y0, x1, y1, color)` | Include both endpoints. Round nearest, resolving ties toward the larger coordinate. |
| `raster_disk(s, x, y, r, color)` | Integer pixel centers of distance ≤ r from (x, y). Radius 0–32767. |
| `raster_ring(s, x, y, r, thickness, color)` | Fill the disk except centers of distance ≤ r − thickness. Thickness above r fills the disk. |
| `raster_triangle(s, x0, y0, x1, y1, x2, y2, color)` | Integer grid vertices, sample at pixel centers offset by ½, top and left inclusive. Accept either winding. |
| `raster_gradient(s, x, y, w, h, axis, start, end)` | Linear channel interpolation from first to last pixel, 0 horizontal or 1 vertical. A single sample uses start. |

The shapes and gradient above replace all four channels. Pixels use straight
alpha in **AARRGGBB** order from the high byte to the low byte.
`raster_argb(a, r, g, b)` checks four 0–255 components and returns
`ok(color)`. `raster_over(src, dst)` calculates source-over, returning
`ok(color)`. Both are pure. A fully transparent source leaves the
destination unchanged. Channel operations use stored values, round to
nearest with ties up, and perform no gamma conversion.

## Sprites and picking

The source is a whole surface or a `raster_view`. The destination box
is `(x, y, w, h)`. Modes 0–3 rotate the source by that many clockwise
quarter turns. Modes 4–7 first mirror the source horizontally, then
rotate by zero to three turns. Scaling samples the nearest source pixel
at the center of each destination pixel. Ties select the greater index
in the transformed image. Clipping preserves the original scale.

| Call | Behavior |
| --- | --- |
| `raster_copy(dst, x, y, src)` | Copy pixels unchanged at source size. Overlap works for equal pitches, including scrolling in all directions. |
| `raster_sprite(dst, x, y, src, w, h, mode)` | Transform, scale and composite source-over. |
| `raster_tinted(dst, x, y, src, w, h, mode, tint)` | Multiply each channel, including alpha, by the corresponding tint channel divided by 255 before compositing. |
| `raster_mask(dst, x, y, src, w, h, mode, ink)` | Use source alpha as a coverage mask for the ink color. |
| `raster_hit(dst, x, y, src, w, h, mode, px, py, threshold)` | At visible (px, py), return `ok(1)` when the sampled source alpha reaches threshold, otherwise `ok(0)`. Threshold 1–255, evaluated before tint. |

Transformed draws reject overlap between **any source pixel** and the
clipped destination rectangle before sampling. Row padding does not
count. Picking is read-only and works with overlapping surfaces.

## Filtered sprites

Add `sampling.oil` after `sprites.oil`. Use
`raster_bilinear(dst, x, y, src, w, h, mode)` in place of `raster_sprite`
for smooth scaling. The eight transforms, clipped destination box and
overlap rule are identical. At native size the ordinary sprite path runs.
Each other sample interpolates up to four neighbors in premultiplied
alpha, so hidden RGB in transparent texels cannot bleed into the result.
The sample rounds back to straight ARGB before compositing. Edges clamp
to the selected view, including a single row or column. No scratch is
needed. This is a bilinear filter, so steep reductions can still alias.

`raster_bilinear_hit(dst, x, y, src, w, h, mode, px, py, threshold)`
uses the same interpolated alpha for picking. As with `raster_hit`,
overlap is allowed and the threshold is inclusive.

## Nine-slice panels

Also in `sampling.oil`, use
`raster_nine_slice(dst, x, y, src, w, h, left, top, right, bottom, tile)`
for resizable UI skins. Supply four source border widths in pixels. The
corners stay at their original size. Each center strip stretches using
nearest-neighbor sampling by default. Set tile bit 0 to repeat along X
and bit 1 to repeat along Y instead (0–3). Partial tiles at the end are
cropped. Clipping preserves the original tile origin and scale. Pixels
composite source-over with the same overlap rule as `raster_sprite`.

The source must retain at least one center pixel on each axis. A nonempty
destination must fit both fixed borders on each axis. Equal dimensions
to the border sums omit the center. Empty draws succeed after checking
source insets and argument ranges. No intermediate image is allocated.
For example, `raster_nine_slice(hud, 4, 6, skin, 120, 32, 3, 3, 3, 3, 1)`
keeps three-pixel borders and repeats the horizontal pattern.

## Antialiased drawing

Add `smooth.oil` after `sprites.oil`. These operations composite source-over.
A positive coverage counts once even if the scaled ink alpha rounds to zero.
They use no scratch storage.

`raster_line_aa(s, x0, y0, x1, y1, ink)` draws a one-pixel line including
both endpoints. Each integer step along its longer axis splits coverage
between the two neighboring pixel centers according to distance. An
isolated point has full coverage. Reversing the endpoints is exact.
The line retains its original slope and coverage when clipped. Drawing
two joined segments separately blends the shared endpoint twice.

`raster_round_rect(s, x, y, w, h, radius, ink)` fills a rectangle with
circular corners. A radius of zero is a source-over rectangle. Larger
radii (up to 65535) clamp to half the shorter side, rounded down, so
an even square can produce a disk. Coverage samples the centers of an
8 × 8 grid in each pixel and includes points exactly on the arc. Only
partially covered pixels need the full grid calculation. For example,
`raster_round_rect(hud, 8, 6, 96, 14, 7, ink)` draws a pill-shaped meter.

## Radial lighting

Also in `smooth.oil`, `raster_radial(s, x, y, radius, start, end)` draws a
source-over gradient inside the same closed disk as `raster_disk`. Radius
is 0–32767. A zero radius draws one sample using `start`. For each covered
integer pixel center, Euclidean distance is truncated to 16 fractional
bits. The two stops interpolate linearly with distance in premultiplied
alpha, then round to straight ARGB before compositing. The boundary uses
`end` and has no extra edge smoothing. Use a transparent end stop for a
glow, for example `raster_radial(scene, 60, 80, 24, orange, 0)`.

## Compositing layers

Add `layers.oil` after `sprites.oil`. Use `raster_blend(src, dst, mode, opacity)`
for a pure color calculation or `raster_layer(dst, x, y, src, mode, opacity)`
to apply the operation to a source surface at native size. Only pixels
inside the clipped rectangle participate. As in `raster_copy`, overlapping
pixels require equal pitches and read as if from a snapshot. No scratch
space is needed.

Opacity is 0–255 and scales the source alpha, rounded once before blending.
Modes 0 and 1 draw the source over or behind the destination, respectively.
Mode 2 keeps the destination inside the source alpha mask. Mode 3 erases
it through the mask. Both preserve destination RGB. Modes 4 and 5 multiply
and screen, respectively, in the overlapping coverage and retain both
nonoverlapping contributions. For example, use
`raster_layer(scene, 20, 10, lights, 5, 192)` for a screen-blended glow.

## Output and errors

`raster_ppm(s, background, scratch)` requires `needs { native, stdout }`.
It composites against a 24-bit RGB background, drops alpha and emits
RGB bytes, returning the total file length. Scratch is a caller-owned
**packed byte offset** in the 32 MiB cell workspace. Reserve
`max(17, 3 * width)` bytes, also available from
`raster_ppm_size(s)` as a pure `result`. The writer preserves memory
outside this range. An I/O failure can leave a partial file.

| Error | Cause |
| --- | --- |
| `err(1)` | Invalid surface or layout |
| `err(2)` | Invalid coordinate, extent, inset, view, read, orientation, mode, axis or threshold |
| `err(3)` | Color, channel or opacity outside its range |
| `err(4)` | Unsupported overlap |
| `err(5)` | PPM scratch range exceeds the byte workspace |
| `err(65536 + errno)` | Linux output failure reported by `packed_write` |

## Verification

Run [verify.sh](verify.sh) in this directory. The test harness uses
Python 3 and standard shell utilities. On Linux x64, set `QEMU_AARCH64`
to the absolute path of a user-mode emulator to run ARM64 as well.
On ARM64 use `QEMU_X86_64` for the reverse direction. With the emulator,
both seeds build all six test programs for both targets and compare
the executables byte for byte.

[Independent pixel checks](tests/oracle.py) include row padding and
unchanged neighbors, both triangle windings, clipping at extreme
coordinates, simultaneous-copy semantics and all sprite transforms.
The oracle also evaluates layer modes and filter weights with rational
arithmetic, samples rounded corners on a grid, assembles nine-slice strips
and compares radial distances with Python's integer square root.
[Full-capacity checks](tests/limits.oil) tile every pixel with two
triangles and scroll the entire screen. [Export tests](tests/export.py)
compare exact output bytes and exercise write failures. Both rendered
scenes have pinned SHA-256 digests.

To time the unscaled sprite path, compile [batch.oil](tests/batch.oil)
in place of `dusk.oil`. The program builds a transparent sprite, composites
3,000 instances against a 640 × 360 buffer and prints the covered sample
count and a rolling hash of every output pixel. Expected values are
`2650402` and `18034256322670006863`. The workload includes setup, clipping,
blending and the final hash, with no window or image file I/O.
