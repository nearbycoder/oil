"""Exercise the shared declaration parser. Run via tools/oproject/verify.sh."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile


MIXED = b"""record Header(borrow: u64[1..=9], flag: bool);
enum Issue { Short(u64), Invalid(bool) }
fn inspect(borrow data: slice, item: result<Header, // success payload
    Issue>, borrow other: slice, n: u64[1..=9], borrow: u64,) -> result<Header, Issue> { item }
fn test_good() -> bool {
    let data = packed_slice(42, 1);
    match inspect(data, ok(Header(5, true)), data, 1, 0) {
        ok(h) { h.flag }
        err(e) { false }
    }
}
fn main() -> unit {}
fn test_wrong() -> result<bool, bytes> { ok(false) }
fn echo(value: result<bool, bytes>, borrow borrow: slice, tail: bool) -> result<bool, bytes> { value }
"""


def signatures(work, seed, index, suite, *runner):
    def run(*args, data=b"", status=0):
        proc = subprocess.run([*runner, *args], cwd=work, input=data,
                              capture_output=True, timeout=15)
        assert proc.returncode == status and not proc.stderr, proc
        return proc.stdout

    def members(rows):
        for row in rows:
            loc = row["location"]
            assert MIXED[loc["byte"]:loc["endByte"]] == row["name"].encode(), row
        return [(row["name"], row["type"]) for row in rows]

    (work / "mixed.oil").write_bytes(MIXED)
    doc = json.loads(run(index, "mixed.oil"))
    header, issue, inspect, _, _, wrong, echo = doc["declarations"]
    assert members(header["fields"]) == [("borrow", "u64[1..=9]"), ("flag", "bool")]
    assert members(issue["variants"]) == [("Short", "u64"), ("Invalid", "bool")]
    assert members(inspect["parameters"]) == [
        ("data", "slice"), ("item", "result<Header,Issue>"), ("other", "slice"),
        ("n", "u64[1..=9]"), ("borrow", "u64")]
    assert inspect["returns"] == "result<Header,Issue>"
    assert members(echo["parameters"]) == [
        ("value", "result<bool,bytes>"), ("borrow", "slice"), ("tail", "bool")]
    assert wrong["returns"] == echo["returns"] == "result<bool,bytes>"

    # Marker and payload tokens never consume extra parameter slots.
    params = ",".join(f"borrow p{i}:slice" if i % 2 else f"p{i}:result<A,B>" for i in range(16))
    full = json.loads(run(index, data=f"fn f({params})->result{{}}".encode()))
    assert [p["name"] for p in full["declarations"][0]["parameters"]] == [f"p{i}" for i in range(16)]
    for source, code in [
        (f"fn f({params},borrow excess:slice)->unit{{}}", "parameter_limit"),
        ("fn f(borrow a:slice,b:result<A,B>,a:u64)->unit{}", "duplicate_parameter"),
        ("fn f(a:result<A,B>,borrow a:slice)->unit{}", "duplicate_parameter"),
        ("record Wrong(borrow key:slice);", "expected_colon"),
        ("fn f(borrow", "expected_colon"),
        ("fn f(x:result<A,>)->unit{}", "expected_comma"),
        ("fn f()->result<A,B>={}", "expected_result_close"),
    ]:
        error = json.loads(run(index, data=source.encode(), status=2))["error"]
        assert error["code"] == code, (source, error)

    # The suite substitutes main, preserving declarations on either side.
    assert run(suite, "plan", "mixed.oil") == b"mixed.oil\n"
    run(seed, "build", ".suite.oil", "-o", "run")
    results = run(work / "run")
    assert results == b"1-", results
    (work / ".results").write_bytes(results)
    report = json.loads(run(suite, "report", "mixed.oil", status=1))
    good, bad = report["tests"]
    assert good["name"] == "test_good" and good["ok"]
    assert bad["name"] == "test_wrong" and bad["diagnostic"]["code"] == "E080"
    assert bad["byte"] == MIXED.index(b"test_wrong")
    roots = json.loads(run(index, "--unreachable", "mixed.oil"))["entryPoints"]
    assert [(r["name"], r["kind"]) for r in roots] == [(good["name"], "test"), ("main", "main")]

    # Discovery only needs the shared reader. Even a seed predating generic
    # functions can build the tools and verify the exact generated driver.
    helpers = (b"record Point(x:u64);enum Event{Move(Point),Data(bytes),Region(slice)}\n"
               b"fn unwrap<T,E>(r:result<T,E>,fallback:T)->T{match r{ok(v){v}err(e){fallback}}}\n"
               b"fn echo<T,E>(r:result<T,E>)->result<T,E>{let v:result<T,E>=r;v}\n"
               b"fn choose<T>(flag:bool,a:T,b:T)->T{if flag{a}else{b}}\n"
               b"fn test_choice()->bool{choose(true,true,false)}\n")
    after = b"\nfn test_first<T,U,>(a:T,b:U)->T{a}\n"
    (work / "generic.oil").write_bytes(helpers + b"fn main()->unit{}" + after)
    (work / ".suite.oil").unlink()
    assert run(suite, "plan", "generic.oil") == b"generic.oil\n"
    generated = (work / ".suite.oil").read_bytes()
    assert generated.startswith(helpers) and generated.endswith(after)
    assert b"if test_choice()" in generated and b"test_first()" not in generated
    assert generated.count(b'write("-")') == 1
    # The original suite's result stream also models this pass and skip.
    good, bad = json.loads(run(suite, "report", "generic.oil", status=1))["tests"]
    assert good["name"] == "test_choice" and good["ok"]
    assert bad["name"] == "test_first" and bad["diagnostic"]["code"] == "E080"
    roots = json.loads(run(index, "--unreachable", "generic.oil"))["entryPoints"]
    assert [(r["name"], r["kind"]) for r in roots] == [(good["name"], "test"), ("main", "main")]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        signatures(Path(tmp), *(Path(p).resolve() for p in sys.argv[1:]))
    print("Verified shared generic, typed result and borrowed parameter parsing in oindex and oproject")
