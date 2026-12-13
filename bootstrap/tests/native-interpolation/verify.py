"""Check native interpolation, capture commits and original source locations."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from const.verify import run
from generics.verify import hosts

CHECK = ["check", "--json", "--all", "--checked"]
MODES = {"plain": [], "checked": ["--checked"], "reachable": ["--checked", "--reachable"]}
DROP = "discarded result (use it on every path or bind with let _discard_REASON)"
OVERLAP = "write overlaps borrowed slice"
UNRESOLVED = "cannot prove write disjoint from borrowed slice"
MESSAGES = ('{West} yes }\n-9223372036854775808 18446744073709551615\n'
            '\\ " \r\n\t {} é\n78order 78\n12[2]41 3 4\n0 = 41\n1 = 42\nf"{plain}"\n').encode()


def programs(tmp):
    def source(name, text):
        path = tmp / (name + ".oil")
        path.write_text(text)
        return path

    for path, expected in [(HERE / "messages.oil", MESSAGES),
                           (HERE / "tickets.oil", (HERE / "tickets.out").read_bytes())]:
        yield path, expected
        # Run the older explicit lowering as an independent control.
        lowered = run([BOOT / "tools/osyntax/osyntax", path])
        yield source(path.stem + "-lowered", lowered.stdout.decode()), expected

    yield BOOT / "tools/osyntax/manifest.oil", (
        b"West #0 has 12 riders\nWest #1 has no report\nWest #2 has 0 riders\n"
        b"[87][69]\noffset 0 = 42\noffset 1 = 0\n")

    # Callbacks and private helpers inside fields must survive dependency
    # ordering and --reachable. A contextual format call has no user edge.
    source("stations", '''
fn label(n:u64)->bytes{local(n)}
private fn local(n:u64)->bytes{if n==42{"West"}else{"East"}}
''')
    yield source("routes", '''
use stations;
fn main()->unit needs{native,stdout}{
    let f=41;
    print(f"{{{label(apply(next, f))}}} via {local()} {format(123)}",);
    print(f"{ // } f"ignored {also_ignored()}"
        match some(5) {some(n){n} none{0}} }");
    show(next)
}
private fn local()->bytes{"Central"}
fn apply(step:fn(u64)->u64,n:u64)->u64{step(n)}
fn next(n:u64)->u64{wrap_add(n,1)}
fn show(format:fn(u64)->u64)->unit needs{native,stdout}{
    print(f"count={format(4)}");
    match format(1,3,f"ok",) {ok(s){print(s)}err(e){print(e)}}
}
fn format(n:u64)->u64 needs{native,stdout}{
    match format(1,10,f"{n}") {ok(s){len(s)}err(e){0}}
}
'''), b"{West} via Central 3\n5\ncount=5\nok\n"

    # Exercise the last frame slot for both output and snapshots. A
    # literal-only interpolation should need no slots, even in a full scope.
    slots = "".join(f"let n{i}={i};" for i in range(64))
    fields = "".join("{" + str(i) + "}" for i in range(64))
    source_text = ('fn main()->unit needs{native,stdout}{print(f"' + fields + '");'
                   'match format(1,62,f"' + "{8}" * 62 +
                   '"){ok(s){print(s)}err(e){print(e)}};'
                   + slots + 'print(f"{{{{}}}}")}')
    yield source("slots", source_text), (
        "".join(map(str, range(64))) + "\n" + "8" * 62 + "\n{{}}\n").encode()

    yield source("scope", '''
fn main()->unit needs{native,stdout}{
    for i in range(4){
        print(f"row {i}{if i==1 {continue;0} else {if i==3 {break;0} else {1}}}")
    };
    let r=ok(7);
    let s=format(1,4,f"{try ok(0)}{try r}");
    match s{ok(v){print(v)} err(e){print(e)}};
    borrow tail=packed_slice(104,1);
    let _discard_short=format(10,12,f"{-12}");
    let _discard_overflow=format(10,3,f"long");
    let _discard_empty=format(13,1,f"");
    let _discard_begin=capture_begin(10,8);
    write(f"{{}}");
    let _discard_end=capture_end();
    print(cell(10))
}
'''), b"row 01\nrow 21\n07\n123\n"

    # Exactly five bytes left. Four characters and their NUL fit once.
    # Arena failure follows capture_end and therefore commits the cells.
    yield source("arena", '''
fn show(r:result<bytes,u64>)->unit needs{stdout}{
    match r{ok(s){print(s)}err(e){print(e)}}
}
fn main()->unit needs{native,stdout}{
    for i in range(4194304){let stored=put_cell(i,65);};
    let a=bytes_from_cells(0,4194304);
    let b=bytes_from_cells(0,4194297);
    show(format(1,4,f"abcd"));
    show(format(1,4,f"zzzz"));
    print(cell(1));
    show(format(0,0,f""))
}
'''), b"abcd\n28\n122\n28\n"


def invalid():
    for body, message in [
        ('print(f"@{}")', "expected an interpolation expression"),
        ('write(f"{1@;2}")', "expected a single interpolation expression"),
        ('print(f"{1@,2}")', "expected a single interpolation expression"),
        ('print(f"{1@:02}")', "format specifiers are unsupported"),
        ('write(f"bad @}")', "use }} for a literal closing brace"),
        ('print(f"{@try ok(1)}")', "use {try expression} only in format"),
        ('let x=@f"{1}";', "interpolated string requires print, write or format"),
        ('write(f"{1}",@2)', "interpolated string must be the final argument"),
        (r'print(f"π @\x")', "invalid string escape"),
        ('print(f"@\t")', "invalid string byte"),
        ('print(f"{@true}")', "expected bytes or u64 or i64"),
        ('print(f"{@ok(1)}")', "expected bytes or u64 or i64"),
        ('print(f"{@[1,2]}")', "expected bytes or u64 or i64"),
        ('format(1,@f"short")', 'expected format(start, capacity, f"...")'),
        ('format(1,@false,f"short")', "expected u64 format argument"),
        ('format(1,2,f"{@try 1}")', "try expects result"),
        ('let r:result<u64,bytes>=err("bad");format(1,2,f"{@try r}")', "try error type mismatch"),
        ('print(f"' + "{0}" * 64 + '{@1}")', "too many local slots (limit 64)"),
        ('borrow v=packed_slice(5,1);print(f"{@packed_set(5,1)}")', OVERLAP),
        ('borrow v=packed_slice(96,1);let _discard_text=@format(10,8,f"{-12}");', OVERLAP),
        ('borrow v=packed_slice(80,1);let _discard_text=@format(cell(0),8,f"x");', UNRESOLVED),
        ('borrow v=packed_slice(96,1);let _discard_start=capture_begin(10,8);'
         'print(f"{{}}");let _discard_end=@capture_end();', OVERLAP),
    ]:
        yield body, message, "check"
    for body in ['@format(1,2,f"v");', 'let @r=format(1,2,f"v");',
                 'let @r=ok(7);let _discard_text=format(1,2,f"{try err(1)}{try r}");']:
        yield body, DROP, "discarded-result"
    yield 'print(f"π {@missing}")', "unknown binding", "name"
    yield 'print(f"{@later()}")', "unknown function", "name"
    yield 'print(f"{1@/0}")', "possible division by zero", "range"


def failures():
    main = "fn main()->unit needs{native,stdout}{"
    for body, message, code in invalid():
        yield main + body + "}", message, code
    yield main + 'print(@f"abc', "unclosed interpolated string", "check"
    yield main + 'print(@f"{n")}', "unclosed interpolation", "check"
    yield main + 'print(' + 'f"{' * 512 + '@f""', "nesting limit", "check"
    yield 'fn main()->unit{@print(f"hi")}', "missing effect", "effect"
    yield 'fn main()->unit needs{stdout}{@format(1,2,f"x")}', "missing effect", "effect"
    yield 'fn main()->unit needs{stdout}{print(f"{@cell(0)}")}', "missing effect", "effect"
    helper = 'fn label(s:u64)->result<bytes,u64> needs{native,stdout}{format(s,3,f"abc")}'
    start = helper + main + "borrow v=packed_slice(96,1);let _discard_text="
    yield start + "@label(10);}", OVERLAP, "check"
    yield start + "@label(cell(0));}", "cannot prove helper write disjoint from borrowed slice", "check"
    yield main + 'print(f"{@main()}")}', "recursive call cycle", "name"


def reject(compiler, targets, folder, number, marked, message, code):
    path = folder / f"reject-{number}.oil"
    before, after = ("// é\r\n" + marked).encode().split(b"@")
    path.write_bytes(before + after)
    p = run([*compiler, *CHECK, path], 2)
    issue, = json.loads(p.stdout)["diagnostics"]
    expected = (code, message, str(path), len(before), 2, len(before) - before.rfind(b"\n"))
    assert not p.stderr and tuple(issue[k] for k in (
        "code", "message", "file", "byte", "line", "column")) == expected, (marked, issue)
    for target in targets:
        exe = folder / f"reject-{number}-{target}"
        side = exe.with_suffix(".map")
        p = run([*compiler, "build", "--checked", "--map", side, path, "-o", exe, "--target", target], 2)
        assert not p.stdout and p.stderr == f"{message} {len(before)}\n".encode(), (marked, p)
        assert not exe.exists() and not side.exists()


def verify(tmp, seeds):
    runners, targets = hosts()
    if "linux-x64" not in targets:
        raise SystemExit("requires Linux")
    good, bad, images = list(programs(tmp)), list(failures()), {}
    for host, runner in runners.items():
        folder = tmp / host
        folder.mkdir()
        oil = seeds / f"oil-{host}"
        compiler = [*runner, oil]
        print(host, hashlib.sha256(oil.read_bytes()).hexdigest(), *CHECK, "build", MODES)
        for path, expected in good:
            p = run([*compiler, *CHECK, path])
            assert not p.stderr and json.loads(p.stdout)["ok"], p
            for target in targets:
                for mode, flags in MODES.items():
                    exe = folder / f"{path.stem}-{target}-{mode}"
                    side = exe.with_suffix(".map")
                    p = run([*compiler, "build", *flags, "--map", side, path, "-o", exe, "--target", target])
                    assert not p.stdout and not p.stderr, p
                    key = (path, target, mode == "reachable")
                    pair = (exe.read_bytes(), side.read_bytes())
                    assert images.setdefault(key, pair) == pair, (host, key, mode)
                    if target == host:
                        result = run([*runner, exe])
                        assert result.stdout == expected and not result.stderr, (path, result, expected)
        for i, case in enumerate(bad):
            reject(compiler, targets, folder, i, *case)
        print(f"{host} ran {len(good)} programs in three modes and checked {len(bad)} rejections")

    mac = seeds / "oil-macos-arm64"
    if "linux-arm64" in runners and mac.is_file():
        sys.path.insert(0, str(BOOT / "targets/macos"))
        from verify_shared import execute

        runner = runners["linux-arm64"]
        compiler = mac.read_bytes()
        for path, expected in good:
            exe = tmp / f"{path.stem}-macos"
            p = execute(tmp, runner, compiler, [*CHECK, path])
            assert p.returncode == 0 and json.loads(p.stdout)["ok"], p
            p = execute(tmp, runner, compiler, ["build", "--checked", path, "-o", exe])
            assert p.returncode == 0 and not p.stderr, p
            result = execute(tmp, runner, exe.read_bytes())
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result
        print(f"macos-arm64 {hashlib.sha256(compiler).hexdigest()} --checked "
              f"ran {len(good)} programs through the Linux ARM64 adapter")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [SEEDS_DIRECTORY]")
    seeds = Path(sys.argv[1]) if len(sys.argv) == 2 else BOOT / "seeds"
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory), seeds)
