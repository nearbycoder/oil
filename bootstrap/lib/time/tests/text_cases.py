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
                        values = (dt.days * 86400 + dt.seconds, zone)
                    except OverflowError:
                        values = ('e3', 'e3')
                    yield (text,), values
    for text in malformed('2024-03-01T00:15:00+05:45'):
        yield (text,), ('e5', 'e5')
    for text, code in (('2023-02-29T01:02:03Z', 1), ('2000-03-01T23:59:60Z', 2),
                       ('2000-03-01T00:00:00+24:00', 4), ('2020-01-01 12:15:30Z', 5)):
        yield (text,), (f'e{code}', f'e{code}')
