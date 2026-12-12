"""Lexical path contracts. No filesystem calls or host path abstractions."""
MAX = 2**64 - 1


def separators():
    for mode in ('p', 'w'):
        for code in (*range(256), 256, 303, MAX):
            valid = code == 47 or (mode == 'w' and code == 92)
            yield (mode, '', code), (92 if mode == 'w' else 47, int(valid))


def layouts():
    for mode in ('p', 'w'):
        for text in ('', '.', '..', 'x', 'ä/文', 'a/b', r'a\b', 'a' * 4096):
            yield (mode, text, ''), (0, 0, 0, 0)
        yield (mode, 'x' * 4097, ''), ('e1',) * 4
    for n in range(1, 7):
        for part in ('', 'data', 'etc/bin', '../file'):
            yield ('p', '/' * n + part, ''), (2 if n == 2 else 1, 0, 1, 1)
    for text in (r'\abc', 'C:', 'E:/x', '9:a'):
        yield ('p', text, ''), (0, 0, 0, 0)
    for sep in ('/', '\\'):
        for tail in ('', 'folder', 'folder/sub'):
            yield ('w', sep + tail, ''), (4, 0, 1, 0)
            for drive in ('a:', 'C:', 'D:', 'z:'):
                yield ('w', drive + sep + tail, ''), (5, 2, 1, 1)
                yield ('w', drive + tail, ''), (3, 2, 0, 0)
    for text in ('1:foo', '!:x', '?:/abc', '::', '//host'):
        yield ('w', text, ''), ('e2',) * 4

    for prefix in ('//', '\\\\', '/\\', '\\/'):
        for middle in ('/', '\\'):
            for server, share in [('host', 'data'), ('h', 's'), ('ä', '東京'), ('srv-2', 'c$')]:
                volume = prefix + server + middle + share
                for tail in ('', '/', '\\a/b', '/..', '/more/dirs/'):
                    yield ('w', volume + tail, ''), (6, len(volume.encode()), 1, 1)
        for invalid in ('', 'host', 'host/', 'host//share', '/server/share',
                        '?/C:/dir', './pipe/name', '../share', 'host/./q', 'host/..'):
            yield ('w', prefix + invalid, ''), ('e2',) * 4

def anchors():
    for (mode, text, _), (kind, size, rooted, _) in layouts():
        if isinstance(kind, str):
            end = kind
        elif kind == 2:
            end = 2
        else:
            end = size + int(rooted and size < len(text.encode()))
        yield (mode, text, ''), (end,)


def leaf_samples():
    for mode, prefix, separator in (
        ('p', '', '/'), ('p', '/', '/'), ('p', '//', '/'),
        ('w', '', '\\'), ('w', 'C:', '\\'), ('w', 'e:/', '/'),
        ('w', '\\', '\\'), ('w', '//遠端/share\\', '/')
    ):
        for item in ('one', 'foo.txt', 'résumé.pdf', 'あ', 'archive.tar.gz',
                     '.git', '.', '..', '...', '.a.b', '..cc', 'name.', 'a b', 'foo..so'):
            for folder in ('', 'parent' + separator, 'one/../two' + separator * 2):
                for end in ('', separator * 2):
                    source = prefix + folder + item + end
                    parent = prefix + folder.rstrip('/\\')
                    yield mode, source, item, parent
    for mode, root in [('p', ''), ('p', '/'), ('p', '//'), ('w', 'C:'), ('w', '\\'),
                       ('w', 'C:/'), ('w', '//h/s'), ('w', '//h/s/')]:
        yield mode, root, '', root
    yield 'p', '////', '', '/'
    yield 'p', r'proj\file', r'proj\file', ''
    yield 'w', r'proj\file', 'file', 'proj'


def leaves():
    for mode, source, item, parent in leaf_samples():
        yield (mode, source, ''), ('v' + item, 'v' + parent)
    yield ('w', '//host', ''), ('e2', 'e2')
    yield ('p', 'a' * 4097, ''), ('e1', 'e1')


def extensions():
    import posixpath
    for mode, source, item, _ in leaf_samples():
        stem, ext = posixpath.splitext(item)
        yield (mode, source, ''), ('v' + stem, 'v' + ext)
    for item in ('.a.', '...x.a', '...a.', '.gitignore', '0.0.0', '🍉.水果', 'a...b', '...'):
        stem, ext = posixpath.splitext(item)
        yield ('p', 'dir.v1/' + item, ''), ('v' + stem, 'v' + ext)
    yield ('w', '//host', ''), ('e2', 'e2')


def indices():
    anchors = [('p', ''), ('p', '/'), ('p', '//'), ('w', 'c:'),
               ('w', 'c:\\'), ('w', '\\'), ('w', '//s/π/')]
    for mode, prefix in anchors:
        for raw in ('', '.', '..', 'file', 'one/two/', '文/子/../x', r'one\two///a/./b',
                    'a b///.///b.h', 'x/y//z/../../../'):
            text = prefix + raw
            data = text.encode()
            pos = len(prefix.encode())
            spans = []
            separators = b'/\\' if mode == 'w' else b'/'
            while pos < len(data):
                end = pos
                while end < len(data) and data[end] not in separators:
                    end += 1
                if end > pos:
                    spans.append(pos * 8192 + end)
                pos = end + 1
            for cap in sorted({len(spans), 2048}):
                yield (mode, text, cap), (len(spans), *spans)
            if spans:
                yield (mode, text, len(spans) - 1), ('e4',)
    yield ('p', 'x', 2049), ('e4',)
    yield ('w', '//bad', 1), ('e2',)
    yield ('p', 'a/' * 2048, 2048), (2048, *(i * 8192 + i + 1 for i in range(0, 4096, 2)))


def replacements():
    import posixpath
    for mode, source, item, _ in leaf_samples():
        if not item or item in ('.', '..') or not source.endswith(item):
            yield (mode, source, '.out'), ('e7',)
            continue
        stem, _ = posixpath.splitext(item)
        for suffix in ('', '.', '.o', '.tar.gz', '.文'):
            result = source[:-len(item)] + stem + suffix
            yield (mode, source, suffix), ('v' + result,)
    for bad in ('txt', '/dir', '.a/b', './..', '.x\\sub'):
        yield ('w', 'file.txt', bad), ('e7',)
    yield ('p', 'test', '.x\\sub'), ('vtest.x\\sub',)
    yield ('p', 'test.ext', '.' * 4097), ('e1',)
    yield ('w', '//host', '.log'), ('e2',)
    yield ('p', 'a' * 4096, '.' * 4096), ('v' + 'a' * 4096 + '.' * 4096,)
