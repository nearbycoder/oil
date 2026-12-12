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


    for part in ('C:logs', 'z:stream', '1:test', 'x:/logs', 'a:'):
        expected = 'v.\\' + part.replace('/', '\\')
        for prefix in ('./', '.\\', '././', 'dir/../'):
            yield ('w', prefix + part, ''), (expected,)


def joins():
    for mode, choices, lib in [
        ('p', ['', '.', '..', 'a', '../foo', 'a/b/..', 'a/b', '/root', '/', '//',
               '//server', '//server/a', '///x', '../../child', 'D:/dir', r'c:\base'], posixpath),
        ('w', ['', '.', '..', '../sub', 'a/b', 'dir/..', 'C:', 'c:tail', 'D:sub', 'C:../z',
               'e:/', r'c:\a', 'C:/a/b', r'\relative', '/root', '\\', '//host/share',
               '//s/data/foo', '//s/data/', r'\\a\b\more'], ntpath),
    ]:
        for a in choices:
            for b in choices:
                joined = canonical(mode, lib.join(a, b))
                yield (mode, a, b), ('v' + joined,)
    yield ('w', 'C:/tmp', '//bad'), ('e2',)
    yield ('w', '//bad', 'D:/ok'), ('e2',)
    yield ('p', '/a', 'x' * 4097), ('e1',)
    yield ('p', 'a' * 4096, 'b' * 4096), ('v' + 'a' * 4096 + '/' + 'b' * 4096,)
    yield ('w', '//s/' + 'y' * 4092, 'x' * 4096), ('v\\\\s\\' + 'y' * 4092 + '\\' + 'x' * 4096,)


    yield ('w', 'logs', '../c:today'), ('v.\\c:today',)
    yield ('w', '', './d:test'), ('v.\\d:test',)
    yield ('w', 'dir/sub', '../../e:dir/file'), ('v.\\e:dir\\file',)


def resolutions():
    for args, (expected,) in joins():
        mode, base, text = args
        if expected.startswith('e'):
            yield args, (expected,)
            continue
        if mode == 'p':
            invalid = not base.startswith('/')
        else:
            drive, tail = ntpath.splitdrive(base)
            full = drive.startswith(('//', '\\\\')) or (drive and tail.startswith(('\\', '/')))
            other, rest = ntpath.splitdrive(text)
            relative_drive = other.endswith(':') and not rest.startswith(('\\', '/'))
            invalid = not full or (relative_drive and drive.lower() != other.lower())
        yield args, ('e5' if invalid else expected,)
