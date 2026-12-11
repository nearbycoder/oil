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


def zone_text(zone):
    if zone == 1440:
        return 'Z'
    n = abs(zone - 1440) if zone else 0
    return ('+' if zone > 1440 else '-') + f'{n // 60:02}:{n % 60:02}'


def zones():
    for zone in range(2880):
        yield (zone, 4, 6), (zone_text(zone),)
    for zone in (0, 1440, 1800):
        text = zone_text(zone)
        for start, size, valid in spans(len(text)):
            yield (zone, start, size), (text if valid else 'e7',)
    yield (2880, 0, 6), ('e4',)


def stamps():
    from datetime import datetime, timedelta
    limit = date.max.toordinal() * 86400
    for stamp in (0, 1, 86400, 62135596800, limit - 1):
        for zone in (0, 1, 1190, 1440, 1441, 1785, 2879):
            local = stamp + (zone - 1440) * 60 if zone else stamp
            if not 0 <= local < limit:
                yield (stamp, 0, 35, 0, zone), ('e3',)
                continue
            prefix = (datetime.min + timedelta(seconds=local)).isoformat()
            for nanos in (0, 123000, 12345678, 120000001, 999999999, *(10**i for i in range(9))):
                fraction = f'.{nanos:09}'.rstrip('0') if nanos else ''
                text = prefix + fraction + zone_text(zone)
                for start, size, valid in spans(len(text)):
                    yield (stamp, start, size, nanos, zone), (text if valid else 'e7',)
    yield (0, 0, 35, 10**9, 0), ('e6',)
    yield (limit, 0, 35, 0, 1440), ('e3',)
    yield (0, 0, 35, 0, 2880), ('e4',)
