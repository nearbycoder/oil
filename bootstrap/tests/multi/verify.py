"""Check independent body diagnostics and the original first-error modes."""
import argparse
import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path

BOOT = Path(__file__).resolve().parents[2]
ALL = ("--json", "--all")


def check(compiler, *paths, flags=ALL, back=False, ok=False):
    args = [*paths, *flags] if back else [*flags, *paths]
    p = subprocess.run([*compiler, "check", *args], capture_output=True, timeout=30)
    assert p.returncode == (0 if ok else 2) and not p.stderr, p
    assert p.stdout.endswith(b"\n") and p.stdout.count(b"\n") == 1, p.stdout
    report = json.loads(p.stdout)
    assert report["schema"] == "oil.check.v1" and report["ok"] is ok, report
    issues = report["diagnostics"]
    assert (issues == [] if ok else 1 <= len(issues) <= 32), report
    return report


def expect(compiler, path, text, messages):
    path.write_text(text)
    report = check(compiler, path)
    issues = report["diagnostics"]
    assert [issue["message"] for issue in issues] == messages, report
    return issues


def independent(compiler, folder):
    # Each @ marks the diagnostic byte. Explicit input boundaries contribute
    # one virtual newline each, even across files without a final newline.
    cases = [
        ("fn a()->u64{1@/0}", "range", "possible division by zero"),
        ("fn b()->u64{2@%0}", "range", "possible division by zero"),
        ("fn c()->u64{18446744073709551615@+1}", "range", "possible addition overflow"),
        ("fn d()->u64{18446744073709551615@*2}", "range", "possible multiplication overflow"),
        ("fn e()->u64{0@-1}", "range", "possible underflow"),
        ("fn @f(x:u8)->u8{x+1}", "range", "return outside declared range"),
        ("fn g()->unit{let n:bool=3@;}", "check", "binding type mismatch"),
        ("fn h()->unit{let @n:u16=65536;}", "range", "binding outside declared range"),
        ("fn i()->unit{7;@}", "check", "unused expression"),
        ("fn j()->u64{true+3@}", "check", "operator type mismatch"),
        ("fn k()->u64{true+false@}", "check", "expected u64"),
        ('fn l()->bool{"a"=="b"@}', "check", "invalid comparison"),
        ("fn m()->bool{true && 0@}", "check", "logical operator expects bool"),
        ("fn n()->u64{@wrap_mul(1)}", "check", "invalid arguments"),
        ("fn o()->unit{@print(42)}", "effect", "missing effect"),
        ("fn p()->unit{let a=@;}", "check", "expected expression"),
        ("fn q()->u64{@missing()}", "name", "unknown function"),
        ('fn r()->u64{let t="ß"; @absent}', "name", "unknown binding"),
        ("fn @main()->unit{true}", "check", "return type mismatch"),
    ]
    paths, expected = [], []
    base = 0
    for index, (marked, code, message) in enumerate(cases):
        path = folder / f'part "{index} λ".oil'
        before, after = ("// λ\r\n" + marked).encode().split(b"@")
        path.write_bytes(before + after)
        paths.append(path)
        expected.append(dict(code=code, message=message, file=str(path), byte=len(before),
                             combinedByte=base + len(before), line=2,
                             column=1 + len(before.rsplit(b"\n", 1)[1])))
        base += len(before) + len(after) + 1
    report = check(compiler, *paths)
    assert report["diagnostics"] == expected, report
    assert check(compiler, *paths, back=True) == report
    assert check(compiler, *paths, flags=("--json",))["diagnostics"] == expected[:1]


def dependencies(compiler, path):
    # A nominal actual has no formal type when there is no corresponding
    # parameter. Report the call, then recover the next independent body.
    issues = expect(compiler, path, """record One(n:u64);
fn take(x:u64)->u64{x}
fn first()->u64{absent(One(1))}
fn second()->u64{take(1,One(2))}
fn main()->unit{let x=bad;}""",
                    ["unknown function", "invalid arguments", "unknown binding"])
    assert [issue["line"] for issue in issues] == [3, 4, 5]

    # Dependency order can jump backward in the input. Cached positions
    # must restart from the beginning before locating the next error.
    issues = expect(compiler, path, """fn first()->unit{let x=third();let a=unknown;}
fn second()->u64{missing}
fn third()->u64{1}
fn main()->unit{let y=void;}""", ["unknown binding"] * 3)
    text = path.read_bytes()
    for issue in issues:
        prefix = text[:issue["byte"]]
        assert issue["line"] == prefix.count(b"\n") + 1
        assert issue["column"] == len(prefix.rsplit(b"\n", 1)[-1]) + 1

    # Callers of the failed leaf must not generate unknown-function errors.
    chain = "".join(f"fn f{i}()->u64{{f{i+1}()}}\n" for i in range(4096))
    issues = expect(compiler, path, "fn main()->unit{let a=f0();}\n" + chain +
                    "fn f4096()->u64{bad}\nfn other()->u64{missing()}",
                    ["unknown binding", "unknown function"])
    assert [issue["line"] for issue in issues] == [4098, 4099]
    expect(compiler, path, """
        fn main()->unit{let p=defer(bad,0);}
        fn bad(x:u64,s:u64)->result{absent}
        fn base(x:u64,s:u64)->result{ok(x)}
        fn also()->unit{let p=and_then(defer(base,1),bad);}
        fn more()->unit{let p=recover(defer(base,1),bad);}
        fn independent()->bool{1}
    """, ["unknown binding", "return type mismatch"])

    # A failed generic signature must not constrain a later descriptor.
    expect(compiler, path, """
        record Pair(a:u64,b:u64);
        fn fail<T>(v:T,x:u8)->T{let z="λ";absent}
        fn first(p:Pair)->u64{p.a}
        fn take(y:u8[4..=5])->u8{y}
        fn main()->unit{let a=first(Pair(1,2));let b=take(4);let c=missing;}
    """, ["unknown binding", "unknown binding"])

    # These two names share a bucket. Suppress only the failed spelling.
    expect(compiler, path, """
        fn widget0018()->u64{missing}
        fn main()->unit{let y=widget0018();}
        fn second()->u64{widget0102()}
        fn local()->u64{let widget0018=1;other}
    """, ["unknown binding", "unknown function", "unknown binding"])


