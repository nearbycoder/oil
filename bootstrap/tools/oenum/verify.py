"""End-to-end checks of oenum and the native Linux compiler."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
TOOL = HERE / 'oenum'
TARGET, OIL = sys.argv[1:]


def run(*args, status=0):
    command = subprocess.run(args, capture_output=True, timeout=15)
    assert command.returncode == status, (args, command)
    return command


def native(directory, paths, expected=None, error=None):
    result = run(OIL, 'check', '--json', '--all', '--checked', *paths, status=2 if error else 0)
    report = json.loads(result.stdout)
    if error:
        assert not report['ok'] and report['diagnostics'][0]['message'] == error, report
        return
    assert report['ok'], report
    binary = directory / 'app'
    run(OIL, 'build', '--checked', *paths, '-o', binary, '--target', TARGET)
    result = run(binary)
    assert result.stdout == expected and not result.stderr, result


def example(root):
    source = HERE / 'example.oil'
    lowered = run(TOOL, source).stdout
    assert lowered == run(TOOL, source).stdout
    assert lowered.count(b'enum Oenum_') == 2
    assert b'enum Oenum_7_Reading_3_u64 { Value(u64), Fault(bytes), Missing(bool) }' in lowered
    output = root / 'example.oil'
    output.write_bytes(lowered)
    assert run(TOOL, output).stdout == lowered
    native(root, [output], b'42\noffline\nno data\nready\n')
    source = root / 'ordinary.oil'
    source.write_bytes(b'// enum F<T> { V(T) }\r\nfn main() -> unit { let s = "enum F<T> { V(T) }"; }')
    assert run(TOOL, source).stdout == source.read_bytes()


def multiple(root):
    # File-local helpers share a name, but their return types differ.
    files = {
        'types.oil': '''record Point(x: u64, y: u64);
enum Either<A, B> { Left(A), Right(B), Empty }
enum Reading<T> { Value(T) }
''',
        'first.oil': '''private fn local() -> Reading<bytes> { Reading.Value("first") }
fn first() -> unit needs { stdout } {
    match local() { Reading.Value(text) { print(text) } }
}
fn flip(x: Either<Point, bytes>) -> Either<bytes, Point> {
    match x {
        Either.Left(p) { Either.Right(p) }
        Either.Right(s) { Either.Left(s) }
        Either.Empty { Either.Empty }
    }
}
''',
        'main.oil': '''private fn local() -> Reading<u64> { Reading.Value(7) }
fn main() -> unit needs { stdout } {
    first();
    match local() { Reading.Value(n) { print(n) } };
    let a = Either<Point,bytes>.Left(Point(x: 42, y: 0));
    let b: Either<bytes, Point> = flip(a);
    match b {
        Either<bytes,Point>.Left(s) { print(s) }
        Either.Right(p) { print(p.x) }
        Either.Empty { print(0) }
    }
}
''',
    }
    sources = [root / name for name in files]
    for path in sources:
        path.write_text(files[path.name])
    out = root / 'out'
    assert not run(TOOL, '--out-dir', out, *sources).stdout
    other = root / 'other'
    run(TOOL, '--out-dir', other, *reversed(sources))
    for name in files:
        assert (out / name).read_bytes() == (other / name).read_bytes()
    assert (out / 'types.oil').read_text().count('enum Oenum_') == 4
    run(TOOL, '--out-dir', out, *sources, status=2)
    native(root, [out / name for name in files], b'first\n7\n42\n')


def positive(root):
    source = root / 'values.oil'
    source.write_text('''enum Item<T> { Value(T), Bad(bytes), Empty }
enum Unused<X> { A(X) }
// Item.Value("ignored")
fn read(x: u64) -> result<Item<u64>, Item<bytes>> {
    if x == 0 { err(Item.Bad("zero")) } else { ok(Item.Value(x)) }
}
fn relay(input: result<Item<u64>, Item<bytes>>) -> result<Item<u64>, Item<bytes>> {
    let state = try input;
    ok(fold i in range(3) with item = state {
        match item {
            Item.Value(n) { Item.Value(sat_add(n, 1)) }
            _ { Item.Empty }
        }
    })
}
fn report(x: u64) -> unit needs { stdout } {
    match relay(read(x)) {
        ok(r) { match r { Item.Value(n) { print(n) } _ { print(0) } } }
        err(e) { match e { Item.Bad(reason) { print(reason) } _ { print("error") } } }
    }
}
fn main() -> unit needs { stdout } {
    report(39);
    report(0);
    let values = [11, 22];
    let first = Item.Value(values[0]);
    match first { Item.Value(n) { print(n) } _ { print(0) } };
    match array_get(values, 1) {
        ok(n) {
            let second = Item.Value(n);
            match second { Item.Value(v) { print(v) } _ { print(0) } }
        }
        err(code) { print(code) }
    };
    let e = Item::Value(packed_slice(1, 17));
    match e { Item::Value(view) { print(slice_len(view)) } _ { print(0) } };
    let yes = true;
    match if yes { Item.Value(yes) } else { Item.Empty } {
        Item.Value(flag) if if flag { true } else { false } { print("Item.Empty") }
        _ { print("wrong") }
    }
}
''')
    output = root / 'lowered.oil'
    lowered = run(TOOL, source).stdout
    assert lowered.count(b'enum Oenum_') == 4 and b'Unused' not in lowered
    assert b'// Item.Value("ignored")' in lowered
    output.write_bytes(lowered)
    native(root, [output], b'42\nzero\n11\n22\n17\nItem.Empty\n')


def negative(root):
    cases = [
        ('enum E<T,T> { A(T) }', 'duplicate enum type parameter'),
        ('enum E<T> { A(T), A(bool) }', 'duplicate variant'),
        ('enum E<T> { A(T), B(U) }', 'invalid variant payload type'),
        ('enum E<T> { A(T,T) }', 'expected one variant payload type'),
        ('enum E<T> { A(bool) }', 'unused enum type parameter'),
        ('enum E<T> {}', 'empty enum'),
        ('enum E<T> { A(T) } record E(x:u64);', 'duplicate enum name'),
        ('enum E<T> { A(T) } fn f(x:E) -> unit {}', 'expected enum type arguments'),
        ('enum E<T> { A(T) } fn f(x:E<i64>) -> unit {}', 'invalid enum type argument'),
        ('enum E<T> { A(T) } fn f(x:E<u64,bool>) -> unit {}', 'wrong enum type argument count'),
        ('enum E<T> { A(T) } fn f(x:E<u64>) -> E<bool> { E.Value(x) }', 'unknown variant'),
        ('enum E<T> { A(T) } fn f() -> E<bool> { E.A(7) }', 'wrong variant payload type'),
        ('enum E<T> { A(T) } fn f() -> E<bool> { E<u64>.A(7) }', 'wrong enum instance'),
        ('enum E<T> { A(T), B } fn f() -> E<bool> { E.B(true) }', 'variant takes no payload'),
        ('enum E<T> { A(T) } fn f() -> E<bool> { E.A(true,7) }', 'expected one variant payload'),
        ('enum E<T> { A(T), B } fn f() -> unit { let e = E.B; }', 'cannot infer enum type arguments'),
        ('enum E<A,B> { X(A),Y(B) } fn f() -> unit { let e=E.X(7); }', 'cannot infer enum type arguments'),
        ('enum E<T> { A(T) } fn Oenum_1_E_3_u64() -> unit {}', 'reserved identifier prefix'),
    ]
    src = root / 'bad.oil'
    prefix = '// π\n'
    for text, message in cases:
        src.write_text(prefix + text)
        result = run(TOOL, src, status=2)
        assert not result.stdout and message in result.stderr.decode(), result
        assert b'Traceback' not in result.stderr
    text = prefix + 'enum E<T> { A(T), B } fn f() -> unit { let x = E.B; }'
    src.write_text(text)
    result = run(TOOL, '--out-dir', root / 'rejected', src, status=2)
    assert f'byte {text.encode().index(b"E.B")}:'.encode() in result.stderr
    assert not (root / 'rejected').exists()
    for text, message in [
        ('''enum E<T> { A(T), B }
fn f(x:E<bool>)->bool {match x { E.A(a) { a } }}''', 'missing match arm'),
        ('''enum E<T> { A(T) }
fn escape(borrow data: slice) -> E<slice> { E.A(data) }''', 'variant payload type mismatch'),
        ('''record Big(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64);
enum E<T> { A(T) }
fn f(x:E<Big>)->unit {}''', 'invalid variant payload type'),
        ('''enum E<T> { A(T), B }
fn f(x:E<u64>)->unit {}
fn g()->unit { let x:E<bool>=E.B; f(x) }''', 'record argument mismatch'),
    ]:
        src.write_text(text + '\nfn main() -> unit {}\n')
        output = root / 'native.oil'
        output.write_bytes(run(TOOL, src).stdout)
        native(root, [output], error=message)


print(f'oenum {OIL} sha256={hashlib.sha256(Path(OIL).read_bytes()).hexdigest()} '
      f'--checked --target {TARGET}')
with TemporaryDirectory() as directory:
    for test in [example, multiple, positive, negative]:
        work = Path(directory) / test.__name__
        work.mkdir()
        test(work)
        print('passed', test.__name__)
