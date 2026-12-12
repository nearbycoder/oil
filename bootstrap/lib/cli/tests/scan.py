def events(check, command):
    cases = [
        (['mix'], '0 1 0'),
        (['mix', '-aba', '', '-', '--', '-a', '--'],
         '2 1 1|3 1 2|2 1 3|1 2 0 2 0|1 3 0 3 0|1 5 0 5 0|1 6 0 6 0|0 7 0'),
        (['stop', '-ab', 'file', '-p', '--'],
         '2 1 1|3 1 2|1 2 0 2 0|1 3 0 3 0|1 4 0 4 0|0 5 0'),
        (['mix', 'file', '-ap-x', '-p', '--', '-b'],
         '1 1 0 1 0|2 2 1|4 2 2 2 3|4 3 1 4 0|3 5 1|0 6 0'),
        (['mix', '-p', '', '-p=a', '-p', '-a', '--'],
         '4 1 1 2 0|4 3 1 3 2|4 4 1 5 0|0 7 0'),
        (['mix', '-abp'], '2 1 1|3 1 2|E7 1 3'),
        (['mix', '-ax'], '2 1 1|E6 1 2'),
        (['mix', '-a-p'], '2 1 1|E6 1 2'),
        (['mix', b'-\xff'], 'E6 1 1'),
        (['mix', '--all', '--prefix=a=b', '--prefix', '-x', '--prefix='],
         '2 1 2|4 2 2 2 9|4 3 2 4 0|4 5 2 5 9|0 6 0'),
        (['mix', '--prefix'], 'E7 1 2'),
        (['mix', '--all='], 'E8 1 5'),
        (['mix', '--all=false'], 'E8 1 5'),
        (['mix', '--al'], 'E6 1 2'),
        (['mix', '--ALL'], 'E6 1 2'),
        (['mix', '--=value'], 'E6 1 2'),
        (['mix', '---'], 'E6 1 2'),
        (['stop', '--all', 'x', '--prefix'], '2 1 2|1 2 0 2 0|1 3 0 3 0|0 4 0'),
    ]
    for args, expected in cases:
        check(command, args, (expected.replace('|', '\n') + '\n').encode())
    rows = ''.join(f'2 1 {i}\n' for i in range(1, 4097))
    check(command, ['mix', '-' + 'a' * 4097], (rows + 'E9 1 4097\n').encode())


def compare_getopt(command):
    """Compare the shared subset. Python allows shortened long names."""
    import getopt
    import os
    import random
    import subprocess

    options = ['--all', '-ab', '-ba', '-pabc', '--prefix=', '--prefix=a=b',
               '-abp', '--prefix', '-a', '-bp=1']
    operands = ['file', '', 'two words', '-', 'foo=bar']
    keys = {'-a': 2, '--all': 2, '-b': 3, '-p': 4, '--prefix': 4}
    os.environ.pop('POSIXLY_CORRECT', None)
    rng = random.Random(5)
    for mode, reference in [('mix', getopt.gnu_getopt), ('stop', getopt.getopt)]:
        words = []
        for _ in range(400):
            flag = rng.choice(options)
            words.append(flag)
            if flag in ('-abp', '--prefix'):
                words.append(rng.choice(operands + options + ['--']))
            if mode == 'mix' and rng.randrange(2):
                words.append(rng.choice(operands))
        words.extend(['file', '-b', '--', '--all', '--'])
        opts, rest = reference(words, 'abp:', ['all', 'prefix='])
        argv = [mode, *words]
        result = subprocess.run([*command, *argv], check=True, capture_output=True, timeout=15)
        observed, positional = [], []
        for line in result.stdout.splitlines():
            key, index, offset, *view = map(int, line.split())
            value = argv[view[0]][view[1]:] if view else ''
            if key == 1:
                positional.append(value)
            elif key != 0:
                observed.append((key, value))
        if observed != [(keys[name], value) for name, value in opts] or positional != rest or result.stderr:
            raise AssertionError(f'CLI differs from {reference.__name__}')


def rules(check, command):
    cases = [
        ([], 'E18 1 0 0 0 0 0 0'),
        (['in'], 'E18 4 1 0 1@0+0 0 0 0'),
        (['-voout'], 'E18 1 1 0 0 1 0 1@0+3'),
        (['in', '-q', '--output=out'], 'ok 0 3 0 1@0+0 0 1 1@2+9'),
        (['-vvo', '', 'a', 'b', '-oc'], 'ok 0 5 0 2@3+0 2 0 2@4+2'),
        (['--output=', '--', '-v', '--'], 'ok 0 4 0 2@3+0 0 0 1@0+9'),
        (['a', 'b', 'c'], 'E19 1 2 0 2@1+0 0 0 0'),
        (['-vvv'], 'E19 2 0 3 0 2 0 0'),
        (['-v', '--quiet'], 'E20 3 1 2 0 1 0 0'),
        (['-qv'], 'E20 2 0 2 0 0 1 0'),
        (['-oa', '--output', 'b', '-oc'], 'E19 4 3 1 0 0 0 2@2+0'),
        (['-v', '-o'], 'E7 4 1 1 0 1 0 0'),
        (['--quiet=1'], 'E8 3 0 7 0 0 0 0'),
        (['-vX'], 'E6 0 0 2 0 1 0 0'),
    ]
    for args, line in cases:
        check(command, args, (line + '\n').encode() * 2)
