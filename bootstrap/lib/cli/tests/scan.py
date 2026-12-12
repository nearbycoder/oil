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
    ]
    for args, expected in cases:
        check(command, args, (expected.replace('|', '\n') + '\n').encode())
    rows = ''.join(f'2 1 {i}\n' for i in range(1, 4097))
    check(command, ['mix', '-' + 'a' * 4097], (rows + 'E9 1 4097\n').encode())
