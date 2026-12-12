"""Build both Linux targets and run native and optional emulated tests."""
import os
from pathlib import Path
import platform
import subprocess
import tempfile

import blocks
import numeric
import scan

HOST = {'x86_64': 'x64', 'aarch64': 'arm64'}[platform.machine()]
GUEST, EMULATOR = ('arm64', 'QEMU_AARCH64') if HOST == 'x64' else ('x64', 'QEMU_X86_64')
COMPILER = f'../../seeds/oil-linux-{HOST}'


def build(directory, target, name, files):
    out = Path(directory) / f'{name}-{target}'
    subprocess.run([COMPILER, 'build', *files, '-o', out, '--target', f'linux-{target}'],
                   check=True, timeout=30)
    return out


def check(command, args=(), stdout=b'', stderr=b'', status=0):
    run = subprocess.run([*command, *args], capture_output=True, timeout=10)
    actual = (run.returncode, run.stdout, run.stderr)
    expected = (status, stdout, stderr)
    if actual != expected:
        raise AssertionError(f'{command} {args!r}: expected {expected!r}, got {actual!r}')


def verify(directory, target):
    schema = build(directory, target, 'schema',
                   ['schema.oil', 'usage.oil', 'tests/check.oil', 'tests/schema.oil'])
    scanner = build(directory, target, 'scan',
                    ['schema.oil', 'scan.oil', 'tests/check.oil', 'tests/scan.oil'])
    values = build(directory, target, 'values',
                   ['schema.oil', 'scan.oil', 'values.oil', 'tests/check.oil', 'tests/values.oil'])
    numbers = build(directory, target, 'numbers',
                    ['schema.oil', 'scan.oil', 'values.oil', 'numbers.oil',
                     'tests/check.oil', 'tests/numbers.oil'])
    rules = build(directory, target, 'rules',
                  ['schema.oil', 'scan.oil', 'tests/check.oil', 'tests/rules.oil'])
    limits = build(directory, target, 'limits',
                   ['schema.oil', 'scan.oil', 'values.oil', 'tests/check.oil', 'tests/limits.oil'])
    diagnostics = build(directory, target, 'diagnostic', ['diagnostic.oil', 'tests/diagnostic.oil'])
    sources = ['schema.oil', 'scan.oil', 'values.oil', 'numbers.oil',
               'usage.oil', 'diagnostic.oil', 'example.oil']
    example = build(directory, target, 'blocks', sources)
    if os.environ.get(EMULATOR):
        alternate = Path(directory) / f'cross-blocks-{target}'
        subprocess.run([os.environ[EMULATOR], f'../../seeds/oil-linux-{GUEST}', 'build',
                        *sources, '-o', alternate, '--target', f'linux-{target}'],
                       check=True, timeout=30)
        if example.read_bytes() != alternate.read_bytes():
            raise AssertionError(f'blocks image differs between seeds for linux-{target}')
    if target == GUEST and not os.environ.get(EMULATOR):
        print(f'Built linux-{target}. Set {EMULATOR} to execute it.')
        return
    run = [] if target == HOST else [os.environ[EMULATOR]]
    check([*run, schema], stdout=(
        b'usage: none\nusage: list [options] FILE...\n'
        b'  -a, --all\n      include hidden files\n'
        b'  -A N\n  --max-count COUNT\n      limit results\n'))
    scan.rules(check, [*run, rules])
    scan.events(check, [*run, scanner])
    scan.compare_getopt([*run, scanner])
    name = '--' + '12345678' * 8
    check([*run, values], ['', '--text=', '--text=left=right', '-x1234567890123',
                           '--text', '--', name, b'\xff\n', name + '9'])
    names = [f'opt{i:03}' + 'x' * 58 for i in range(256)]
    check([*run, limits], [*names, 'N' * 32, 'z' * 128, 'z' * 129,
                           '--' + names[0] + '=first', '--' + names[-1] + '=last'])
    numeric.cases(check, [*run, numbers])
    blocks.diagnostics(check, [*run, diagnostics])
    blocks.examples(check, [*run, example])
    print(f'CLI tests passed on linux-{target}')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as temp:
        for cpu in (HOST, GUEST):
            verify(temp, cpu)
