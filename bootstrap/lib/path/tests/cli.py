"""End-to-end command behavior. Paths may be non-UTF8 on Linux."""
import subprocess


def run(command, args, output=b'', status=0, error=b''):
    r = subprocess.run([*command, *args], capture_output=True, timeout=10)
    if (r.returncode, r.stdout, r.stderr) != (status, output, error):
        raise AssertionError(f'{str(args)[:160]} returned {r.returncode}, {r.stdout[:120]}, {r.stderr[:120]}')


def examples(command):
    cases = [
        (['posix', 'normalize', '/src/lib/../tests/'], b'/src/tests\n'),
        (['posix', 'normalize', b'other/../\xff'], b'\xff\n'),
        (['posix', 'normalize', ''], b'.\n'),
        (['windows', 'normalize', 'logs/../c:today'], b'.\\c:today\n'),
        (['windows', 'resolve', 'D:/src/app', '../lib'], b'D:\\src\\lib\n'),
        (['windows', 'join', 'c:/a', 'c:src'], b'c:\\a\\src\n'),
        (['windows', 'relative', '//h/s/src/lib', '//H/S/out'], b'..\\..\\out\n'),
        (['posix', 'common', '/x', '/x86'], b'/\n'),
        (['posix', 'join', 'x' * 4096, 'y' * 4096], b'x' * 4096 + b'/' + b'y' * 4096 + b'\n'),
        (['posix', 'relative', '/a' * 2048, '/' + 'b' * 4095], b'../' * 2048 + b'b' * 4095 + b'\n'),
    ]
    for args, output in cases:
        run(command, args, output)
    errors = [
        (['posix', 'normalize', 'a' * 4097], 1),
        (['windows', 'normalize', '//host'], 2),
        (['windows', 'resolve', 'C:/', 'D:foo'], 5),
        (['windows', 'relative', 'C:/', 'd:/'], 6),
    ]
    for args, code in errors:
        run(command, args, status=2, error=f'path error {code}\n'.encode())
    bad = [[], ['x', 'normalize', '/'], ['windows', 'join', 'x'], ['posix', 'typo', '/'],
           ['posix', 'normalize', 'a', 'b']]
    for args in bad:
        proc = subprocess.run([*command, *args], capture_output=True, timeout=10)
        if proc.returncode != 2 or proc.stdout or not proc.stderr.startswith(b'usage: opath '):
            raise AssertionError(proc)
    return len(cases) + len(errors) + len(bad)
