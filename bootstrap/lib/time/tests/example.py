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
