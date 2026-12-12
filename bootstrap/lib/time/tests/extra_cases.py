"""Reference values for optional time modules."""
import calendar
from datetime import date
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
