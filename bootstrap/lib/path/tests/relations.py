"""Check lexical component semantics independently from Oil's byte comparison."""
import ntpath
from itertools import product

from normalize import canonical


def pairs():
    for mode, choices in [
        ('p', ['/', '/src', '/src-old/x', '/src/n', '/src/n/..', '/src/n2', '/src/n/x',
               '/foo/bar/', '//users', '//users/one', '/A', '/a', '/Ü', '/ü', '/./../', '/tmp/../x']),
        ('w', ['C:/', 'c:/', 'C:/src', 'c:/SRC/dir', 'C:/src-old', 'C:/src/a/../b', 'C:/SRC/c',
               'D:/other', 'C:/Ü', 'C:/ü', '//h/s', '//H/s/a', '//H/S/A/b', '//h/s2', '//host/s/x',
               '//HOST/S/X/./z/../', '//h/s/X', 'C:/dir/文', 'c:/dir/文字']),
    ]:
        for left, right in product(choices, repeat=2):
            yield mode, left, right


def split(mode, text):
    normalized = canonical(mode, text)
    if mode == 'p':
        root = '//' if normalized.startswith('//') else '/'
        rest = normalized[len(root):]
        sep = '/'
    else:
        volume, tail = ntpath.splitdrive(normalized)
        root = volume + '\\'
        rest = tail[1:]
        sep = '\\'
    return root, rest.split(sep) if rest else []


def key(mode, value):
    if mode == 'p':
        return value
    return ''.join(c.lower() if c.isascii() else c for c in value)


def reference(mode, left, right):
    root, first = split(mode, left)
    other, second = split(mode, right)
    if key(mode, root) != key(mode, other):
        return None
    n = 0
    for a, b in zip(first, second):
        if key(mode, a) != key(mode, b):
            break
        n += 1
    sep = '/' if mode == 'p' else '\\'
    common = root + sep.join(first[:n])
    return common, first[n:], second[n:]


def commons():
    for args in pairs():
        shared = reference(*args)
        yield args, ('v' + shared[0] if shared else 'e6',)
    for args in [('p', 'rel', '/a'), ('w', 'C:/a', 'C:'), ('w', '/root', '/root')]:
        yield args, ('e5',)
    yield ('w', '//host', 'c:/'), ('e2',)
    limit = '//s/' + 'x' * 4092
    yield ('w', limit, limit), ('v' + canonical('w', limit),)


def predicates():
    for args in pairs():
        shared = reference(*args)
        if shared is None:
            yield args, (0, 0)
        else:
            _, first, second = shared
            yield args, (int(not first and not second), int(not first))
    yield ('p', 'a', '/a'), ('e5', 'e5')
    yield ('w', '//host', 'c:/'), ('e2', 'e2')
    yield ('p', '/a', '/a/../z'), (0, 0)
    yield ('p', '/a', '/a/../a'), (1, 1)


def relatives():
    import posixpath
    for args in pairs():
        mode, left, right = args
        shared = reference(*args)
        if shared is None:
            yield args, ('e6',)
            continue
        _, first, second = shared
        sep = '/' if mode == 'p' else '\\'
        text = sep.join(['..'] * len(first) + second) or '.'
        if mode == 'p':
            assert posixpath.relpath(right, left) == text
        elif left.isascii() and right.isascii():
            assert ntpath.relpath(canonical(mode, right), canonical(mode, left)) == text
        yield args, ('v' + text,)
    yield ('w', 'C:/a', 'C:/a/x:foo'), ('v.\\x:foo',)
    yield ('p', 'relative', '/root'), ('e5',)
    yield ('w', 'C:/a', 'D:/a'), ('e6',)
    yield ('p', '/a' * 2048, '/' + 'b' * 4095), ('v' + '../' * 2048 + 'b' * 4095,)
