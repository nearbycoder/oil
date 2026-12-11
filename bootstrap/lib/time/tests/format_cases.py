from datetime import date


def spans(width):
    limit = 4194304
    huge = 2**64 - 1
    return ((0, width, True), (3, 50, True), (limit - width, width, True),
            (0, width - 1, False), (limit - width, width + 1, False),
            (limit, width, False), (huge, width, False), (1, huge, False))


def civil(kind):
    limit = date.max.toordinal()
    if kind == 'clock':
        for seconds in (0, 1, 3599, 3600, 43199, 43200, 86399):
            h, rem = divmod(seconds, 3600)
            m, s = divmod(rem, 60)
            for start, size, valid in spans(8):
                yield (seconds, start, size), (f'{h:02}:{m:02}:{s:02}' if valid else 'e7',)
        yield (86400, 0, 8), ('e2',)
        return
    for day in (date.min, date(999, 10, 7), date(1900, 2, 28), date(2000, 12, 31),
                date(2021, 1, 1), date(2024, 2, 29), date.max):
        y, w, d = day.isocalendar()
        text = {'date': day.isoformat(), 'week': f'{y:04}-W{w:02}-{d}',
                'ordinal': f'{day.year:04}-{day.timetuple().tm_yday:03}'}[kind]
        for start, size, valid in spans(len(text)):
            yield (day.toordinal() - 1, start, size), (text if valid else 'e7',)
    yield (limit, 0, 10), ('e1',)
