"""Exercise the example as a user would, including partial output on errors."""

import subprocess


def examples(command):
    usage = "usage: timestamps [--keep-zone] STAMP...\n"
    a = '2024-03-01T00:15:00.1200+05:45'
    b = '1969-12-31t23:59:59.999999999-00:01'
    c = '2020-01-01T00:00:00-00:00'
    d = '2019-02-29T04:05:06Z'
    first = '2024-02-29T18:30:00.12Z\n'
    cases = [
        ([], 2, '', usage),
        (['--keep-zone'], 2, '', usage),
        ([a], 0, first, ''),
        ([a, b, c], 0, first + '1970-01-01T00:00:59.999999999Z\n2020-01-01T00:00:00Z\n', ''),
        (['--keep-zone', a, c], 0, '2024-03-01T00:15:00.12+05:45\n' + c + '\n', ''),
        ([d], 2, '', 'invalid timestamp at argument 1\n'),
        (['--keep-zone', d], 2, '', 'invalid timestamp at argument 2\n'),
        ([a, d, b], 2, first, 'invalid timestamp at argument 2\n'),
    ]
    for args, status, output, error in cases:
        result = subprocess.run([*command, *args], timeout=10, capture_output=True, text=True)
        if (result.returncode, result.stdout, result.stderr) != (status, output, error):
            raise AssertionError(result)
    return len(cases)


def roundtrips(command):
    """Compare each zone with datetime and check canonicalization is stable."""
    from datetime import datetime, timedelta, timezone
    from random import Random

    rng = Random(20210301)
    expected, samples, canonical = [], [], []
    # One sample at every representable offset, plus an unknown local offset.
    for zone in range(2880):
        minutes = zone - 1440 if zone else 0
        delta = timedelta(minutes=minutes)
        tz = timezone(delta)
        local = datetime(2, 1, 1, tzinfo=tz) + timedelta(seconds=rng.randrange(315400000000))
        utc = local.astimezone(timezone.utc)
        width = rng.randrange(10)
        fraction = ('.' + str(rng.randrange(10**width)).zfill(width)) if width else ''
        formatted = fraction.rstrip('0').rstrip('.')
        wall = local.replace(tzinfo=None).isoformat()
        offset = local.isoformat()[-6:] if zone else '-00:00'
        samples.append(wall.lower() + fraction + offset)
        expected.append(utc.replace(tzinfo=None).isoformat() + formatted + 'Z')
        canonical.append(wall + formatted + (offset if minutes or not zone else 'Z'))
    for index in range(0, len(samples), 128):
        part = slice(index, index + 128)
        for mode, texts, wanted in (([], samples, expected), (['--keep-zone'], samples, canonical),
                                    ([], canonical, expected), ([], expected, expected)):
            output = subprocess.check_output([*command, *mode, *texts[part]], text=True, timeout=15)
            if output.splitlines() != wanted[part]:
                raise AssertionError(f'Normalization mismatch in batch {index} with options {mode}')
    return 4 * len(samples)
