"""Check detailed call errors, byte-level repairs and the original v1 contract."""
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

BOOT = Path(__file__).resolve().parents[2]
DETAIL = ["--json", "--detail"]
LIMIT = "fn limit(n:u64,flag:bool)->u64{n}\n"
MAIN = "fn main()->unit { let n=limit"


def check(compiler, *paths, flags=DETAIL, back=False, ok=False):
    args = [*paths, *flags] if back else [*flags, *paths]
    p = subprocess.run([*compiler, "check", *args], capture_output=True, timeout=10)
    assert p.returncode == (0 if ok else 2) and not p.stderr, p
    assert p.stdout.count(b"\n") == 1, p.stdout
    report = json.loads(p.stdout)
    assert report["schema"] == "oil.check.v1" and report["ok"] is ok, report
    if ok:
        assert report["diagnostics"] == [], report
        return report
    issue, = report["diagnostics"]
    return issue


def location(path, start, length, base=0):
    before = path.read_bytes()[:start]
    return dict(file=str(path), byte=start, endByte=start + length, combinedByte=base + start,
                line=1 + before.count(b"\n"), column=1 + len(before.rsplit(b"\n", 1)[-1]))


def verify(compiler, folder):
    app = folder / 'app "λ".oil'
    # The two probes from docs/agent-review.md plus the first surplus value.
    # A missing argument has a zero-width insertion site at the closing paren.
    for args, start, width, replacement, code, message, fields in [
        ("(5)", 65, 0, b",true", "call.missing", "too few arguments",
         dict(argumentIndex=1, parameter="flag", expectedType="bool", expectedCount=2, actualCount=1)),
        ('(5,"yes")', 66, 5, b"true", "call.type", "argument type mismatch",
         dict(argumentIndex=1, parameter="flag", expectedType="bool", actualType="bytes")),
        ("(5,true,42)", 71, 2, b"", "call.excess", "too many arguments",
         dict(argumentIndex=2, expectedCount=2, actualCount=3)),
    ]:
        source = (LIMIT + MAIN + args + "; }").encode()
        app.write_bytes(source)
        legacy = location(app, 58, 5)
        del legacy["endByte"]
        assert check(compiler, app, flags=["--json"]) == dict(
            legacy, code="check", message="invalid arguments")
        for command in [["check", app], ["build", app, "-o", folder / "invalid"]]:
            p = subprocess.run([*compiler, *command], capture_output=True, timeout=10)
            assert p.returncode == 2 and not p.stdout and p.stderr == b"invalid arguments 58\n", p
            assert not (folder / "invalid").exists()

        issue = check(compiler, app)
        name = fields.get("parameter", "limit")
        assert issue == dict(location(app, start, width), code=code, message=message, callee="limit",
                             declaration=location(app, LIMIT.index(name), len(name)), **fields), issue
        assert issue == check(compiler, app, back=True)
        app.write_bytes(source[:issue["byte"]] + replacement + source[issue["endByte"]:])
        assert check(compiler, app, ok=True) == check(compiler, app, flags=["--json"], ok=True)

    # A forward definition and an imported one have different combined byte
    # offsets. Count bytes across CRLF, multibyte text and virtual newlines.
    prefix = folder / "prefix.oil"
    prefix.write_text("// no newline")
    lib = folder / "lib.oil"
    lib.write_text(LIMIT)
    expr = 'if true {wrap_add(1,2)} else {len(",)")}'
    for imported in (False, True):
        paths = [prefix, app] if imported else [prefix, app, lib]
        head = ('use lib;\r\n' if imported else '') + 'fn main()->unit {let t="😀é"; let n=limit((5), '
        app.write_text(head + expr + " // comment\n,);}")
        issue = check(compiler, *paths)
        base = prefix.stat().st_size + 1
        assert issue == dict(location(app, len(head.encode()), len(expr), base),
                             code="call.type", message="argument type mismatch", callee="limit",
                             argumentIndex=1, parameter="flag", expectedType="bool", actualType="u64",
                             declaration=location(lib, 15, 4, base + app.stat().st_size + 1)), issue

    head = LIMIT + MAIN + "(5,"
    app.write_text(head + "wrap_add(1,")
    lib.write_text("2));}")
    issue = check(compiler, app, lib)
    assert issue["byte"] == len(head) and "endByte" not in issue, issue
    assert issue["combinedEndByte"] == app.stat().st_size + 1 + len("2)"), issue

    # An indexed formal can have a nominal name or a substituted result pair.
    # A builtin has a checked signature but no source-level parameter name.
    for declarations, call, bad, parameter, expected, actual in [
        (LIMIT, 'limit(1 == 2,true)', "1 == 2", "n", "u64", "bool"),
        ("fn f(borrow view:slice)->unit{}", "f(0)", "0", "view", "borrow slice", "u64"),
        ("record Box(n:u64);fn f(item:Box)->unit{}", "f(false)", "false", "item", "Box", "bool"),
        ("fn f<T>(a:T,b:T)->unit{}", 'f(1,"x")', '"x"', "b", "u64", "bytes"),
        ("fn f<T>(a:T,b:result<T,bytes>)->unit{} fn g()->result<bool,bytes>{ok(true)}",
         "f(1,g())", "g()", "b", "result<u64,bytes>", "result<bool,bytes>"),
        ("", "wrap_add(1,false)", "false", None, "u64", "bool"),
    ]:
        head = declarations + "fn main()->unit{let n="
        app.write_text(head + call + ";}")
        issue = check(compiler, app)
        assert issue["code"] == "call.type" and issue.get("parameter") == parameter, issue
        assert issue["expectedType"] == expected and issue["actualType"] == actual, issue
        start = len(head) + call.index(bad)
        assert (issue["byte"], issue["endByte"]) == (start, start + len(bad)), issue
        assert ("declaration" in issue) == (parameter is not None), issue

    app.write_text("fn f(data:slice)->unit{} fn g(borrow view:slice)->unit{f(view)} fn main()->unit{}")
    issue = check(compiler, app)
    assert issue["expectedType"] == "slice" and issue["actualType"] == "borrow slice", issue
    app.write_text("fn f<T,U>(a:T,b:result<T,U>)->unit{} fn main()->unit{f(true)}")
    issue = check(compiler, app)
    assert issue["code"] == "call.missing" and issue["expectedType"] == "result<bool,U>", issue

    for args, actual, bad in [
        ("()", 0, ""), ("(5,)", 1, ""), ('(5,true,len(",)"),false,)', 4, 'len(",)")'),
        ("(5,true," + "7," * 16 + ")", 18, "7"),
    ]:
        app.write_text(LIMIT + MAIN + args + "; }")
        issue = check(compiler, app)
        assert (issue["expectedCount"], issue["actualCount"]) == (2, actual), issue
        start = len(LIMIT + MAIN) + (args.index(bad) if bad else len(args) - 1)
        assert (issue["byte"], issue["endByte"]) == (start, start + len(bad)), issue

    for body in ["undefined()", "print(1)", "let n=1/0;"]:
        app.write_text("fn main()->unit{" + body + "}")
        assert check(compiler, app) == check(compiler, app, flags=["--json"])
    assert check(compiler)["message"].startswith("usage")
    assert check(compiler, BOOT / "oil.oil", ok=True)["count"] > 100


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.py [STAGED_COMPILERS_DIRECTORY]")
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64", "arm64": "macos-arm64"}[platform.machine()]
    runners = {host: []}
    for cpu, key in [("linux-arm64", "QEMU_AARCH64"), ("linux-x64", "QEMU_X86_64")]:
        if cpu != host and os.environ.get(key):
            runners[cpu] = [os.environ[key]]
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        for cpu, runner in runners.items():
            if host == "macos-arm64" and len(sys.argv) == 1:
                binary = BOOT / "seeds" / "oil-macos-arm64"
            elif len(sys.argv) == 2:
                binary = Path(sys.argv[1]).resolve() / f"oil-{cpu}"
            else:
                binary = folder / f"oil-{cpu}"
                subprocess.run([BOOT / "seeds" / f"oil-{host}", "build", BOOT / "oil.oil",
                                "-o", binary, "--target", cpu], check=True, timeout=30)
            verify([*runner, binary], folder)
            print(f"Verified detailed and legacy call diagnostics on {cpu}")
