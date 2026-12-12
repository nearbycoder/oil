"""Compare every output word and all padding against a Python raster oracle."""
import random
import struct
import subprocess
import sys
from fractions import Fraction
from math import isqrt
from pathlib import Path

ARG = struct.Struct("<16Q256I")
OUT = struct.Struct("<Q256I")
SIGN = 1 << 63
MASK = (1 << 64) - 1
CAP = 1 << 24
IMAGE = [(i * 0x9E3779B9) & 0xFFFFFFFF for i in range(256)]
rng = random.Random(704)
payload = bytearray()
expected = []


def case(args, status, pixels=IMAGE, initial=IMAGE):
    words = [n & MASK for n in args]
    payload.extend(ARG.pack(*words, *([0] * (16 - len(words))), *initial))
    expected.append((args, OUT.pack(status, *pixels)))


def surface(base, w, h, pitch):
    return base | ((w - 1) << 24) | ((h - 1) << 37) | ((pitch - 1) << 50)


BASE, W, H, PITCH = 11, 13, 9, 19
DST = surface(BASE, W, H, PITCH)


def at(x, y):
    return BASE + y * PITCH + x


def visible(x, y):
    return 0 <= x < W and 0 <= y < H


def surfaces():
    for layout in [(0, 1, 1, 1), (CAP - 1, 1, 1, 8192), (0, 8192, 2048, 8192),
                   (0, 1, 8192, 1), (CAP - 13, 4, 2, 9), (BASE, W, H, PITCH)]:
        case((0, *layout), surface(*layout))
    for bad in [(0, 3, 1, 2), (0, 0, 1, 1), (0, 1, 0, 1), (0, 1, 8193, 1),
                (0, 1, 1, 8193), (CAP - 12, 4, 2, 9), (MASK, 1, 1, 1), (0, 1, MASK, 1)]:
        case((0, *bad), SIGN + 1)
    for s in [SIGN, MASK, surface(CAP - 1, 2, 1, 2), surface(0, 5, 1, 4)]:
        case((1, s, 0, 0), SIGN + 1)
        case((2, s, 0, 0, 0), SIGN + 1)
    for x in (-32769, -32768, -1, 0, 1, W - 1, W, 32767, 32768):
        for y in (-1, 0, H - 1, H):
            case((1, DST, x, y), IMAGE[at(x, y)] if visible(x, y) else SIGN + 2)
            pixels = IMAGE.copy()
            if visible(x, y):
                pixels[at(x, y)] = 0xFFFFFFFF
            status = int(visible(x, y)) if -32768 <= x <= 32767 else SIGN + 2
            case((2, DST, x, y, 0xFFFFFFFF), status, pixels)
    case((2, DST, 0, 0, 1 << 32), SIGN + 3)


def views():
    case((3, SIGN, 0, 0, 1, 1), SIGN + 1)
    for x, y, w, h in [(0, 0, W, H), (W - 1, H - 1, 1, 1), (2, 3, 7, 4),
                       (0, 0, W, 0), (0, 0, 0, H), (1, 0, W, H), (0, 1, W, H),
                       (MASK, 0, 1, 1), (0, 0, 1, MASK)]:
        good = w > 0 and h > 0 and x + w <= W and y + h <= H
        case((3, DST, x, y, w, h), surface(at(x, y), w, h, PITCH) if good else SIGN + 2)


INK = 0xCAFE4321


def painted(args, covers):
    pixels = IMAGE.copy()
    count = 0
    for y in range(H):
        for x in range(W):
            if covers(x, y):
                pixels[at(x, y)] = INK
                count += 1
    case(args, count, pixels)


def boxes():
    yield from [(-32768, -32768, 65535, 65535), (32767, 0, 65535, H),
                (-1, -1, 1, 1), (0, 0, W, H), (W - 1, H - 1, W, H)]
    for _ in range(80):
        yield rng.randint(-W, W), rng.randint(-H, H), rng.randrange(2 * W), rng.randrange(2 * H)


def fills():
    for x, y, w, h in boxes():
        painted((4, DST, x, y, w, h, INK), lambda a, b: x <= a < x + w and y <= b < y + h)
    case((4, DST, 0, 0, 65536, 1, INK), SIGN + 2)
    case((4, DST, -32769, 0, W, H, INK), SIGN + 2)
    case((4, DST, 0, 0, W, H, MASK), SIGN + 3)


