"""Build and compare against datetime. The library itself requires only Oil."""

import calendar
from datetime import date
from pathlib import Path
import os
import platform
import subprocess
import tempfile

import checker
import duration_cases
import example
import extra_cases
import format_cases
import text_cases

ROOT = Path(__file__).resolve().parents[1]
SEEDS = ROOT.parents[1] / 'seeds'
MAX = 2**64 - 1
LIMIT = date.max.toordinal()
HOST = {'x86_64': 'x64', 'aarch64': 'arm64'}[platform.machine()]
GUEST, QEMU_KEY = ('arm64', 'QEMU_AARCH64') if HOST == 'x64' else ('x64', 'QEMU_X86_64')
RUNNERS = {HOST: []}
if os.environ.get(QEMU_KEY):
    RUNNERS[GUEST] = [os.environ[QEMU_KEY]]


def dates():
    for year in [0, 1, 4, 100, 400, 1582, 1600, 1700, 1899, 1900, 1970,
                 2000, 2024, 2100, 2400, 9999, 10000, MAX]:
        valid = 1 <= year <= 9999
        leap = int(valid and calendar.isleap(year))
        for month in [*range(14), MAX]:
            days = calendar.monthrange(year, month)[1] if valid and 1 <= month <= 12 else 0
            for day in [0, 1, 28, 29, 30, 31, 32, MAX]:
                n = date(year, month, day).toordinal() - 1 if 1 <= day <= days else 'e1'
                yield (year, month, day), (leap, days or 'e1', n)


def fields():
    for day in [0, LIMIT - 1, LIMIT, MAX, *range(59, LIMIT, 1009)]:
        if day < LIMIT:
            d = date.fromordinal(day + 1)
            y, week, weekday = d.isocalendar()
            yield (day, 0, 0), (d.year * 10000 + d.month * 100 + d.day, weekday,
                                d.timetuple().tm_yday, 1000 * y + week * 10 + weekday)
        else:
            yield (day, 0, 0), ('e1', 'e1', 'e1', 'e1')


def ordinals():
    for year in [0, 1, 4, 100, 400, 1900, 2000, 2100, 9999, 10000, MAX]:
        for ordinal in (0, 1, 2, 59, 60, 61, 364, 365, 366, 367, MAX):
            value = 'e1'
            if 1 <= year <= 9999 and 1 <= ordinal <= 365 + calendar.isleap(year):
                value = date(year, 1, 1).toordinal() + ordinal - 2
            yield (year, ordinal, 0), (value,)


def hms():
    for hour in (0, 1, 12, 23, 24, MAX):
        for minute in (0, 1, 30, 59, 60, MAX):
            for second in (0, 1, 30, 59, 60, MAX):
                valid = hour < 24 and minute < 60 and second < 60
                value = hour * 3600 + minute * 60 + second if valid else 'e2'
                yield (hour, minute, second), (value,)


