"""Regenerate compact Oil tables from a local copy of the Unicode 18 UCD."""
from hashlib import sha256
from itertools import groupby
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
FILES = {
    'CaseFolding.txt': 'a004797658a457bec4dc11683e39f69249ea3b595b752dbea6721c4c9f587b0d',
    'auxiliary/GraphemeBreakTest.txt': 'b0cf047ee94485bbdc846de2b902f5f8a815f6b674f9d04223cddadd91c9df31',
    'auxiliary/GraphemeBreakProperty.txt': '0839dcb79e4ac639ecd538b1abf7c9d22e3f9dd265b7e182d33627aa4d75b45a',
    'DerivedCoreProperties.txt': '09c928886a178fcafd93c29e4bd59073a058e5a100b716d425cb563ab50f68c9',
    'emoji/emoji-data.txt': '80d00f8e616a0ef27fd6b8de3b758c06383b5d917e2977709578e68baf733bf1',
}
HEADER = """// Derived from Unicode 18.0.0. Copyright © 1991-2026 Unicode, Inc.
// See unicode/LICENSE.txt and unicode/generate.py. Do not edit by hand.
"""


def records(root, name):
    path = root / name
    data = path.read_bytes()
    if sha256(data).hexdigest() != FILES[name]:
        raise ValueError(f"Unexpected Unicode 18.0.0 checksum for {name}")
    for line in data.decode().splitlines():
        row = line.partition('#')[0].strip()
        if row:
            yield row


def properties(root, name):
    for row in records(root, name):
        span, *fields = map(str.strip, row.split(';'))
        indexes = span.split('..')
        yield range(int(indexes[0], 16), int(indexes[-1], 16) + 1), fields


def tree(pairs):
    """Make one balanced decision per bit of the transition index."""
    if len(pairs) == 1:
        return str(pairs[0][1])
    middle = len(pairs) // 2
    split = pairs[middle][0]
    left = tree(pairs[:middle])
    right = tree(pairs[middle:])
    row = f"if c<{split}{{{left}}}else{{{right}}}"
    return row + ("\n" if len(pairs) in (3, 4) else "")


def transitions(values):
    offset = 0
    for value, run in groupby(values):
        yield offset, value
        offset += sum(1 for _ in run)


def grapheme_data(root):
    classes = 'Other CR LF Control Extend ZWJ Regional_Indicator Prepend SpacingMark L V T LV LVT'.split()
    props = bytearray(0x110000)
    for span, (kind,) in properties(root, 'auxiliary/GraphemeBreakProperty.txt'):
        for cp in span:
            props[cp] = classes.index(kind)
    for span, fields in properties(root, 'DerivedCoreProperties.txt'):
        if fields[0] == 'InCB':
            for cp in span:
                props[cp] |= {'Consonant': 32, 'Linker': 64, 'Extend': 96}[fields[1]]
    for span, (kind,) in properties(root, 'emoji/emoji-data.txt'):
        if kind == 'Extended_Pictographic':
            for cp in span:
                props[cp] |= 16
    (HERE / 'grapheme.sha256').write_text(sha256(props).hexdigest() + '\n')
    # Keep the algorithmic Hangul syllable range out of the tree.
    for cp in range(0xac00, 0xd7a4):
        assert props[cp] == (12 if (cp - 0xac00) % 28 == 0 else 13)
        props[cp] = 0
    source = HEADER + '// Low four bits in order: ' + ' '.join(classes) + '\n'
    source += '''// Bit 4 marks Extended_Pictographic. Bits 5..6 encode InCB
// as None (0), Consonant (1), Linker (2) or Extend (3).
fn utf8_grapheme_class(c: u64) -> u64 {
  if c >= 44032 && c < 55204 {
    if wrap_sub(c, 44032) % 28 == 0 { 12 } else { 13 }
  } else {
    '''
    source += tree(list(transitions(props))) + '\n  }\n}\n'
    (HERE / 'grapheme_data.oil').write_text(source)


def grapheme_examples(root):
    rows = []
    for row in records(root, 'auxiliary/GraphemeBreakTest.txt'):
        # Preserve order, replacing the annotated code points with each
        # expected cluster's actual UTF-8 bytes shown in hexadecimal.
        groups = []
        for piece in row.strip('÷ ').split('÷'):
            text = ''.join(chr(int(cp, 16)) for cp in piece.split('×'))
            groups.append(text.encode().hex())
        rows.append(' '.join(groups))
    (HERE / 'grapheme.hex').write_text('\n'.join(rows) + '\n')


def folds(root):
    maps = {'C': {}, 'S': {}, 'F': {}, 'T': {}}
    for row in records(root, 'CaseFolding.txt'):
        source, status, dest, _ = map(str.strip, row.split(';'))
        maps[status][int(source, 16)] = [int(cp, 16) for cp in dest.split()]
    return maps


def simple_folding(root):
    mapping = folds(root)
    pairs = mapping['C'] | mapping['S']
    data = bytearray()
    for cp in range(0x110000):
        data.extend(pairs.get(cp, [cp])[0].to_bytes(3, 'little'))
    (HERE / 'fold.sha256').write_text(sha256(data).hexdigest() + '\n')
    # Group runs with the same signed delta, including alternating pairs.
    points = sorted((key, value[0] - key) for key, value in pairs.items())
    changes = [(0, 'c')]
    i = 0
    while i < len(points):
        first, delta = points[i]
        step = points[i+1][0] - first if i + 1 < len(points) else 0
        j = i + 1
        if step in (1, 2):
            while j < len(points) and points[j] == (first + (j-i)*step, delta):
                j += 1
        action = f"wrap_add(c,{delta})" if delta >= 0 else f"wrap_sub(c,{-delta})"
        if j == i + 1:
            action = str(first + delta)
        elif step == 2:
            action = f"if (c&1)=={first & 1}{{{action}}}else{{c}}"
        if changes[-1][0] == first:
            changes.pop()
        changes.extend([(first, action), (points[j-1][0] + 1, 'c')])
        i = j
    source = HEADER + '// Default simple case fold, statuses C and S. Unmapped values are unchanged.\n'
    source += 'export fn utf8_simple_fold(c: u64) -> u64 {\n' + tree(changes) + '\n}\n'
    (HERE / 'fold_data.oil').write_text(source)


if __name__ == '__main__':
    grapheme_data(Path(sys.argv[1]))
    grapheme_examples(Path(sys.argv[1]))
    simple_folding(Path(sys.argv[1]))
