"""Regenerate compact Oil tables from a local copy of the Unicode 18 UCD."""
from hashlib import sha256
from itertools import groupby
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
FILES = {
    'PropertyAliases.txt': '83b8df695f9da543dba02b0be2b8bd72f0b52836ad264be113c6d285021ef025',
    'ScriptExtensions.txt': '5c9d34a922f687726f2a8bcf57d49f905987e51f1b21b58c95a00fbe255cec23',
    'PropertyValueAliases.txt': '06c4c8eaf7b0bf34abe73b113da1215bd784ac254d4c223600b90267caa4bbbd',
    'Scripts.txt': '0071fd81b6aeae25f6e8bce8efec3066a6476a91b49bdb2f52dc76e817862a6a',
    'extracted/DerivedGeneralCategory.txt': 'd6b151d2d40ee9b1876d26f417980f45ffae47b6055ccf7203cb31f07a030f94',
    'PropList.txt': 'f438f532e8737bb8a2702126cdf9c4af5e357c58c7acf9d9eb2fc7c1a1d955d6',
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
    source += """// Bit 4 marks Extended_Pictographic. Bits 5..6 encode InCB
// as None (0), Consonant (1), Linker (2) or Extend (3).
"""
    source += packed_table('utf8_grapheme_slot', props)
    source += """
fn utf8_grapheme_class(c: u64) -> u64 {
  if c >= 44032 && c < 55204 {
    if wrap_sub(c, 44032) % 28 == 0 { 12 } else { 13 }
  } else { utf8_grapheme_slot(c) }
}
"""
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


def alternating(values):
    # Collapse alternating upper/lower ranges into parity conditions.
    i = 0
    while i < len(values):
        if i + 4 < len(values) and values[i] != values[i+1] and values[i:i+3] == values[i+2:i+5]:
            j = i + 5
            while j < len(values) and values[j] == values[j-2]:
                j += 1
            yield i, f"if (c&1)=={i & 1}{{{values[i]}}}else{{{values[i+1]}}}"
        else:
            j = i + 1
            while j < len(values) and values[j] == values[i]:
                j += 1
            yield i, values[i]
        i = j


def packed_runs(values):
    """Pack up to four (start,value) transitions per 256-codepoint page.

    The tree supplies the first start and the low nine bits hold its
    value. Each further transition takes eight bits of offset and nine
    of value. Zero offset marks an unused slot. Alternating ranges stay
    as parity expressions. Keep large uniform runs as a single leaf.
    """
    assert len(values) == 0x110000 and max(values) < 512
    previous = None
    for base in range(0, len(values), 256):
        page = list(alternating(values[base:base + 256]))
        i = 0
        while i < len(page):
            start, word = page[i]
            i += 1
            if isinstance(word, int):
                for j in range(3):
                    if i == len(page) or not isinstance(page[i][1], int):
                        break
                    offset, value = page[i]
                    word |= (offset | (value << 8)) << (9 + 17 * j)
                    i += 1
            # Adjacent multi-transition pages may also share the same
            # descriptor because all offsets refer to the current page.
            if word != previous:
                yield base + start, word
                previous = word


def packed_table(name, values):
    # Keep the heavily used ASCII branch shallow and unpack non-ASCII
    # properties without variable shifts, pointers or mutable storage.
    data = tree(list(packed_runs(values)))
    ascii_data = tree(list(transitions(values[:128])))
    return f'''// A leaf holds either a single value or four successive values
// indexed by the low byte of the code point. See packed_runs.
fn {name}(c: u64) -> u64 {{
  if c < 128 {{
    {ascii_data}
  }} else {{
    let word = {data};
    if word < 512 {{ word }} else {{
      let p = c & 255;
      let third = (word / 67108864) & 255;
      if third != 0 && p >= third {{
        let fourth = (word / 8796093022208) & 255;
        if fourth != 0 && p >= fourth {{ word / 2251799813685248 }}
        else {{ (word / 17179869184) & 511 }}
      }} else {{
        if p >= ((word / 512) & 255) {{ (word / 131072) & 511 }}
        else {{ word & 511 }}
      }}
    }}
  }}
}}
'''


def aliases(root, kind):
    result = {}
    for line in records(root, 'PropertyValueAliases.txt'):
        property_name, short, *others = map(str.strip, line.split(';'))
        if property_name == kind:
            result[short] = [short, *others]
    return result


def alias_source(name, codes):
    # Store one canonical spelling per distinct loose alias, then verify
    # the full spelling after a short hash dispatch to reject collisions.
    cases = {}
    for code, names in codes.items():
        for spelling in names:
            alias = spelling.replace('_', '').lower()
            assert alias.isascii() and alias.isalpha()
            key = 0
            for ch in alias:
                key = (key * 37 + ord(ch)) & 65535
            value = f'utf8_alias_accept(name,"{alias}",{code})'
            assert cases.setdefault(key, value) == value
    source = f'''// Compile after alias.oil. Unknown or oversized names return zero.
export fn utf8_{name}_id(name: bytes) -> u64 {{
  let c = utf8_alias_hash(name);
  '''
    source += tree(sorted(cases.items())) + '\n}\n'
    return source


def alias_file(name, groups):
    codes = {int.from_bytes(short.encode('ascii'), 'big'): names for short, names in groups.items()}
    fixture = [' '.join(names) for names in groups.values()]
    source = HEADER + alias_source(name, codes)
    (HERE / f'{name}_names.oil').write_text(source)
    (HERE / f'{name}.aliases').write_text('\n'.join(fixture) + '\n')


def general_categories(root):
    labels = sorted({category for _, (category,) in properties(root, 'extracted/DerivedGeneralCategory.txt')})
    assert len(labels) == 30 and all(len(label) == 2 for label in labels)
    codes = [int.from_bytes(label.encode('ascii'), 'big') for label in labels]
    slots = bytearray([255]) * 0x110000
    for span, (category,) in properties(root, 'extracted/DerivedGeneralCategory.txt'):
        key = labels.index(category)
        for cp in span:
            assert slots[cp] == 255
            slots[cp] = key
    assert max(slots) < len(codes)
    digest = sha256()
    for key in slots:
        digest.update(labels[key].encode('ascii'))
    (HERE / 'category.sha256').write_text(digest.hexdigest() + '\n')
    source = HEADER + packed_table('utf8_category_slot', slots)
    source += '''
// The two ASCII letters of the short General_Category name, high byte
// first. The surrogate range has category Cs. Outside Unicode return 0.
export fn utf8_general_category(code: u64) -> u64 {
  if code > 1114111 { 0 } else {
    let c = utf8_category_slot(code);
    '''
    source += tree(list(enumerate(codes))) + '\n  }\n}\n'
    source += '''
// LC is Cased_Letter (Lu, Ll and Lt). A single ASCII letter selects
// the entire major category. All other tags require an exact match.
export fn utf8_category_matches(c: u64, tag: u64) -> bool {
    let actual = utf8_general_category(c);
    actual != 0 && (actual == tag || actual / 256 == tag
        || (tag == 19523 && (actual == 19573 || actual == 19564 || actual == 19572)))
}
'''
    (HERE / 'category.oil').write_text(source)
    alias_file('category', aliases(root, 'gc'))


def script_data(root):
    groups = aliases(root, 'sc')
    tags = sorted(groups)
    names = {groups[key][1]: i for i, key in enumerate(tags)}
    slots = bytearray([names['Unknown']]) * 0x110000
    for span, (value,) in properties(root, 'Scripts.txt'):
        for cp in span:
            slots[cp] = names[value]
    digest = sha256()
    codes = [int.from_bytes(tag.encode('ascii'), 'big') for tag in tags]
    for key in slots:
        digest.update(tags[key].encode('ascii'))
    (HERE / 'script.sha256').write_text(digest.hexdigest() + '\n')
    source = HEADER + packed_table('utf8_script_slot', slots)
    source += '''
fn utf8_script_tag(c: u64) -> u64 {
  '''
    source += tree(list(enumerate(codes))) + '\n}\n'
    source += '''
// Return the four ASCII letters of the short Script name, high byte
// first. Missing assignments have Script=Unknown (Zzzz).
export fn utf8_script(c: u64) -> u64 {
    if c > 1114111 { 0 } else { utf8_script_tag(utf8_script_slot(c)) }
}

export fn utf8_script_matches(c: u64, tag: u64) -> bool {
    tag != 0 && utf8_script(c) == tag
}
'''
    (HERE / 'script.oil').write_text(source)
    alias_file('script', groups)


def script_extensions(root):
    tags = sorted(aliases(root, 'sc'))
    groups = [()]
    slots = bytearray(0x110000)
    for span, (value,) in properties(root, 'ScriptExtensions.txt'):
        members = tuple(value.split())
        assert set(members).issubset(tags)
        if members not in groups:
            groups.append(members)
        for cp in span:
            assert slots[cp] == 0
            slots[cp] = groups.index(members)
    # A marker per code point, then one membership byte per script for
    # every explicitly listed code point, in scalar and short-name order.
    digest = sha256(bytes(bool(n) for n in slots))
    for n in slots:
        if n:
            digest.update(bytes(tag in groups[n] for tag in tags))
    (HERE / 'extensions.sha256').write_text(digest.hexdigest() + '\n')
    source = HEADER + packed_table('utf8_extension_slot', slots)
    expressions = []
    for n, members in enumerate(groups[1:], 1):
        codes = [int.from_bytes(tag.encode('ascii'), 'big') for tag in members]
        expressions.append((n, '||'.join(f'tag=={code}' for code in codes)))
    source += '''
fn utf8_extension_member(c: u64, tag: u64) -> bool {
  '''
    source += tree(expressions) + '\n}\n'
    source += '''
// Explicit Script_Extensions sets replace the Script property. They
// can omit the character's default script, including Common or Inherited.
export fn utf8_script_extension_matches(c: u64, tag: u64) -> bool {
    if c > 1114111 || tag == 0 { false } else {
        let group = utf8_extension_slot(c);
        if group == 0 { utf8_script_matches(c, tag) }
        else { utf8_extension_member(group, tag) }
    }
}
'''
    (HERE / 'extensions.oil').write_text(source)


TECHNICAL = [
    ('DerivedCoreProperties.txt', 'XID_Start', 'xid_start'),
    ('DerivedCoreProperties.txt', 'XID_Continue', 'xid_continue'),
    ('DerivedCoreProperties.txt', 'Default_Ignorable_Code_Point', 'default_ignorable'),
    ('DerivedCoreProperties.txt', 'Math', 'math'),
    ('PropList.txt', 'Pattern_Syntax', 'pattern_syntax'),
    ('PropList.txt', 'Pattern_White_Space', 'pattern_whitespace'),
    ('PropList.txt', 'Join_Control', 'join_control'),
    ('emoji/emoji-data.txt', 'Emoji', 'emoji'),
    ('emoji/emoji-data.txt', 'Extended_Pictographic', 'extended_pictographic'),
]


def technical_properties(root):
    props = [0] * 0x110000
    for filename in sorted({entry[0] for entry in TECHNICAL}):
        selected = {field: 1 << index
                    for index, (path, field, _) in enumerate(TECHNICAL) if path == filename}
        for span, fields in properties(root, filename):
            if fields[0] in selected:
                for cp in span:
                    props[cp] |= selected[fields[0]]
    digest = sha256()
    for mask in props:
        digest.update(mask.to_bytes(2, 'little'))
    (HERE / 'technical.sha256').write_text(digest.hexdigest() + '\n')
    source = HEADER + packed_table('utf8_technical_mask', props)
    for bit, (_, field, name) in enumerate(TECHNICAL):
        source += f'\n// {field}\nexport fn utf8_is_{name}(c: u64) -> bool {{\n'
        source += f'    (utf8_technical_mask(c) & {1 << bit}) != 0\n}}\n'
    (HERE / 'technical.oil').write_text(source)


def query_names(root):
    flags = [('Alphabetic', 'alphabetic'), ('Uppercase', 'uppercase'), ('Lowercase', 'lowercase'),
             ('White_Space', 'whitespace')] + [(field, name) for _, field, name in TECHNICAL]
    properties = ['General_Category', 'Script', 'Script_Extensions'] + [field for field, _ in flags]
    groups = {}
    for line in records(root, 'PropertyAliases.txt'):
        names = [term.strip() for term in line.split(';')]
        if names[1] in properties:
            groups[properties.index(names[1]) + 1] = names
    assert len(groups) == len(properties)
    values = aliases(root, 'Alpha')
    source = HEADER + alias_source('property_kind', groups)
    source += alias_source('truth', {1: values['Y'], 2: values['N']})
    source += '''
fn utf8_property_flag(code: u64, c: u64) -> bool {
  '''
    expressions = [(i, f'utf8_is_{fn}(code)') for i, (_, fn) in enumerate(flags, 4)]
    source += tree(expressions) + '\n}\n'
    source += f'''
fn utf8_property_binary(kind: u64) -> bool {{
    kind >= 4 && kind <= {len(groups)}
}}
'''
    (HERE / 'query_names.oil').write_text(source)


def classification(root):
    props = [0] * 0x110000
    for span, (category,) in properties(root, 'extracted/DerivedGeneralCategory.txt'):
        mask = 1 if category.startswith('L') else 0
        if category == 'Nd':
            mask |= 4
        if category.startswith('M'):
            mask |= 256
        if category.startswith('M') or category in ('Nd', 'Pc'):
            mask |= 32
        for cp in span:
            props[cp] |= mask
    for filename, bits in (
        ('Scripts.txt', {'Greek': 2}),
        ('PropList.txt', {'White_Space': 8, 'Join_Control': 32}),
        ('DerivedCoreProperties.txt', {'Uppercase': 16, 'Lowercase': 64, 'Alphabetic': 128 | 32})
    ):
        for span, fields in properties(root, filename):
            if fields[0] in bits:
                for cp in span:
                    props[cp] |= bits[fields[0]]
    digest = sha256()
    for mask in props:
        digest.update(mask.to_bytes(2, 'little'))
    (HERE / 'classify.sha256').write_text(digest.hexdigest() + '\n')
    source = HEADER + '// Categories L, M and Nd, Script=Greek and the Unicode regex word set.\n'
    source += packed_table('utf8_class_mask', props)
    names = 'letter greek decimal whitespace uppercase word lowercase alphabetic mark'.split()
    for bit, name in enumerate(names):
        source += f'\nexport fn utf8_is_{name}(c: u64) -> bool {{\n    (utf8_class_mask(c) & {1 << bit}) != 0\n}}\n'
    (HERE / 'classify.oil').write_text(source)


def full_folding(root):
    mapping = folds(root)
    pairs = mapping['C'] | mapping['F']
    digest = sha256()
    for cp in range(0x110000):
        seq = [] if 0xd800 <= cp <= 0xdfff else pairs.get(cp, [cp])
        packed = sum(c << (21 * i) for i, c in enumerate(seq))
        digest.update(packed.to_bytes(8, 'little'))
    (HERE / 'full.sha256').write_text(digest.hexdigest() + '\n')
    values = [0] * 0x110000
    for cp, seq in mapping['F'].items():
        assert 2 <= len(seq) <= 3 and min(seq) > 0
        values[cp] = sum(c << (21 * i) for i, c in enumerate(seq))
    source = HEADER + '// Full fold expansions in groups of 21 bits, first scalar in the low bits.\n'
    source += 'fn utf8_expansion(c: u64) -> u64 {\n' + tree(list(transitions(values))) + '\n}\n'
    (HERE / 'full_data.oil').write_text(source)


if __name__ == '__main__':
    grapheme_data(Path(sys.argv[1]))
    grapheme_examples(Path(sys.argv[1]))
    simple_folding(Path(sys.argv[1]))
    classification(Path(sys.argv[1]))
    technical_properties(Path(sys.argv[1]))
    general_categories(Path(sys.argv[1]))
    script_data(Path(sys.argv[1]))
    script_extensions(Path(sys.argv[1]))
    query_names(Path(sys.argv[1]))
    full_folding(Path(sys.argv[1]))