def clock():
    for day in (0, 1, 719162, LIMIT - 1, LIMIT, MAX):
        for n in [0, 1, 59, 60, 3661, 86399, 86400, 86401, MAX]:
            value = (n // 3600 * 10000 + n // 60 % 60 * 100 + n % 60) if n < 86400 else 'e2'
            stamp = day * 86400 + n if n < 86400 else 'e2'
            yield (day, n, 0), (value, stamp if day < LIMIT else 'e1')


def unix():
    epoch = (date(1970, 1, 1).toordinal() - 1) * 86400
    limit = LIMIT * 86400
    for anchor in (0, 2**31, 2**32, 2**63, -2**31, limit - epoch, -epoch, limit):
        for diff in (-86400, -1, 0, 1, 86400):
            seconds = anchor + diff
            stamp = (epoch + seconds) & MAX
            expected = (stamp, abs(stamp - epoch)) if stamp < limit else ('e3', 'e3')
            yield (seconds & MAX, stamp, 0), expected


def weeks():
    for y in (0, 1, 4, 100, 400, 1600, 1900, 1970, 1999, 2000, 2015, 2016, 2020, 2021, 9999, 10000, MAX):
        for w in (0, 1, 2, 50, 51, 52, 53, 54, MAX):
            for d in (0, 1, 3, 4, 5, 6, 7, 8, MAX):
                try:
                    day = date.fromisocalendar(y, w, d).toordinal() - 1
                except (ValueError, OverflowError):
                    day = 'e1'
                yield (y, w, d), (day,)


def shifts():
    limits = (LIMIT, LIMIT * 86400)
    for origin in (0, 1, 365, 719162, LIMIT - 1, LIMIT, LIMIT * 86400 - 1, LIMIT * 86400, MAX):
        for backward in (0, 1):
            for count in (0, 1, 2, 365, 86400, LIMIT, MAX - origin, MAX):
                end = origin - count if backward else origin + count
                expected = tuple(end if origin < n and 0 <= end < n else err
                                 for n, err in zip(limits, ('e1', 'e3')))
                yield (origin, backward, count), expected


def month_result(day, months, clamp):
    if day >= LIMIT:
        return 'e1'
    original = date.fromordinal(day + 1)
    y, m = divmod(original.year * 12 + original.month - 1 + months, 12)
    if not 1 <= y <= 9999:
        return 'e1'
    last = calendar.monthrange(y, m + 1)[1]
    if original.day > last and not clamp:
        return 'e1'
    return date(y, m + 1, min(last, original.day)).toordinal() - 1


def months():
    samples = [date(2000, 2, 29), date(2023, 1, 31), date(1900, 3, 30),
               date(2024, 12, 31), date(1999, 5, 17), date(2100, 2, 28)]
    for day in [0, LIMIT - 1, LIMIT, MAX, *(d.toordinal() - 1 for d in samples)]:
        for backward in (0, 1):
            for count in (0, 1, 2, 3, 4, 11, 12, 13, 48, 100, 9998, 9999, 119987, 119988, MAX):
                delta = -count if backward else count
                yield (day, backward, count), tuple(
                    month_result(day, shift, clamp)
                    for shift in (delta, delta * 12) for clamp in (False, True)
                )


def zones():
    for west in (0, 1):
        for hour in (*range(25), MAX):
            for minute in (*range(61), MAX):
                n = 60 * hour + minute
                zone = (1440 - n if n else 0) if west else 1440 + n
                yield (west, hour, minute), (zone if hour < 24 and minute < 60 else 'e4',)


def conversions():
    limit = LIMIT * 86400
    for stamp in (0, 1, 60, 86339, 86400, 62135596800, limit - 60, limit - 1, limit, MAX):
        for zone in (0, 1, 600, 1439, 1440, 1441, 1650, 1785, 2879, 2880, MAX):
            n = (zone - 1440) * 60 if zone else 0
            expected = tuple(t if stamp < limit and 0 <= t < limit else 'e3'
                             for t in (stamp + n, stamp - n))
            yield (stamp, zone, 0), expected if zone <= 2879 else ('e4', 'e4')


def cycle_digest():
    digest = 0
    start = date(1601, 1, 1).toordinal()
    for ordinal in range(start, start + 146097):
        d = date.fromordinal(ordinal)
        digest = (digest * 1000003 + d.year * 10000 + d.month * 100 + d.day) & MAX
        year, week, dow = d.isocalendar()
        digest = (digest * 1000003 + year * 1000 + week * 10 + dow) & MAX
    return digest


def compare(command, mode, cases):
    samples = list(cases)
    count = 0
    for index in range(0, len(samples), 256):
        batch = samples[index:index + 256]
        args = [str(n) for inputs, _ in batch for n in inputs]
        result = subprocess.run([*command, mode, *args], text=True, capture_output=True,
                                timeout=20, check=True)
        if result.stderr:
            raise AssertionError(result.stderr)
        rows = iter(result.stdout.splitlines())
        for inputs, values in batch:
            got = tuple(next(rows, None) for _ in values)
            if got != tuple(map(str, values)):
                raise AssertionError(f'{mode} {inputs}: expected {values}, got {got}')
            count += len(values)
        if next(rows, None) is not None:
            raise AssertionError(f'{mode} emitted extra values')
    return count


def programs(directory, name, sources):
    images = {}
    for cpu, runner in RUNNERS.items():
        for target in (HOST, GUEST):
            path = directory / f'{name}-{cpu}-{target}'
            subprocess.run([*runner, SEEDS / f'oil-linux-{cpu}', 'build', *sources, '-o',
                            path, '--target', f'linux-{target}'], cwd=ROOT, timeout=20, check=True)
            if target in images and path.read_bytes() != images[target].read_bytes():
                raise AssertionError(f'{name} images for {target} differ between seeds')
            images[target] = path
    return {cpu: [*runner, images[cpu]] for cpu, runner in RUNNERS.items()}


def main():
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        builds = programs(directory, 'calendar', ['calendar.oil', 'arithmetic.oil', 'tests/probe.oil'])
        cycles = programs(directory, 'cycle', ['calendar.oil', 'tests/cycle.oil'])
        text = programs(directory, 'text', ['calendar.oil', 'arithmetic.oil', 'parse.oil',
                                             'timestamp.oil', 'tests/text.oil'])
        fmt = programs(directory, 'format', ['calendar.oil', 'arithmetic.oil', 'format.oil', 'tests/format.oil'])
        cli = programs(directory, 'timestamps', ['calendar.oil', 'arithmetic.oil', 'parse.oil',
                                                  'format.oil', 'example.oil'])
        duration = programs(directory, 'duration', ['calendar.oil', 'arithmetic.oil', 'duration.oil',
                                                      'tests/duration.oil'])
        additions = ['schedule.oil', 'fiscal.oil', 'precision.oil', 'ticks.oil', 'transition.oil']
        extras = programs(directory, 'extras', ['calendar.oil', 'arithmetic.oil', *additions,
                                                 'tests/extras.oil'])
        modules = [ROOT / file for file in ('calendar.oil', 'arithmetic.oil', 'duration.oil',
                                            'parse.oil', 'timestamp.oil', 'format.oil', *additions)]
        reference = cycle_digest()
        for cpu, command in builds.items():
            compiler = [*RUNNERS[cpu], SEEDS / f'oil-linux-{cpu}']
            checks = checker.check_api(directory, compiler, modules)
            checks += compare(command, 'date', dates())
            checks += compare(command, 'fields', fields())
            checks += compare(command, 'ordinal', ordinals())
            checks += compare(command, 'clock', clock())
            checks += compare(command, 'hms', hms())
            checks += compare(command, 'unix', unix())
            checks += compare(command, 'week', weeks())
            checks += compare(command, 'shift', shifts())
            checks += compare(command, 'months', months())
            checks += compare(command, 'zone', zones())
            checks += compare(command, 'convert', conversions())
            for kind in ('date', 'ordinal', 'week'):
                checks += compare(text[cpu], kind, text_cases.day_forms(kind))
            checks += compare(text[cpu], 'clock', text_cases.clocks())
            checks += compare(text[cpu], 'zone', text_cases.zones())
            for kind in ('stamp', 'read', 'rfc3339'):
                checks += compare(text[cpu], kind, text_cases.stamps())
            checks += compare(text[cpu], 'basic', text_cases.basic_stamps())
            for kind in ('short', 'huge'):
                bad_span = [(('2000-01-01T00:00:00Z',), ('e7',) * 3)]
                checks += compare(text[cpu], kind, bad_span)
            for kind in ('date', 'week', 'ordinal', 'clock'):
                checks += compare(fmt[cpu], kind, format_cases.civil(kind))
            checks += compare(fmt[cpu], 'zone', format_cases.zones())
            checks += compare(fmt[cpu], 'stamp', format_cases.stamps())
            checks += example.examples(cli[cpu])
            checks += example.roundtrips(cli[cpu])
            checks += compare(duration[cpu], 'elapsed', duration_cases.intervals())
            checks += compare(duration[cpu], 'shift', duration_cases.shifts())
            checks += compare(extras[cpu], 'nth', extra_cases.nth())
            checks += compare(extras[cpu], 'find', extra_cases.find())
            checks += compare(extras[cpu], 'workdays', extra_cases.workdays())
            checks += compare(extras[cpu], 'workshift', extra_cases.workshift())
            checks += compare(extras[cpu], 'fiscal', extra_cases.fiscal())
            checks += compare(extras[cpu], 'boundaries', extra_cases.boundaries())
            checks += compare(extras[cpu], 'rounding', extra_cases.rounding())
            checks += compare(extras[cpu], 'tickread', extra_cases.tickread())
            checks += compare(extras[cpu], 'tickwrite', extra_cases.tickwrite())
            checks += compare(extras[cpu], 'transitions', extra_cases.transitions())
            digest = int(subprocess.check_output(cycles[cpu], timeout=20))
            if digest != reference:
                raise AssertionError(f'Gregorian cycle mismatch on {cpu}')
            checks += 146097
            print(f'{checks} Oil calendar comparisons passed on linux-{cpu}')
        if GUEST not in RUNNERS:
            print(f'Built linux-{GUEST}. Set {QEMU_KEY} for cross-seed and execution checks.')


if __name__ == '__main__':
    main()
