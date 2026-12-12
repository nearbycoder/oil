"""Run labelled examples and check diagnostics against original source bytes."""
import json
import subprocess
import sys
from pathlib import Path


def check(source, expected, args=()):
    records = []
    for command in COMMANDS:
        result = subprocess.run([*command, *args], input=source, capture_output=True, timeout=10)
        assert (result.returncode, result.stderr) == (int(bool(expected)), b""), result
        records.append(result.stdout)
    assert records[0] == records[-1]
    doc = json.loads(records[0])
    assert (doc["ok"], doc["schema"], doc["count"]) == (True, "oil.lint.v1", len(expected)), doc
    sources = [source] if doc["files"][0]["path"] is None else [
        Path(row["path"]).read_bytes() for row in doc["files"]]
    found = []
    for diag in doc["diagnostics"]:
        file, pos = diag["file"], diag["byte"]
        data = sources[file]
        assert diag["combinedByte"] == doc["files"][file]["start"] + pos
        assert diag["line"] == data.count(b"\n", 0, pos) + 1
        assert diag["column"] == pos - data.rfind(b"\n", 0, pos)
        found.append((diag["code"], data[pos:diag["endByte"]]))
    assert found == expected, (found, expected, source[:300])
    return doc


def options():
    for cmd in COMMANDS:
        info = json.loads(subprocess.check_output([*cmd, "--help"], timeout=10))
        codes = {rule["code"] for rule in info["rules"]}
        assert "empty-range" in codes and len(codes) == len(info["rules"])
        for args, code in [(("--only",), "missing_rule"), (("--only", "maybe"), "unknown_rule"),
                           (("--strict", "--only", "empty-range"), "unknown_option")]:
            r = subprocess.run([*cmd, *args], input=b"", capture_output=True, timeout=10)
            assert r.returncode == 2 and not r.stderr and json.loads(r.stdout)["error"]["code"] == code
    check(b"fn run0()->unit{for j in range(0){}}", [("empty-range", b"0")],
          ("--json", "--only", "empty-range"))


def fixtures(work):
    check(b"", [])
    check(b'fn f()->unit{// for i in range(0) {}\nlet x="range(0)";for n in range(1){}}', [])
    check(b'fn f()->unit{ for row in range(00){} }', [("empty-range", b"00")])
    a, b = work / "q α.oil", work / 'test".oil'
    a.write_bytes(b"// header\nfn f()->unit{}")
    b.write_bytes(b'// \xff\nfn sum()->u64{fold i in range(0) with n=0{n}}')
    doc = check(b"", [("empty-range", b"0")], ("--", a, b))
    assert doc["files"][1]["start"] == a.stat().st_size + 1
    assert doc["diagnostics"][0]["file"] == 1


def comparisons():
    for op in (b"==", b"!=", b"<", b">", b">=", b"<="):
        source = b"fn f(value:u64)->bool{if value" + op + b"value{true}else{false}}"
        check(source, [("self-comparison", op)])
        check(source, [], ("--only", "empty-range"))
    check(b"fn f(a:bool)->bool{!a == a}", [])
    check(b"fn f(x:u64)->bool{x==x&3}", [])
    check(b"fn f(x:u64)->bool{x&3==x}", [])
    check(b"fn f(a:bool)->bool{a==a||a!=a}", [("self-comparison", b"=="), ("self-comparison", b"!=")])
    check(b'fn f()->unit needs{stdout}{print("x==x") // if b!=b\n}', [])


def masks():
    for mask, value in [(b"7", b"8"), (b"12", b"6"), (b"9223372036854775807", b"9223372036854775808")]:
        for expr in (b"x&" + mask, mask + b"&x", b"(x&" + mask + b")"):
            for op in (b"==", b"!="):
                for left, right in ((expr, value), (value, expr)):
                    check(b"fn f(x:u64)->bool{" + left + op + right + b"}", [("impossible-mask", op)])
    check(b"fn f(x:u64)->bool{(x|7)==1}", [("impossible-mask", b"==")])
    for expr in (b"(x&7)==6", b"x|7==15", b"1==x&7", b"(x&18446744073709551616)==4",
                 b"x&7==8+1", b"3+8==x&7", b"1==x&7|1", b"x&7==x&7"):
        check(b"fn f(x:u64)->bool{" + expr + b"}", [])


def bounds():
    maximum = b"18446744073709551615"
    for expr in (b"x<0", b"x>=00", b"0>x", b"0<=x", b"x>"+maximum, b"x<="+maximum,
                 maximum+b"<x", maximum+b">=x"):
        op = expr.strip(b"0123456789x")
        check(b"fn f(x:u64)->bool{" + expr + b"}", [("unsigned-bound", op)])
    for expr in (b"x<=0", b"x>0", b"0>=x", b"0<x", b"x>="+maximum, b"x<"+maximum,
                 maximum+b"<=x", maximum+b">x", b"x<18446744073709551616", b"x<0+1"):
        check(b"fn f(x:u64)->bool{" + expr + b"}", [])


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    COMMANDS = [[sys.argv[2]]]
    if sys.argv[3]:
        COMMANDS.append(sys.argv[3:5])
    options()
    comparisons()
    masks()
    bounds()
    fixtures(folder)
    print("Verified olint examples and source spans on", len(COMMANDS), "architectures")
