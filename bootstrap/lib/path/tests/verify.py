"""Native and emulated executions plus cross-seed image comparisons."""
from pathlib import Path
import os
import platform
import subprocess
import tempfile

import cases
import checker
import cli
import laws
import normalize
import relations

ROOT = Path(__file__).resolve().parents[1]
SEEDS = ROOT.parents[1] / 'seeds'
HOST = {'x86_64': 'x64', 'aarch64': 'arm64'}[platform.machine()]
GUEST, KEY = ('arm64', 'QEMU_AARCH64') if HOST == 'x64' else ('x64', 'QEMU_X86_64')
RUNNERS = {HOST: []}
if os.environ.get(KEY):
    RUNNERS[GUEST] = [os.environ[KEY]]


def compare(command, mode, values):
    samples = list(values)
    count = 0
    for offset in range(0, len(samples), 128):
        batch = samples[offset:offset + 128]
        args = [str(n) for inputs, _ in batch for n in inputs]
        result = subprocess.run([*command, mode, *args], capture_output=True, timeout=30, check=True)
        if result.stderr:
            raise AssertionError(result.stderr)
        lines = iter(result.stdout.decode().splitlines())
        for inputs, expected in batch:
            actual = tuple(next(lines, None) for _ in expected)
            if actual != tuple(map(str, expected)):
                raise AssertionError(f'{mode} {str(inputs)[:150]} wanted {str(expected)[:200]}, got {str(actual)[:200]}')
            count += len(expected)
        if next(lines, None) is not None:
            raise AssertionError(f'extra rows in {mode}')
    return count


def builds(directory, name, sources):
    images = {}
    for cpu, runner in RUNNERS.items():
        for target in (HOST, GUEST):
            path = directory / f'{name}-{cpu}-{target}'
            subprocess.run([*runner, SEEDS / f'oil-linux-{cpu}', 'build', *sources, '-o',
                            path, '--target', f'linux-{target}'], cwd=ROOT, check=True, timeout=30)
            if target in images and images[target].read_bytes() != path.read_bytes():
                raise AssertionError(f'{name} images for {target} differ between seeds')
            images[target] = path
    return {cpu: [*runner, images[cpu]] for cpu, runner in RUNNERS.items()}


def main():
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        library = ['layout.oil', 'parts.oil']
        probes = builds(directory, 'probe', [*library, 'tests/probe.oil'])
        spans = builds(directory, 'spans', [*library, 'tests/spans.oil'])
        library += ['normalize.oil', 'join.oil', 'compare.oil']
        bounds = builds(directory, 'bounds', [*library, 'tests/bounds.oil'])
        paths = builds(directory, 'paths', [*library, 'tests/paths.oil'])
        examples = builds(directory, 'opath', [*library, 'example.oil'])
        law = builds(directory, 'laws', [*library, 'tests/laws.oil'])
        for cpu, command in probes.items():
            checks = compare(command, 'separator', cases.separators())
            checks += compare(command, 'layout', cases.layouts())
            checks += compare(command, 'anchor', cases.anchors())
            checks += compare(command, 'leaf', cases.leaves())
            checks += compare(command, 'extension', cases.extensions())
            checks += compare(command, 'index', cases.indices())
            if subprocess.check_output(spans[cpu], timeout=15) != b'bcd':
                raise AssertionError('wrong copied span')
            subprocess.run(bounds[cpu], timeout=15, check=True)
            checks += compare(paths[cpu], 'normalize', normalize.normalizations())
            checks += compare(paths[cpu], 'join', normalize.joins())
            checks += compare(paths[cpu], 'resolve', normalize.resolutions())
            checks += compare(paths[cpu], 'common', relations.commons())
            checks += compare(paths[cpu], 'relation', relations.predicates())
            checks += compare(paths[cpu], 'relative', relations.relatives())
            checks += cli.examples(examples[cpu])
            checks += compare(paths[cpu], 'extension', cases.replacements())
            checks += laws.verify(law[cpu])
            compiler = [*RUNNERS[cpu], SEEDS / f'oil-linux-{cpu}']
            checks += checker.verify(compiler, [ROOT / name for name in library], directory / 'consumer.oil')
            print(f'{checks} lexical path comparisons passed on linux-{cpu}')
        if GUEST not in RUNNERS:
            print(f'Built linux-{GUEST}. Set {KEY} to compare both seeds and run the other target.')


if __name__ == '__main__':
    main()
