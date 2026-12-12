import random
import re

MAX = 2**63 - 1
UNITS = {'': 1, 'B': 1}
UNITS.update({unit + 'B': 1000**i for i, unit in enumerate('kMGTPE', 1)})
UNITS.update({unit + 'iB': 1024**i for i, unit in enumerate('KMGTPE', 1)})


def expected(text, low, high, sizes):
    if len(text) > 4096:
        return 'E15'
    parsed = re.fullmatch(r'([0-9]+)([a-zA-Z]*)', text)
    if not parsed:
        return 'E13'
    digits, suffix = parsed.groups()
    if suffix not in UNITS or (suffix and not sizes):
        return 'E13'
    n = int(digits.lstrip('0') or '0') * UNITS[suffix]
    return str(n) if low <= n <= high else 'E14'


def cases(check, command):
    values = ['', '0', '0000', '+1', '-1', ' 5', '6 ', '1.0', '0x1', '1_0', '2\n',
              '５', '7b', '1kb', '1KB', '3kiB', '1K', 'KiB', 'iB', 'B', '1BB', '1EG',
              '2MiB3', '3kBB', '18446744073709551616x', '10000000000000000000',
              '0' * 4095 + '1', '0' * 4096 + '1']
    for unit, multiplier in UNITS.items():
        for bound in (0, 2, 255, 1000, 4096, MAX):
            for delta in (-1, 0, 1):
                value = max(0, bound // multiplier + delta)
                values.append(f'00{value}{unit}')
    rng = random.Random(2)
    for _ in range(200):
        values.append(str(rng.randrange(2**rng.randrange(1, 70))) + rng.choice(list(UNITS)))
    args, lines = [], []
    for i, text in enumerate(values):
        if i % 3 == 0 or not text:
            args.append('--number=' + text)
        elif i % 3 == 1:
            args.append('-n' + text)
        else:
            args.extend(['-n', text])
        for low, high, sizes in [(0, MAX, False), (2, 255, False),
                                 (0, MAX, True), (1000, 4096, True)]:
            lines.append(expected(text, low, high, sizes))
    args.extend(['--', '005', '-5'])
    lines.extend(['5', '5', '5', 'E14', 'E13', 'E13', 'E13', 'E13'])
    check(command, args, ('\n'.join(lines) + '\n').encode())