def lines():
    points = [(3, 5, x, y) for x in range(-2, W + 2, 2) for y in range(-3, H + 3, 2)]
    points.extend([(-32768, -32768, 32767, 32767), (-32768, 7, 32767, 6),
                   (0, -32768, 1, 32767), (1, 1, 1, 1), (-1, -1, -1, -1)])
    for x, y, a, b in points:
        steps = max(abs(x - a), abs(y - b))
        dots = {(x, y)}
        if steps:
            for k in range(steps + 1):
                dots.add((x + (2 * k * (a - x) + steps) // (2 * steps),
                          y + (2 * k * (b - y) + steps) // (2 * steps)))
        for endpoints in [(x, y, a, b), (a, b, x, y)]:
            painted((5, DST, *endpoints, INK), lambda u, v: (u, v) in dots)
    case((5, DST, 0, 0, 32768, 0, INK), SIGN + 2)
    case((5, DST, 0, 0, 0, -32769, INK), SIGN + 2)


def rings():
    circles = [(0, 0, 0), (0, -32768, 32767), (-32767, 0, 32767),
               (32767, 4, 32767), (0, 32767, 32765), (6, 4, 4)]
    circles.extend((rng.randint(-W, 2 * W), rng.randint(-H, 2 * H), r) for r in range(30))
    for x, y, r in circles:
        for thickness in [0, 1, r, r + 1, 65535]:
            hole = (r - thickness) ** 2 if thickness <= r else -1
            painted((6, DST, x, y, r, thickness, INK),
                    lambda a, b: hole < (a - x) ** 2 + (b - y) ** 2 <= r ** 2)
    case((6, DST, 0, 0, 32768, 1, INK), SIGN + 2)
    case((6, DST, 0, 0, 1, MASK, INK), SIGN + 2)


def colors():
    for components in [(0, 255, 0, 33), (255, 0, 0, 0), (255, 255, 255, 255),
                       (1, 2, 3, 4), (10, 256, 0, 0), (MASK, 0, 0, 0)]:
        case((7, *components),
             int.from_bytes(bytes(components), "big") if max(components) <= 255 else SIGN + 3)


def over(src, dst):
    a = src >> 24
    b = dst >> 24
    if a == 0:
        return dst
    total = a * 255 + b * (255 - a)
    out = ((total + 127) // 255) << 24
    for shift in (0, 8, 16):
        num = ((src >> shift) & 255) * a * 255
        num += ((dst >> shift) & 255) * b * (255 - a)
        out |= ((2 * num + total) // (2 * total)) << shift
    return out


def over_cases():
    for a in range(256):
        for b in [0, 1, 127, 255, rng.randrange(256)]:
            src = (a << 24) | rng.getrandbits(24)
            dst = (b << 24) | rng.getrandbits(24)
            case((8, src, dst), over(src, dst))
    case((8, MASK, 0), SIGN + 3)
    case((8, 0, 1 << 32), SIGN + 3)


def copies():
    # Emulate simultaneous reads from an immutable snapshot, including
    # scrolling in each direction and views with interleaving row gaps.
    for base, w, h, pitch in [(BASE, W, H, PITCH), (at(3, 1), 6, 7, PITCH),
                              (0, 8, 8, 12), (at(W, 0), 4, H, PITCH),
                              (215, 4, 5, 6), (at(1, 0), 2, 5, 20)]:
        for x in (-4, -1, 0, 1, 4, W - 1):
            for y in (-3, -1, 0, 1, 3, H):
                args = (9, DST, x, y, surface(base, w, h, pitch))
                mapping = {at(i + x, j + y): base + j * pitch + i for j in range(h)
                           for i in range(w) if visible(i + x, j + y)}
                if pitch != PITCH and set(mapping) & set(mapping.values()):
                    case(args, SIGN + 4)
                else:
                    pixels = IMAGE.copy()
                    for out, src in mapping.items():
                        pixels[out] = IMAGE[src]
                    case(args, len(mapping), pixels)
    case((9, DST, 0, 0, SIGN), SIGN + 1)
    case((9, DST, 32768, 0, DST), SIGN + 2)


SRC = surface(210, 5, 3, 7)


def sprite_cases():
    for mode in range(8):
        image = [IMAGE[210 + j * 7:215 + j * 7] for j in range(3)]
        if mode & 4:
            image = [row[::-1] for row in image]
        for _ in range(mode & 3):
            image = list(zip(*image[::-1]))
        for x, y, w, h in [(1, 2, 5, 3), (-2, -1, 5, 3), (W - 3, H - 2, 5, 3),
                           (2, 1, 3, 5), (0, 0, 1, 1), (4, 5, 7, 9),
                           (-3, 0, 16, 9), (1, -3, 8, 16), (0, 0, 0, 3),
                           (-32768, -32768, 65535, 65535), (W - 1, H - 1, 2, 2)]:
            samples = {}
            for a in range(W):
                for b in range(H):
                    if x <= a < x + w and y <= b < y + h:
                        i = (2 * (a - x) + 1) * len(image[0]) // (2 * w)
                        j = (2 * (b - y) + 1) * len(image) // (2 * h)
                        samples[at(a, b)] = image[j][i]
            yield (DST, x, y, SRC, w, h, mode), samples


def sprites():
    for args, samples in sprite_cases():
        pixels = IMAGE.copy()
        for out, src in samples.items():
            pixels[out] = over(src, IMAGE[out])
        case((10, *args), len(samples), pixels)
    case((10, DST, 0, 0, SRC, W, H, 8), SIGN + 2)
    case((10, DST, 0, 0, SRC, W, 65536, 0), SIGN + 2)
    case((10, DST, 0, 0, DST, 1, 1, 0), SIGN + 4)
    case((10, DST, W, 0, DST, 1, 1, 0), 0)


def modulate(src, tint):
    return sum(((((src >> i) & 255) * ((tint >> i) & 255) + 127) // 255) << i
               for i in (0, 8, 16, 24))


def tints():
    for args, samples in sprite_cases():
        for tint in [0xFFFFFFFF, 0x00ABCDEF, 0xB2356F11]:
            pixels = IMAGE.copy()
            for out, src in samples.items():
                pixels[out] = over(modulate(src, tint), IMAGE[out])
            case((11, *args, tint), len(samples), pixels)
    case((11, DST, 0, 0, SRC, W, H, 0, MASK), SIGN + 3)


def masks():
    for args, samples in sprite_cases():
        for ink in [0x90D5A10E, 0xFF231DBC]:
            pixels = IMAGE.copy()
            for out, src in samples.items():
                alpha = ((src >> 24) * (ink >> 24) + 127) // 255
                pixels[out] = over((alpha << 24) | (ink & 0xFFFFFF), IMAGE[out])
            case((12, *args, ink), len(samples), pixels)
    case((12, DST, 0, 0, SRC, W, H, 0, MASK), SIGN + 3)
    case((12, DST, 0, 0, DST, W, H, 0, INK), SIGN + 4)


def inside(points, x, y):
    # Independent edge-function test with the top-left tie rule.
    edges = list(zip(points, points[1:] + points[:1]))
    area = sum(a * d - c * b for (a, b), (c, d) in edges)
    if area == 0:
        return False
    for (a, b), (c, d) in edges:
        if area < 0:
            a, b, c, d = c, d, a, b
        cross = (c - a) * (2 * y + 1 - 2 * b) - (d - b) * (2 * x + 1 - 2 * a)
        if cross < 0 or (cross == 0 and not (d < b or (b == d and c > a))):
            return False
    return True


def triangles():
    points = [[(0, 0), (W, 0), (0, H)], [(W, 0), (W, H), (0, H)],
              [(0, 0), (0, H), (0, H)], [(0, 0), (3, 3), (9, 9)],
              [(-32768, -32768), (32767, 32767), (0, 32767)]]
    for a in range(W):
        for b in range(H):
            assert inside(points[0], a, b) != inside(points[1], a, b)
    for _ in range(125):
        points.append([(rng.randint(-9, 20), rng.randint(-5, 14)) for _ in range(3)])
    for corners in points:
        for order in (corners, corners[::-1]):
            args = tuple(n for pair in order for n in pair)
            painted((13, DST, *args, INK), lambda x, y: inside(corners, x, y))
    case((13, DST, 0, 0, 3, 4, 32768, 0, INK), SIGN + 2)
    case((13, DST, 0, 0, 3, 4, 2, 0, MASK), SIGN + 3)


def gradients():
    for x, y, w, h in boxes():
        start, end = rng.getrandbits(32), rng.getrandbits(32)
        for axis in (0, 1):
            pixels = IMAGE.copy()
            count = 0
            for a in range(W):
                for b in range(H):
                    if x <= a < x + w and y <= b < y + h:
                        n, d = (a - x, w - 1) if axis == 0 else (b - y, h - 1)
                        color = 0
                        for shift in (0, 8, 16, 24):
                            c1, c2 = (start >> shift) & 255, (end >> shift) & 255
                            v = ((d - n) * c1 + n * c2 + d // 2) // d if d else c1
                            color |= v << shift
                        pixels[at(a, b)] = color
                        count += 1
            case((14, DST, x, y, w, h, axis, start, end), count, pixels)
    case((14, DST, 0, 0, W, H, 2, INK, 0), SIGN + 2)
    case((14, DST, 0, 0, W, H, 0, INK, MASK), SIGN + 3)


def strokes():
    for x, y, w, h in boxes():
        for t in [0, 1, 3, 65535]:
            painted((15, DST, x, y, w, h, t, INK),
                    lambda a, b: 0 <= min(a - x, x + w - 1 - a, b - y, y + h - 1 - b) < t)
    case((15, DST, 0, 0, W, H, MASK, INK), SIGN + 2)


def picks():
    for args, samples in sprite_cases():
        for x, y in [(-1, 0), (1, -1), (0, 0), (W - 1, H - 1),
                     (5, 4), (W, H - 1), (1, 1), (7, 3)]:
            threshold = rng.randint(1, 255)
            src = samples.get(at(x, y), 0) if visible(x, y) else 0
            case((16, *args, x, y, threshold), int((src >> 24) >= threshold))
    case((16, DST, 0, 0, SRC, W, H, 0, 0, 0, 0), SIGN + 2)
    case((16, DST, 0, 0, SRC, W, H, 0, 0, 0, 256), SIGN + 2)


def rounded(f):
    return int(f + Fraction(1, 2))


def blend(src, dst, mode, opacity):
    # Evaluate normalized channel equations as rationals.
    sa = rounded(Fraction((src >> 24) * opacity, 255))
    front = (sa << 24) | (src & 0xFFFFFF)
    if mode == 1:
        return over(dst, front)
    s, d = Fraction(sa, 255), Fraction(dst >> 24, 255)
    if mode in (2, 3):
        alpha = d * (s if mode == 2 else 1 - s)
        return (rounded(255 * alpha) << 24) | (dst & 0xFFFFFF)
    if mode == 0 or not s or not d:
        return over(front, dst)
    alpha = s + d - s * d
    out = rounded(alpha * 255) << 24
    for shift in (0, 8, 16):
        a = Fraction((src >> shift) & 255, 255)
        b = Fraction((dst >> shift) & 255, 255)
        shared = a * b if mode == 4 else a + b - a * b
        channel = s * ((1 - d) * a + d * shared) + d * (1 - s) * b
        out |= rounded(255 * channel / alpha) << shift
    return out


def layers():
    for mode in range(6):
        for opacity in [0, 1, 127, 254, 255]:
            for alpha in (0, 1, 37, 128, 255):
                src = (alpha << 24) | rng.getrandbits(24)
                for da in (0, 1, 128, 255):
                    dst = (da << 24) | rng.getrandbits(24)
                    case((17, src, dst, mode, opacity), blend(src, dst, mode, opacity))
        for base, w, h, pitch in [(BASE, W, H, PITCH), (at(3, 2), 6, 4, PITCH),
                                  (at(W, 0), 5, 7, PITCH), (210, 5, 3, 7), (15, 5, 3, 7)]:
            for x, y in [(-2, -1), (0, 0), (2, 1), (1, 0), (W - 1, H - 1), (0, -32768)]:
                opacity = rng.randrange(256)
                args = (18, DST, x, y, surface(base, w, h, pitch), mode, opacity)
                mapping = {at(i + x, j + y): base + j * pitch + i for j in range(h)
                           for i in range(w) if visible(i + x, j + y)}
                if pitch != PITCH and set(mapping) & set(mapping.values()):
                    case(args, SIGN + 4)
                else:
                    pixels = IMAGE.copy()
                    for out, source in mapping.items():
                        pixels[out] = blend(IMAGE[source], IMAGE[out], mode, opacity)
                    case(args, len(mapping), pixels)
    case((17, 0, MASK, 0, 255), SIGN + 3)
    case((17, 0, 0, 6, 255), SIGN + 2)
    case((17, 0, 0, 0, 256), SIGN + 3)
    case((18, DST, 0, 0, SIGN, 0, 1), SIGN + 1)
    case((18, DST, -32769, 0, SRC, 0, 1), SIGN + 2)
    case((18, DST, 0, 0, SRC, 6, 1), SIGN + 2)
    case((18, DST, 0, 0, SRC, 0, 256), SIGN + 3)


def coverage_color(ink, fraction):
    return (rounded((ink >> 24) * fraction) << 24) | (ink & 0xFFFFFF)


def smooth_lines():
    points = [(3, 5, x, y) for x in range(-2, W + 2, 2) for y in range(-3, H + 3, 2)]
    points.extend([(-32768, -32768, 32767, 32767), (-32768, 7, 32767, 6),
                   (0, -32768, 1, 32767), (1, 1, 1, 1), (-1, -1, -1, -1),
                   (-1, 2, 0, 5), (0, -1, 12, 0), (1, 9, 12, 8), (7, 2, 3, 0)])
    for x, y, a, b in points:
        ink = rng.choice([0x00FF00FF, 0xFFDDCC00, INK, 0x010000FF])
        pixels = IMAGE.copy()
        count = 0
        # Sample by distance to the geometric segment on each scanline.
        steep = abs(b - y) > abs(a - x)
        start, end = (y, x) if steep else (x, y)
        last, stop = (b, a) if steep else (a, b)
        for i in range(W):
            for j in range(H):
                u, v = (j, i) if steep else (i, j)
                if min(start, last) <= u <= max(start, last):
                    t = Fraction(u - start, last - start) if last != start else 0
                    distance = abs(v - (end + t * (stop - end)))
                    if distance < 1:
                        idx = at(i, j)
                        pixels[idx] = over(coverage_color(ink, 1 - distance), IMAGE[idx])
                        count += 1
        for endpoints in [(x, y, a, b), (a, b, x, y)]:
            case((19, DST, *endpoints, ink), count, pixels)
    case((19, SIGN, 0, 0, 5, 4, INK), SIGN + 1)
    case((19, DST, 0, 0, 5, -32769, INK), SIGN + 2)
    case((19, DST, 0, 0, 5, 4, MASK), SIGN + 3)


def rounded_rects():
    # Count individual subpixels by distance to the rectangular core.
    # This also tests clipped fringes at a near-maximum radius.
    layouts = list(boxes()) + [(0, 0, 8, 8), (-2, -1, 13, 11), (0, 0, 1, 7),
                               (-9593, -9593, 65535, 65535), (0, 0, 0, H)]
    for x, y, w, h in layouts:
        for radius in [0, 1, 4, 65535]:
            ink = rng.choice([0x00FF00FF, 0xFFDDCC00, INK, 0x010000FF])
            r = min(radius, w // 2, h // 2) * 16
            pixels = IMAGE.copy()
            count = 0
            for a in range(max(x, 0), min(x + w, W)):
                xs = [16 * (a - x) + i for i in range(1, 16, 2)]
                dx = [max(r - u, u - (w * 16 - r), 0) for u in xs]
                for b in range(max(y, 0), min(y + h, H)):
                    ys = [16 * (b - y) + j for j in range(1, 16, 2)]
                    dy = [max(r - v, v - (h * 16 - r), 0) for v in ys]
                    hits = sum(i * i + j * j <= r * r for i in dx for j in dy)
                    if hits:
                        idx = at(a, b)
                        pixels[idx] = over(coverage_color(ink, Fraction(hits, 64)), IMAGE[idx])
                        count += 1
            case((20, DST, x, y, w, h, radius, ink), count, pixels)
    case((20, SIGN, 0, 0, W, H, 4, INK), SIGN + 1)
    case((20, DST, 32768, 0, W, H, 4, INK), SIGN + 2)
    case((20, DST, 0, 0, W, H, 65536, INK), SIGN + 2)
    case((20, DST, 0, 0, W, H, 4, MASK), SIGN + 3)


def bilinear_pixel(image, i, j, w, h):
    # Evaluate the tent kernels at every source pixel independently.
    def weights(i, size, target):
        center = Fraction((2 * i + 1) * size, 2 * target) - Fraction(1, 2)
        center = min(size - 1, max(0, center))
        return [max(0, 1 - abs(center - pos)) for pos in range(size)]

    wx, wy = weights(i, len(image[0]), w), weights(j, len(image), h)
    taps = [(pixel, u * v * (pixel >> 24)) for row, v in zip(image, wy)
            for pixel, u in zip(row, wx) if u and v]
    alpha = sum(weight for _, weight in taps)
    if not rounded(alpha):
        return 0
    out = rounded(alpha) << 24
    for shift in (0, 8, 16):
        num = sum(weight * ((pixel >> shift) & 255) for pixel, weight in taps)
        out |= rounded(Fraction(num, alpha)) << shift
    return out


def bilinear():
    initial = IMAGE.copy()
    initial[210:215] = [0x00FF0000, 0xFF0000FF, 0x0000FF00, 0xFFFFFFFF, 0x01000000]
    for sw, sh in [(5, 3), (1, 3), (5, 1), (1, 1)]:
        for mode in range(8):
            image = [initial[210 + k * 7:210 + k * 7 + sw] for k in range(sh)]
            if mode & 4:
                image = [row[::-1] for row in image]
            for _ in range(mode & 3):
                image = list(zip(*image[::-1]))
            for x, y, w, h in [(0, 0, 1, 1), (-2, -1, 8, 5), (1, 1, 3, 2),
                               (0, 0, sw, sh), (3, 4, 0, 8), (12, 8, 5, 4),
                               (-32768, -32768, 65535, 65535), (0, 0, 10, 7)]:
                args = (DST, x, y, surface(210, sw, sh, 7), w, h, mode)
                pixels = initial.copy()
                samples = {}
                for a in range(max(x, 0), min(x + w, W)):
                    for b in range(max(y, 0), min(y + h, H)):
                        src = bilinear_pixel(image, a - x, b - y, w, h)
                        samples[a, b] = src
                        pixels[at(a, b)] = over(src, initial[at(a, b)])
                case((21, *args), len(samples), pixels, initial)
                px, py = rng.choice(list(samples)) if samples else (0, 0)
                alpha = samples.get((px, py), 0) >> 24
                for threshold in [max(alpha, 1), min(alpha + 1, 255)]:
                    case((22, *args, px, py, threshold), int(alpha >= threshold), initial, initial)
                case((22, *args, -1, 0, 1), 0, initial, initial)
    case((21, DST, 0, 0, DST, W, H, 0), SIGN + 4)
    case((21, DST, 0, 0, DST, 3, 1, 7), SIGN + 4)
    case((21, DST, W, 0, DST, 3, 1, 0), 0)
    case((21, DST, 0, 0, SIGN, 3, 1, 0), SIGN + 1)
    case((21, DST, 0, 0, SRC, 3, 65536, 0), SIGN + 2)
    case((21, DST, 0, 0, SRC, 3, 1, 8), SIGN + 2)
    case((22, DST, 0, 0, DST, W, H, 0, 1, 1, 1), 1)
    case((22, DST, 0, 0, SIGN, W, H, 0, 1, 1, 1), SIGN + 1)
    case((22, DST, 0, 0, SRC, W, H, 0, 1, 1, 0), SIGN + 2)
    case((22, DST, 0, 0, SRC, W, H, 0, 32768, 1, 1), SIGN + 2)


def slice_strip(source, target, lo, hi, tiled):
    strip = list(range(source))
    body = strip[lo:source - hi]
    n = target - lo - hi
    if tiled:
        center = (body * ((n + len(body) - 1) // len(body)))[:n]
    else:
        center = [body[(2 * i + 1) * len(body) // (2 * n)] for i in range(n)]
    return strip[:lo] + center + strip[source - hi:]


def nine_slices():
    src = surface(210, 7, 5, 9)
    for tile in range(4):
        for borders in [(0, 0, 0, 0), (2, 1, 1, 2), (1, 3, 5, 1), (6, 0, 0, 4)]:
            l, t, r, b = borders
            for x, y, w, h in [(0, 0, W, H), (1, 1, 7, 5), (-3, -2, 17, 12),
                               (0, 0, l + r, t + b), (2, 3, l + r + 1, t + b + 1),
                               (0, 0, 0, 1), (-32768, -32768, 65535, 65535),
                               (W - 2, H - 2, 12, 8), (W, 0, 9, 9)]:
                args = (23, DST, x, y, src, w, h, *borders, tile)
                if not w or not h:
                    case(args, 0)
                    continue
                cols = slice_strip(7, w, l, r, tile & 1)
                rows = slice_strip(5, h, t, b, tile & 2)
                pixels = IMAGE.copy()
                count = 0
                for a in range(max(x, 0), min(x + w, W)):
                    for c in range(max(y, 0), min(y + h, H)):
                        source = IMAGE[210 + rows[c - y] * 9 + cols[a - x]]
                        pixels[at(a, c)] = over(source, IMAGE[at(a, c)])
                        count += 1
                case(args, count, pixels)
    for borders in [(7, 0, 0, 0), (1, 0, 6, 0), (0, 3, 0, 2),
                    (MASK, 0, 1, 0), (0, 1, 0, MASK)]:
        case((23, DST, 0, 0, src, W, H, *borders, 0), SIGN + 2)
    case((23, DST, 0, 0, src, 3, H, 1, 1, 3, 1, 0), SIGN + 2)
    case((23, DST, 0, 0, src, W, 1, 1, 1, 1, 1, 0), SIGN + 2)
    case((23, DST, 0, 0, src, W, H, 1, 1, 1, 1, 4), SIGN + 2)
    case((23, DST, 0, 0, SIGN, W, H, 1, 1, 1, 1, 0), SIGN + 1)
    case((23, DST, 0, 0, DST, W, H, 1, 1, 1, 1, 0), SIGN + 4)
    case((23, DST, W, 0, DST, W, H, 1, 1, 1, 1, 0), 0)


def radial():
    pairs = [(0, 0), (32767, 0), (0, 32767), (1, 32766), (23169, 23169)]
    pairs.extend((i, j) for i in range(16) for j in range(16))
    pairs.extend((v, v) for v in range(1, 23170, 113))
    for _ in range(256):
        x = rng.randrange(32768)
        pairs.append((x, rng.randint(0, isqrt(32767**2 - x**2))))
    for dx, dy in pairs:
        case((25, dx, dy), isqrt((dx * dx + dy * dy) << 32))
    circles = [(0, 0, 0), (0, -32768, 32767), (0, 32767, 32767),
               (23169, 23169, 32767), (-32767, 0, 32767), (6, 4, 4)]
    circles.extend((rng.randint(-W, 2 * W), rng.randint(-H, 2 * H), r) for r in range(28))
    for x, y, radius in circles:
        for start, end in [(INK, 0), (0x00FF0000, 0xFF00FFFF), (0, 0),
                           (0xFF33AABB, 0xFFAABB11), (rng.getrandbits(32), rng.getrandbits(32))]:
            pixels = IMAGE.copy()
            count = 0
            for i in range(W):
                for j in range(H):
                    square = (i - x)**2 + (j - y)**2
                    if square > radius**2:
                        continue
                    count += 1
                    t = Fraction(isqrt(square << 32), radius << 16) if radius else Fraction(0)
                    a, b = (start >> 24) * (1 - t), (end >> 24) * t
                    color = rounded(a + b) << 24
                    if color:
                        for shift in (0, 8, 16):
                            channel = a * ((start >> shift) & 255) + b * ((end >> shift) & 255)
                            color |= rounded(channel / (a + b)) << shift
                        pixels[at(i, j)] = over(color, IMAGE[at(i, j)])
            case((24, DST, x, y, radius, start, end), count, pixels)
    case((24, SIGN, 0, 0, 0, INK, 0), SIGN + 1)
    case((24, DST, -32769, 0, 4, INK, 0), SIGN + 2)
    case((24, DST, 0, 0, 32768, INK, 0), SIGN + 2)
    case((24, DST, 0, 0, 4, INK, MASK), SIGN + 3)


def verify():
    surfaces()
    views()
    fills()
    lines()
    rings()
    colors()
    over_cases()
    copies()
    sprites()
    tints()
    masks()
    triangles()
    gradients()
    strokes()
    picks()
    layers()
    smooth_lines()
    rounded_rects()
    bilinear()
    nine_slices()
    radial()
    command = sys.argv[1:]
    got = subprocess.check_output(command, input=bytes(payload), timeout=30)
    assert len(got) == len(expected) * OUT.size, (len(got), len(expected))
    for i, (args, wanted) in enumerate(expected):
        output = got[i * OUT.size:(i + 1) * OUT.size]
        if output != wanted:
            differences = [(j, a, b) for j, (a, b) in enumerate(
                zip(OUT.unpack(output), OUT.unpack(wanted))) if a != b]
            raise AssertionError((i, args, differences[:10]))
    print(f"{Path(command[-1]).name} passed {len(expected)} raster comparisons")


if __name__ == "__main__":
    verify()
