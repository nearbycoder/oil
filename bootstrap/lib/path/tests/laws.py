"""Generate independent sequences of path reductions and rebuilds."""
from random import Random
import subprocess


def pairs():
    rng = Random(918)
    for mode, base, target in [('p', '/', '/'), ('p', '//', '//'),
                               ('w', 'D:/', 'd:\\'), ('w', '//Host/Share/', '\\\\host\\SHARE\\')]:
        choices = ('one', 'One', '..', '.', '..', '..', '.path', 'a:b', 'z:', 'name',
                   'X', 'x', 'tail', '名字', 'part\nwith line break', 'こ', '7:data')
        separators = ('/', '//', '///') if mode == 'p' else ('/', '\\', '/\\', '\\\\')
        for _ in range(500):
            def sample(root):
                components = [rng.choice(choices) for _ in range(rng.randrange(1, 12))]
                return root + ''.join(c + rng.choice(separators) for c in components)
            yield mode, sample(base), sample(target)


def singles():
    for prefix in ('', 'c:', './', 'a/b/../../', 'c:/', 'C:../', '//h/s/', '/'):
        for suffix in ('', 'a', 'file', 'c:app', 'c:', 'Z:/x', 'a/../C:a', '..', 'a/../d:/z'):
            yield 'w', prefix + suffix, ''
    for text in ('', './..', '//a/../b', '///x///.', '/../../..', 'a/../b', r'\c:', b'a/../\xff'):
        yield 'p', text, ''


def verify(command):
    checks = 0
    for mode, samples in [('one', list(singles())), ('pair', list(pairs()))]:
        for first in range(0, len(samples), 128):
            batch = samples[first:first + 128]
            args = [name for item in batch for name in item]
            r = subprocess.run([*command, mode, *args], capture_output=True, timeout=30)
            actual = r.stdout.splitlines()
            if r.returncode or r.stderr or actual != [str(i).encode() for i in range(len(batch))]:
                raise AssertionError((mode, batch[len(actual):len(actual)+1], r.returncode, r.stderr))
        checks += len(samples) * (1 if mode == 'one' else 5)
    return checks
