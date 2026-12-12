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