def boundaries(compiler, folder):
    path = folder / "app.oil"
    # Even when a label matches a local, diagnose the misspelled
    # constructor. Check the same name on a record update too.
    points = folder / "points.oil"
    points.write_text("record Point(x:u64);\nfn make(x:u64)->Point{Piont(x:x)}\n"
                      "fn copy(p:Point)->Point{Piont(..p)}")
    issues = expect(compiler, path, "use points;\nfn main()->unit{let p=make(1);}\n"
                    "fn independent()->u64{1/0}",
                    ["unknown function", "unknown function", "possible division by zero"])
    data = points.read_bytes()
    for issue, at in zip(issues[:2], [data.index(b"Piont"), data.rindex(b"Piont")]):
        assert issue["file"] == str(points) and issue["byte"] == at, issue
        assert issue["combinedByte"] == path.stat().st_size + 1 + at, issue
    assert issues[2]["file"] == str(path) and issues[2]["line"] == 3, issues

    # The missing semicolon terminates recovery. The JSON array must still
    # close, retaining the first error and excluding the unvisited body.
    issues = expect(compiler, path, "fn a()->u64{missing}\nfn b()->u64{let y=1 2}\n"
                    "fn main()->unit{unknown}", ["unknown binding", ";"])
    assert [issue["line"] for issue in issues] == [1, 2]
    expect(compiler, path, "fn a()->u64{b()} fn b()->u64{a()} fn main()->unit{}",
           ["recursive call cycle"])
    expect(compiler, path, "fn main()->unit{let x=1;", ["incomplete program"])
    expect(compiler, path, "fn main()->unit{let x=missing;let y=other;}", ["unknown binding"])
    assert check(compiler, folder / "absent.oil")["diagnostics"][0]["message"] == "cannot open input"

    text = "".join(f"fn f{i}()->u64{{missing}}\n" for i in range(33))
    issues = expect(compiler, path, text + "fn main()->unit{}", ["unknown binding"] * 32)
    assert [issue["line"] for issue in issues] == list(range(1, 33))

    # Imported paths consume the same snapshot arena as diagnostic filenames.
    for i in range(2047):
        (folder / f"u{i}.oil").write_text(f"fn f{i}()->u64{{absent}}")
    for imports in (2046, 2047):
        source = "".join(f"use u{i};" for i in range(imports)) + "fn main()->unit{}"
        issues = expect(compiler, path, source, ["unknown binding"] * (2048 - imports))
        assert [issue["file"] for issue in issues] == [
            str(folder / f"u{i}.oil") for i in range(len(issues))
        ]


def defaults(compiler, folder):
    path = folder / "default.oil"
    dest = folder / "invalid"
    text = "fn need(x:u8)->u8{x}\nfn first()->u8{need()}\nfn main()->unit{unknown}"
    issues = expect(compiler, path, text, ["invalid arguments", "unknown binding"])
    assert check(compiler, path, flags=("--json",))["diagnostics"] == issues[:1]
    detail, = check(compiler, path, flags=("--json", "--detail"))["diagnostics"]
    assert detail["code"] == "call.missing" and detail["expectedType"] == "u8", detail
    offset = text.index("need()")
    for command in [["check", path], ["build", path, "-o", dest]]:
        p = subprocess.run([*compiler, *command], capture_output=True, timeout=15)
        assert p.returncode == 2 and not p.stdout and not dest.exists(), p
        assert p.stderr == f"invalid arguments {offset}\n".encode(), p

    path.write_text("fn main()->unit{let a=two(1);} fn two(x:u8)->u16{x+x}")
    ordinary = check(compiler, path, flags=("--json",), ok=True)
    assert ordinary["count"] == 2 and ordinary["imageBytes"] > 0, ordinary
    assert check(compiler, path, ok=True) == check(compiler, path, back=True, ok=True) == ordinary
    check(compiler, path, "-o", dest)
    assert not dest.exists()


def compilers(seeds):
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        yield "macos-arm64", [seeds / "oil-macos-arm64"]
        return
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(platform.machine())
    if platform.system() != "Linux" or not host:
        raise SystemExit("Requires Linux x64, Linux ARM64 or Apple silicon")
    for cpu, key in (("linux-x64", "QEMU_X86_64"), ("linux-arm64", "QEMU_AARCH64")):
        if cpu == host or os.environ.get(key):
            runner = [] if cpu == host else [os.environ[key]]
            yield cpu, [*runner, seeds / f"oil-{cpu}"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seeds", nargs="?", type=Path, default=BOOT / "seeds",
                        help="directory containing staged compiler binaries (default: bootstrap/seeds)")
    seeds = parser.parse_args().seeds.resolve()
    for cpu, compiler in compilers(seeds):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            independent(compiler, folder)
            dependencies(compiler, folder / "dependencies.oil")
            defaults(compiler, folder)
            boundaries(compiler, folder)
        print(f"{cpu} verified independent errors, dependency suppression, limits and first-error modes")


if __name__ == "__main__":
    main()
