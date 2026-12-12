"""Reference values for optional time modules."""
import calendar
from datetime import date
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_EVEN
from itertools import product

MAX = 2**64 - 1
LIMIT = date.max.toordinal()


def weekdays(year, month, weekday):
    if 1 <= year <= 9999 and 1 <= month <= 12 and 1 <= weekday <= 7:
        for d in range(1, calendar.monthrange(year, month)[1] + 1):
            value = date(year, month, d)
            if value.isoweekday() == weekday:
                yield value.toordinal() - 1


def nth():
    for y, m, w, n in product((1, 1900, 2000, 2023, 2024, 9999), range(1, 13),
                              range(1, 8), range(1, 6)):
        hits = list(weekdays(y, m, w))
        yield (y, m, w, n), (hits[n - 1], hits[-n]) if len(hits) >= n else ('e1', 'e1')
    for pos, limit in enumerate((9999, 12, 7, 5)):
        for invalid in (0, limit + 1, MAX):
            args = [2024, 2, 4, 1]
            args[pos] = invalid
            yield tuple(args), ('e1', 'e1')


def scan(day, weekday, nth, backward, from_end):
    if day >= LIMIT or not 1 <= weekday <= 7 or not 1 <= nth <= 5:
        return 'e1'
    while True:
        day += -1 if backward else 1
        if not 0 <= day < LIMIT:
            return 'e1'
        d = date.fromordinal(day + 1)
        if d.isoweekday() == weekday:
            group = list(weekdays(d.year, d.month, weekday))
            if len(group) >= nth and group[-nth if from_end else nth - 1] == day:
                return day


def find():
    days = [0, 1, LIMIT - 2, LIMIT - 1, LIMIT, MAX]
    days += [date.fromisoformat(day).toordinal() - 1 for day in
             ('1900-02-28', '2000-02-29', '2023-12-31', '2024-02-28', '2024-02-29')]
    for args in product(days, (0, 1, 3, 4, 7, 8, MAX), (0, 1, 3, 5, 6, MAX), (0, 1)):
        yield args, tuple(scan(*args, end) for end in (False, True))


def selected(day, mask):
    return mask & (1 << date.fromordinal(day + 1).weekday())


