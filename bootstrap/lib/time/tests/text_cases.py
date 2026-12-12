"""Strict grammar and semantic checks for the bounded text parsers."""

from datetime import date


def malformed(sample):
    for n in range(len(sample)):
        yield sample[:n]
        for char in ('x', ' ', 'é'):
            yield sample[:n] + char + sample[n+1:]
    yield sample + '\n'
    yield sample + ' '
    yield sample + '0'


def day_forms(kind):
    for day in [date.min, date.max, date(2021, 1, 1), date(2000, 2, 29),
                *(date.fromordinal(n) for n in range(1, date.max.toordinal(), 12017))]:
        year, week, dow = day.isocalendar()
        fields = {'date': day.isoformat(), 'ordinal': f'{day.year:04}-{day.timetuple().tm_yday:03}',
                  'week': f'{year:04}-W{week:02}-{dow}'}
        yield (fields[kind],), (day.toordinal() - 1,)
    sample, *invalid = {
        'date': ('2024-03-02', '0000-01-01', '1900-02-29', '2000-00-00', '2001-04-31', '9999-13-01'),
        'ordinal': ('2024-062', '0000-001', '2023-366', '2000-000', '2000-367'),
        'week': ('2024-W09-6', '0000-W01-1', '2021-W53-1', '2024-W00-1', '9999-W52-7'),
    }[kind]
    for text in invalid:
        yield (text,), ('e1',)
    for text in malformed(sample):
        yield (text,), ('e5',)


def clocks():
    for seconds in [*range(0, 86400, 137), 86399]:
        h, rem = divmod(seconds, 3600)
        m, s = divmod(rem, 60)
        yield (f'{h:02}:{m:02}:{s:02}',), (seconds,)
    for text in ('24:00:00', '23:60:00', '23:59:60', '99:99:99'):
        yield (text,), ('e2',)
    for text in malformed('23:59:59'):
        yield (text,), ('e5',)


def zones():
    for minutes in range(1440):
        for sign in ('+', '-'):
            text = f'{sign}{minutes // 60:02}:{minutes % 60:02}'
            zone = 1440 + minutes if sign == '+' else (1440 - minutes if minutes else 0)
            yield (text,), (zone,)
    for text in ('Z', 'z'):
        yield (text,), (1440,)
    for text in ('+24:00', '+01:60', '-45:12'):
        yield (text,), ('e4',)
    for text in malformed('-23:59'):
        yield (text,), ('e5',)


def stamps():
    from datetime import datetime, timezone
    for year in (1, 4, 1582, 1900, 1969, 1970, 2000, 2024, 9999):
        for ymd in (f'{year:04}-01-01', f'{year:04}-03-01', f'{year:04}-12-31'):
            for clock in ('00:00:00', '01:27:59', '23:59:59'):
                for suffix in ('Z', 'z', '+00:00', '-00:00', '-14:00', '-23:59', '+05:45', '+23:59'):
                    text = f'{ymd}t{clock}{suffix}'
                    local = datetime.fromisoformat(text.replace('z', '+00:00').replace('Z', '+00:00'))
                    zone = 0 if suffix == '-00:00' else 1440 + int(local.utcoffset().total_seconds()) // 60
                    try:
                        utc = local.astimezone(timezone.utc).replace(tzinfo=None)
                        dt = utc - datetime.min
                        values = (dt.days * 86400 + dt.seconds, zone, 0)
                    except OverflowError:
                        values = ('e3',) * 3
                    yield (text,), values
    for text in malformed('2024-03-01T00:15:00+05:45'):
        yield (text,), ('e5',) * 3
    for text, code in (('2023-02-29T01:02:03Z', 1), ('2000-03-01T23:59:60Z', 2),
                       ('2000-03-01T00:00:00+24:00', 4), ('2020-01-01 12:15:30Z', 5)):
        yield (text,), (f'e{code}',) * 3

    base = '1970-01-01T00:00:00.'
    for suffix, zone, offset in [('Z', 1440, 0), ('-00:00', 0, 0), ('-00:01', 1439, -60),
                                 ('+23:59', 2879, 86340)]:
        for width in range(1, 10):
            for fraction in ('0' * width, '9' * width, '123456789'[:width], '1'.zfill(width)):
                yield (base + fraction + suffix,), (62135596800 - offset, zone, int(fraction.ljust(9, '0')))
    for bad in ('', 'x', '1x', '.', '-1', '3.14', ' 01', '01 ', '1e2', '١٢', '1' * 8000):
        yield (base + bad + 'Z',), ('e5',) * 3
    yield (base + '1234567890Z',), ('e6',) * 3
    yield ('0001-01-01T00:00:00.000000001+00:01',), ('e3',) * 3
    yield ('9999-12-31T23:59:59.999999999-00:01',), ('e3',) * 3
    for text in ('20240301T001500Z', '20240301T001500+0545', '2024-03-01T00:15:00+0545'):
        yield (text,), ('e5',) * 3


def basic_stamps():
    from datetime import datetime, timedelta, timezone

    # Cross midnight in either direction around leap day at every minute offset.
    for minutes in range(-1439, 1440):
        zone = timezone(timedelta(minutes=minutes))
        wall = datetime(2024, 3, 1) if minutes >= 0 else datetime(2024, 2, 29, 23, 59, 59)
        local = wall.replace(tzinfo=zone)
        elapsed = local.astimezone(timezone.utc).replace(tzinfo=None) - datetime.min
        digits = '123456789'[:minutes % 10]
        fraction = '.' + digits if digits else ''
        clock = wall.isoformat().replace('-', '').replace(':', '')
        offset = local.isoformat()[-6:].replace(':', '')
        yield (clock + fraction + offset,), (
            elapsed.days * 86400 + elapsed.seconds, 1440 + minutes, int(digits.ljust(9, '0')))

    yield ('00010101T000000Z',), (0, 1440, 0)
    yield ('00010101T235900+2359',), (0, 2879, 0)
    yield ('99991231T000059-2359',), (date.max.toordinal() * 86400 - 1, 1, 0)
    yield ('99991231T235959.999999999Z',), (date.max.toordinal() * 86400 - 1, 1440, 999999999)
    yield ('19700101T000000.000000001Z',), (62135596800, 1440, 1)
    yield ('19700101T054500.1200+0545',), (62135596800, 1785, 120000000)
    for text in malformed('20240301T001500.1200+0545'):
        yield (text,), ('e5',) * 3
    invalid = {
        1: ['00000101T000000Z', '19000229T120000Z', '20230229T100000Z', '20240431T120000Z'],
        2: ['20240101T240000Z', '20240101T126000Z', '20241231T235960Z'],
        3: ['00010101T000000+0001', '99991231T235959.999999999-0001'],
        4: ['20240101T000000-0000', '20240101T000000+2400', '20240101T000000-0160'],
        5: ['2024-01-01T00:00:00Z', '20240101T00:00:00Z', '20240101T000000+05:45',
            '20240101T000000+05', '20240101T000000Z0000', '20240101t000000Z', '20240101T000000z',
            '20240101T000000.Z', '20240101T000000,1Z', '20240101T000000.١Z',
            '20240101T000000.' + '1' * 8000 + 'Z'],
        6: ['20240101T000000.1234567890Z'],
    }
    for code, texts in invalid.items():
        for text in texts:
            yield (text,), (f'e{code}',) * 3
