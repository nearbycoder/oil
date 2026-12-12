import random
import subprocess

MAX = 2**63 - 1
HELP = b"""usage: blocks [options] SIZE...
  -b, --block-size SIZE
      allocation unit in bytes (default 4096)
  -c, --count
      show block count instead of allocated bytes
  -w, --waste
      show unused bytes instead of allocated bytes
  -l, --list
      print one result per size instead of the sum
  -h, --help
      show this help
SIZE accepts decimal bytes and suffixes such as kB, MB, KiB or MiB.
Choose at most one of --count and --waste.
"""


def diagnostics(check, command):
    line = (b'check: argument 1234567891, byte 18446744073709551615: N: '
            b'number outside allowed range [E14]\n')
    check(command, stdout=f'{len(line)}\n'.encode(), stderr=line)
    # A read-only descriptor makes stderr writes fail with EBADF.
    with open('/dev/null', 'rb') as readonly:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=readonly, timeout=10, check=True)
        if result.stdout != b'E9\n':
            raise AssertionError(f'stderr failure was not returned: {result.stdout!r}')


def examples(check, command):
    check(command, ['--help'], HELP)
    check(command, ['-h'], HELP)
    check(command, ['1', '2kB', '4KiB'], b'12288\n')
    check(command, ['-cb4KiB', '1B', '4096', '4097'], b'4\n')
    check(command, ['-lw', '--block-size=1kB', '12', '3kB', '2KiB'], b'988\n0\n952\n')
    check(command, ['1', '--block-size', '2', '0', '-l', '--', '3'], b'2\n0\n4\n')
    check(command, ['-b1', '-l', str(MAX), '1'], f'{MAX}\n1\n'.encode())
    check(command, [str(MAX), '-w'], b'1\n')
    check(command, [str(MAX), '--count'], b'2251799813685248\n')
    failures = [
        ([], 'SIZE: too few occurrences [E18]'),
        (['-cw', '1'], 'argument 1, byte 3: mutually exclusive options [E20]'),
        (['-b1', '-b2', '3'], 'argument 2, byte 2: too many occurrences [E19]'),
        (['-lb'], 'argument 1, byte 3: missing option value [E7]'),
        (['--help='], 'argument 1, byte 7: flag does not accept a value [E8]'),
        (['--block-size=', '1'], 'argument 1, byte 14: --block-size: invalid number or suffix [E13]'),
        (['1', '-b0'], 'argument 2, byte 3: --block-size: number outside allowed range [E14]'),
        (['1', '-b', '--'], 'argument 3, byte 1: --block-size: invalid number or suffix [E13]'),
        (['1', '-l', '2', '--', '-3'], 'argument 5, byte 1: SIZE: invalid number or suffix [E13]'),
        (['-l', '1', str(MAX)], 'argument 3, byte 1: result: number outside allowed range [E14]'),
        (['-b1', str(MAX), '1'], 'argument 3, byte 1: result: number outside allowed range [E14]'),
        ([b'--\xff\n\x1b[31m'], 'argument 1, byte 3: unknown option [E6]'),
    ]
    for args, message in failures:
        check(command, args, stderr=f'blocks: {message}\n'.encode(), status=2)

    rng = random.Random(2048)
    for block in (1, 1000, 4096, 123456789):
        sizes = [0, 1, block - 1, block, block + 1] + [rng.randrange(2**40) for _ in range(96)]
        counts = [(n + block - 1) // block for n in sizes]
        rounded = [n * block for n in counts]
        padding = [a - n for a, n in zip(rounded, sizes)]
        for option, values in [([], rounded), (['--count'], counts), (['-w'], padding)]:
            args = [*option, *map(str, sizes), f'--block-size={block}']
            check(command, args, f'{sum(values)}\n'.encode())
            check(command, ['-l', *args], ''.join(f'{n}\n' for n in values).encode())
