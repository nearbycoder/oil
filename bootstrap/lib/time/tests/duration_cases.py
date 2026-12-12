"""Use unbounded integers for comparison with Oil's split representation."""
from datetime import date
from itertools import product

LIMIT = date.max.toordinal() * 86400
BILLION = 10**9
MAX_U64 = 2**64 - 1


def intervals():
    seconds = (0, 1, 86399, 86400, 62135596800, LIMIT - 1, LIMIT, MAX_U64)
    nanos = (0, 1, 900000001, BILLION - 1, BILLION, MAX_U64)
    for a, b, c, d in product(seconds, nanos, seconds, nanos):
        delta = (c - a) * BILLION + d - b
        if a >= LIMIT or c >= LIMIT:
            result = 'e3', 'e3'
        elif b >= BILLION or d >= BILLION:
            result = 'e6', 'e6'
        elif delta < 0:
            result = 'e8', 'e8'
        else:
            result = divmod(delta, BILLION)
        yield (a, b, c, d), result


def shifts():
    seconds = (0, 1, 86399, 86400, 62135596800, LIMIT - 1, LIMIT, MAX_U64)
    nanos = (0, 1, 900000001, BILLION - 1, BILLION, MAX_U64)
    counts = (0, 1, BILLION - 1, BILLION, BILLION + 1, 86400 * BILLION, MAX_U64)
    for stamp, ns, backward, count in product(seconds, nanos, (0, 1), counts):
        target = stamp * BILLION + ns + (-count if backward else count)
        if ns >= BILLION:
            result = 'e6', 'e6'
        elif stamp >= LIMIT or not 0 <= target < LIMIT * BILLION:
            result = 'e3', 'e3'
        else:
            result = divmod(target, BILLION)
        yield (stamp, ns, backward, count), result
