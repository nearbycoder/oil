"""Exercise osyntax and check the lowerer's output with a Linux Oil compiler."""
import argparse
import hashlib
import json
import platform
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TARGET = {'x86_64': 'linux-x64', 'aarch64': 'linux-arm64'}[platform.machine()]
CHECK = ['check', '--json', '--all', '--checked']


def run(*command, code=0):
    result = subprocess.run(command, capture_output=True, timeout=10)
    assert result.returncode == code, (command, result.returncode, result.stdout, result.stderr)
    return result


def verify(oil, work):
    def lower(name, text, error=None):
        src = work / (name + '.osyntax')
        src.write_bytes(text if isinstance(text, bytes) else text.encode())
        output = run(HERE / 'osyntax', src, code=2 if error else 0)
        if error:
            assert not output.stdout and error.encode() in output.stderr, (name, output)
            assert b'Traceback' not in output.stderr, output.stderr
            return
        assert not output.stderr, output.stderr
        generated = work / (name + '.oil')
        generated.write_bytes(output.stdout)
        assert run(HERE / 'osyntax', generated).stdout == output.stdout, name
        return generated

    def execute(name, source, expected):
        generated = lower(name, source)
        report = json.loads(run(oil, *CHECK, generated).stdout)
        assert report['ok'] and not report['diagnostics'], report
        binary = work / name
        run(oil, 'build', '--checked', generated, '-o', binary, '--target', TARGET)
        output = run(binary)
        assert not output.stderr and output.stdout == expected.encode(), (name, output)

    for name, source in [
        ('native', b'// for x in xs { print(f"{x}") }\r\n'
         b'fn main() -> unit needs { stdout } {\r\n'
         b'    for i in range(2) { print("for x in xs { {{ }} }") }\r\n}\r\n'),
        ('compiler', (HERE.parents[1] / 'oil.oil').read_bytes()),
    ]:
        assert lower(name, source).read_bytes() == source

    execute('manifest', (HERE / 'manifest.oil').read_bytes(),
            'West #0 has 12 riders\nWest #1 has no report\nWest #2 has 0 riders\n'
            '[87][69]\noffset 0 = 42\noffset 1 = 0\n')

    execute('fields', r'''
fn trace(n: u64) -> u64 needs { stdout } { write(n); n }
fn main() -> unit needs { stdout } {
    let __osyntax_1 = "Ada";
    let good = true;
    print(f"{{{__osyntax_1}}} {if good { "yes" } else { "no" }} {"}"}");
    print(f"{-9223372036854775808} {18446744073709551615}");
    write(f"\\ \" \r\n\t {{}} é");
    print(f"");
    print(f"sequence {trace(7)}{trace(8)}");
    for i in range(1) { print(f"{i}") }
}
''', '{Ada} yes }\n-9223372036854775808 18446744073709551615\n'
     '\\ " \r\n\t {} é\n78sequence 78\n0\n')

    execute('loops', '''
fn items() -> [u64; 8] needs { stdout } { print("once"); [0,1,2,3,4,5,6,7] }
fn city() -> bytes needs { stdout } { print("city"); "é" }
fn show(borrow data: slice) -> unit needs { native, stdout } {
    for offset, b in slice(data) { print(f"{offset}={b}") }
}
fn main() -> unit needs { native, stdout } {
    for index, item in items() {
        if item == 3 { continue };
        write(f"[{index},{item}]")
    };
    print("");
    for outer in [7,8] {
        for item in [1,2] {
            if item == 2 { break };
            write(f"{outer}{item}")
        }
    };
    let item = 42;
    print(item);
    for b in bytes(city()) { print(b) };
    for b in "" { print("unexpected") };
    for i, b in "OK" { print(f"{i}={b}") };
    let n = packed_set(1, 255);
    show(packed_slice(0,2));
    let after = packed_set(1, 7);
    print(after)
}
''', 'once\n[0,0][1,1][2,2][4,4][5,5][6,6][7,7]\n718142\ncity\n195\n169\n'
     '0=79\n1=75\n0=0\n1=255\n7\n')

    execute('values', '''
fn step(n: u64) -> u64 needs { stdout } { write(n); n }
fn bad() -> result { err(39) }
fn early() -> result<bytes,u64> needs { native, stdout } {
    format(100, 8, f"prefix{try bad()}")
}
fn nested() -> result<bytes,u64> needs { native, stdout } {
    format(100, 9, f"[{try format(100, 8, f"ticket{7}")}]")
}
fn show(reply: result<bytes,u64>) -> unit needs { stdout } {
    match reply { ok(s) { print(s) } err(e) { print(f"error {e}") } }
}
fn main() -> unit needs { native, stdout } {
    let first = format(step(1), step(3), f"{step(8)}xy");
    show(format(1, 3, f"new"));
    show(first);
    show(format(1, 2, f"over"));
    print(cell(1));
    show(format(4194304, 1, f"x"));
    show(format(4194304, 0, f""));
    show(early());
    show(nested());
    match capture_begin(10, 8) {
        ok(begin) {
            let attempt = format(0, 4, f"busy");
            write(f"ok{2}");
            match capture_end() {
                ok(n) { print(bytes_from_cells(10,n)) }
                err(e) { print(e) }
            };
            show(attempt)
        }
        err(e) { print(e) }
    }
}
''', '138new\n8xy\nerror 27\n110\nerror 22\n\nerror 39\n[ticket7]\nok2\nerror 16\n')

    execute('arena', '''
fn main() -> unit needs { native, stdout } {
    for i in range(4194304) { let stored = put_cell(i, 65); };
    let first = bytes_from_cells(0, 4194304);
    let second = bytes_from_cells(0, 4194302);
    match format(0, 4, f"busy") {
        ok(text) { print(text) }
        err(code) { print(code) }
    }
}
''', '28\n')

    for i, (syntax, expected) in enumerate([
        ('print(f"{}")', 'expected an interpolation expression'),
        ('write(f"{n; 5}")', 'single interpolation expression'),
        ('print(f"{n:02}")', 'format specifiers are unsupported'),
        ('print(f"{try load()}")', 'only in format'),
        ('write(f"bad }")', 'literal closing brace'),
        ('write(f"no closing quote', 'unclosed interpolated string'),
        ('print(f"{x', 'unclosed interpolation'),
        (r'print(f"\x")', 'invalid string escape'),
        ('let s = f"{x}";', 'requires print, write or format'),
        ('format(0, f"{n}")', 'format(start, capacity'),
        ('print(f"{n}", x)', 'requires print, write or format'),
        ('for i, i in xs {}', 'duplicate loop binding'),
        ('for i, x in range(3) {}', 'range takes one loop binding'),
        ('for x in bytes() {}', 'expected collection argument'),
        ('for x in xs;', 'expected a loop body'),
        ('for x in xs {} fn array_get(a: [u64; 2], i: u64) -> result { ok(0) }',
         'unshadowed array_get'),
        ('fn emit(write: fn(bytes) -> unit) -> unit { print(f"ok {1}") }',
         'unshadowed write'),
    ]):
        lower('reject' + str(i), syntax, expected)

    for i, (body, diagnostic) in enumerate([
        ('print(f"{true}")', 'expected bytes or u64 or i64'),
        ('for b in slice(packed_slice(0,1)) { let v = packed_set(0,b); }', 'borrowed slice'),
        ('for x in [1] { print(x) }; print(x)', 'unknown'),
        ('for x in 5 { print(x) }', 'array'),
        ('format(0, 3, f"ok");', 'result'),
    ]):
        src = lower('invalid' + str(i), 'fn main() -> unit needs { native, stdout } { ' + body + ' }')
        report = json.loads(run(oil, *CHECK, src, code=2).stdout)
        assert not report['ok'] and diagnostic in report['diagnostics'][0]['message'], report

    src = lower('effects', 'fn main() -> unit { print(f"count {123}") }')
    report = json.loads(run(oil, *CHECK, src, code=2).stdout)
    assert not report['ok'] and report['diagnostics'][0]['code'] == 'effect', report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--oil', type=Path, default=HERE.parents[1] / 'seeds' / ('oil-' + TARGET))
    oil = parser.parse_args().oil.resolve()
    print(oil, hashlib.sha256(oil.read_bytes()).hexdigest(), TARGET, *CHECK, 'build --checked')
    with tempfile.TemporaryDirectory() as path:
        verify(oil, Path(path))
    print('osyntax checks passed')


if __name__ == '__main__':
    main()
