"""Independent host-free references for both path syntaxes."""
import ntpath
import posixpath
from random import Random


def canonical(mode, text):
    if mode == 'p':
        return posixpath.normpath(text)
    name = ntpath.normpath(text)
    volume, rest = ntpath.splitdrive(name)
    return name + '\\' if volume.startswith('\\\\') and not rest else name


def normalizations():
    rng = Random(2301)
    prefixes = {'p': ['', '/', '//', '///', '////'], 'w': ['', 'C:', 'd:\\', '/', '//h/share/', '\\\\a\\b\\']}
    parts = ('a', 'b', 'data.bin', '.d', '.', '..', 'x y', '木', 'résumé', '...', '123', '..')
    for mode, options in prefixes.items():
        for prefix in options:
            for tail in ('', '.', '..', 'a/..', 'a/../..', '../a/../..', 'a//b/./c//..',
                         'a/.b/..//../', 'a/.../b/.//c/', 'abc/.../../../.'):
                text = prefix + tail
                yield (mode, text, ''), ('v' + canonical(mode, text),)
            for _ in range(60):
                text = prefix + rng.choice(parts)
                for _ in range(rng.randrange(16)):
                    sep = rng.choice(('/', '//', '\\', '/\\')) if mode == 'w' else rng.choice(('/', '//'))
                    text += sep + rng.choice(parts)
                yield (mode, text, ''), ('v' + canonical(mode, text),)
    yield ('p', 'x' * 4097, ''), ('e1',)
    yield ('w', '//host/', ''), ('e2',)
    yield ('w', '//?/C:/x', ''), ('e2',)
    for mode, text in [('p', 'a/' * 2048), ('w', '//s/' + 'a' * 4092),
                       ('p', 'x' * 4096), ('p', '../' * 1365 + 'y')]:
        yield (mode, text, ''), ('v' + canonical(mode, text),)