def workdays():
    for mask in range(1, 128):
        for day in range(7):
            for size in (0, 1, 9, 28):
                start = 737800 + day
                end = start + size
                count = sum(bool(selected(i, mask)) for i in range(start, end))
                yield (start, end, mask, 0), (count,)
    for args, expected in (
            ((0, LIMIT, 127), LIMIT), ((LIMIT, LIMIT, 31), 0), ((0, LIMIT, 1), (LIMIT + 6) // 7),
            ((LIMIT - 1, LIMIT, 31), 1), ((0, LIMIT + 1, 1), 'e1'), ((MAX, MAX, 1), 'e1'),
            ((10, 9, 31), 'e8'), ((0, 10, 0), 'e9'), ((0, 10, 128), 'e9'), ((0, 10, MAX), 'e9')):
        yield (*args, 0), (expected,)


def workshift():
    for mask, start, count, back in product(range(1, 128), range(7), (0, 1, 8, 29), (0, 1)):
        first = 737800 + start
        day = first
        left = count
        while left:
            day += -1 if back else 1
            if selected(day, mask):
                left -= 1
        yield (first, back, count, mask), (day,)
    for args, expected in (
            ((0, 0, LIMIT - 1, 127), LIMIT - 1), ((LIMIT - 1, 1, LIMIT - 1, 127), 0),
            ((0, 0, LIMIT // 7, 1), LIMIT // 7 * 7), ((0, 0, LIMIT // 7 + 1, 1), 'e1'),
            ((0, 1, 1, 31), 'e1'), ((0, 0, MAX, 127), 'e1'), ((LIMIT, 0, 0, 31), 'e1'),
            ((MAX, 1, 0, 31), 'e1'), ((LIMIT - 1, 0, 1, 1), 'e1'), ((0, 0, 0, 0), 'e9'),
            ((0, 0, 1, MAX), 'e9'), ((1, 0, 5, 129), 'e9')):
        yield args, (expected,)


def fiscal():
    for y, month, start in product((1, 2, 1900, 2000, 2024, 9999), range(1, 13), range(1, 13)):
        for day in (1, calendar.monthrange(y, month)[1]):
            d = date(y, month, day)
            label = y - (month < start)
            fiscal_months = list(range(start, 13)) + list(range(1, start))
            quarter = fiscal_months.index(month) // 3 + 1
            yield (d.toordinal() - 1, start, 0, 0), (10 * label + quarter if label else 'e1',)
    for day, start in ((0, 0), (LIMIT, 1), (MAX, 12), (31, 13), (0, MAX)):
        yield (day, start, 0, 0), ('e1',)


def boundaries():
    for y, quarter, start in product((1, 1899, 1900, 1999, 2000, 2024, 9998, 9999),
                                     range(1, 5), range(1, 13)):
        cursor = date(y, start, 1).toordinal() - 1
        boundaries = [cursor]
        # Accumulate real month lengths. Python's calendar handles year 10000.
        year, month = y, start
        for i in range(quarter * 3):
            cursor += calendar.monthrange(year, month)[1]
            month += 1
            if month == 13:
                year, month = year + 1, 1
            if i % 3 == 2:
                boundaries.append(cursor)
        first, stop = boundaries[-2:]
        yield (y, quarter, start, 0), (first if first < LIMIT else 'e1', stop if stop <= LIMIT else 'e1')
    for pos, limit in enumerate((9999, 4, 12)):
        for invalid in (0, limit + 1, MAX):
            args = [2024, 1, 4, 0]
            args[pos] = invalid
            yield tuple(args), ('e1', 'e1')


def rounding():
    modes = (ROUND_FLOOR, ROUND_CEILING, ROUND_HALF_EVEN)
    last = LIMIT * 86400 - 1
    for digits in range(10):
        unit = 10 ** (9 - digits)
        # Ties next to both parities, a second boundary and exact values.
        ns = {0, 1, 999999999, 123456789, 500000000}
        for i in (0, 1, 2, 3, 10**digits - 1):
            center = i * unit + unit // 2
            ns.update((center - 1, center, center + 1, i * unit))
        for stamp, nanos, mode in product((0, 1, 86399, 86400, last), sorted(ns), range(3)):
            if not 0 <= nanos < 10**9:
                continue
            value = Decimal(stamp) + Decimal(nanos).scaleb(-9)
            rounded = value.quantize(Decimal(1).scaleb(-digits), rounding=modes[mode])
            whole, tail = divmod(int(rounded.scaleb(9)), 10**9)
            yield (stamp, nanos, digits, mode), (whole, tail) if whole <= last else ('e3', 'e3')
    for pos, limit in enumerate((last, 999999999, 9, 2)):
        for invalid in (limit + 1, MAX):
            args = [86400, 500000000, 3, 2]
            args[pos] = invalid
            yield tuple(args), ('e3' if pos == 0 else 'e6',) * 2


EPOCH = (date(1970, 1, 1).toordinal() - 1) * 86400
SIGN = 2**63


def tick_samples():
    for digits in range(10):
        scale = 10**digits
        anchors = (-SIGN, SIGN - 1, 0, -scale, scale, -1234 * scale, 5678 * scale,
                   -EPOCH * scale, (LIMIT * 86400 - EPOCH) * scale)
        for anchor in anchors:
            for n in (-scale - 1, -1, 0, 1, scale - 1):
                count = anchor + n
                if -SIGN <= count < SIGN:
                    yield count, digits, divmod(EPOCH * 10**9 + count * 10**(9 - digits), 10**9)


def tickread():
    for count, digits, (whole, nanos) in tick_samples():
        expected = (whole, nanos) if 0 <= whole < LIMIT * 86400 else ('e3', 'e3')
        yield (count & MAX, digits, 0, 0), expected
    for digits in (10, MAX):
        yield (0, digits, 0, 0), ('e6', 'e6')


def tickwrite():
    for count, digits, (whole, nanos) in tick_samples():
        if 0 <= whole < LIMIT * 86400:
            yield (whole, nanos, digits, 4194303), (1, count & MAX)
    for digits in range(10):
        for stamp, ns in product((0, EPOCH - 1, EPOCH, EPOCH + 1, LIMIT * 86400 - 1),
                                 (0, 1, 123456789, 100000000, 999999999)):
            value, loss = divmod((stamp - EPOCH) * 10**9 + ns, 10**(9 - digits))
            if loss:
                expected = 'e6', 42
            elif not -SIGN <= value < SIGN:
                expected = 'e3', 42
            else:
                expected = 1, value & MAX
            yield (stamp, ns, digits, 0), expected
        for outside in (-SIGN - 1, SIGN):
            stamp, ns = divmod(outside * 10**(9 - digits) + EPOCH * 10**9, 10**9)
            if 0 <= stamp < LIMIT * 86400:
                yield (stamp, ns, digits, 0), ('e3', 42)
    for pos, invalid, error in ((0, LIMIT * 86400, 'e3'), (1, 10**9, 'e6'), (2, 10, 'e6'),
                                (3, 4194304, 'e7')):
        for value in (invalid, MAX):
            args = [EPOCH, 0, 0, 0]
            args[pos] = value
            yield tuple(args), (error, 42)


def transition_values(value, change, before, after):
    limit = LIMIT * 86400
    if not (1 <= before <= 2879 and 1 <= after <= 2879):
        return ('e4',) * 4
    if value >= limit or change >= limit:
        return ('e3',) * 4
    local = value + 60 * ((before if value < change else after) - 1440)
    forward = local if 0 <= local < limit else 'e3'
    # Invert both fixed offsets in signed integers and check the UTC rule.
    possible = set()
    for zone in (before, after):
        candidate = value - (zone - 1440) * 60
        if zone == (before if candidate < change else after):
            possible.add(candidate)
    candidates = sorted(t for t in possible if 0 <= t < limit)
    if not possible:
        return forward, 0, 'e10', 'e10'
    if not candidates:
        return forward, 'e3', 'e3', 'e3'
    return forward, len(candidates), candidates[0], candidates[-1]


def transitions():
    limit = LIMIT * 86400
    offsets = ((1140, 1200), (2070, 2100), (1440, 1785), (1, 2879),
               (1439, 1440), (1440, 1441), (1440, 1440), (0, 1), (1440, 2880), (MAX, 1440))
    changes = (0, 3600, EPOCH, limit - 3600, limit - 1, limit, MAX)
    for (a, b), change in product(offsets, changes):
        for before, after in ((a, b), (b, a)):
            values = {0, 1, limit - 1, limit, MAX}
            for base in (0, change, limit):
                for shift in (0, (before - 1440) * 60, (after - 1440) * 60):
                    values.update(base + shift + i for i in (-1, 0, 1))
            for value in sorted(values):
                if 0 <= value <= MAX:
                    args = value, change, before, after
                    yield args, transition_values(*args)
