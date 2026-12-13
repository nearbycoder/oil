"""Check oscope traces on the Linux host and validate the other Linux ELF."""

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE / "oscope"
TARGETS = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}
RELEASE = {
    "linux-x64": (357249, "9d170bb3cf6ca7c0ce54491c93477d49f28b9bd3886fb7f5c93c371fd31a3362"),
    "linux-arm64": (396736, "d0dbd051255809b4086d6b1a3fb444f9beaf647a440008077bb13f2bdcc6b3f2"),
}


def run(*args, data=b"", reject=False):
    p = subprocess.run(args, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
    if (p.returncode != 0 if not reject else p.returncode <= 0) or (p.stderr and not reject):
        raise AssertionError((args, p.returncode, p.stdout, p.stderr))
    return p


def compiler(tmp, host, release):
    path = Path("bootstrap/seeds/oil-" + host)
    if release:
        image = run("git", "show", "v0.3.0:" + str(path)).stdout
        label = "v0.3.0 " + run("git", "rev-parse", "v0.3.0^{commit}").stdout.decode().strip()
        if (len(image), hashlib.sha256(image).hexdigest()) != RELEASE[host]:
            raise AssertionError("release seed size or hash mismatch")
        path = tmp / "oil"
        path.write_bytes(image)
        path.chmod(0o700)
    else:
        image = path.read_bytes()
        label = "checkout"
        entry = hashlib.sha256(image).hexdigest() + "  " + str(path.relative_to("bootstrap"))
        if entry not in Path("bootstrap/SHA256SUMS").read_text().splitlines():
            raise AssertionError("checkout seed hash mismatch")
    print(f"oscope {label} {host} {hashlib.sha256(image).hexdigest()} --checked", flush=True)
    return path


def lower(tmp, name, source):
    original = tmp / (name + ".input.oil")
    original.write_bytes(source)
    output = run(TOOL, original).stdout
    generated = tmp / (name + ".oil")
    generated.write_bytes(output)
    assert run(TOOL, generated).stdout == output, name
    return generated


def exits():
    # Only the successful acquisition prefix can be released.
    for stop in range(7):
        handles = []
        for i in range(3):
            yield f"take {i}"
            if i == stop:
                break
            handles.append(100 + i)
        if stop == 6:
            yield "finished"
        while handles:
            yield f"drop {handles.pop()}"
        if stop < 3:
            yield f"setup {stop} 11"
        else:
            yield ("deadline 110", "cancelled 125", "ok 0", "ok 42")[stop - 3]


def traces(tmp):
    yield "exits", list(exits()), []
    visit = ["skip", "arm", "while", "stop", "arm", "while"]
    yield "blocks", [
        "1", "2", "after success", "inner", "value", "outer", "42",
        "inner", "recovered", "outer", "15", *visit, "0", *visit, "1", "all",
        "plan", "0", "plan", "1", "2", "scanned", "9", "end", "12"
    ], []
    feed = tmp / "feed"
    feed.write_bytes(b"A")
    yield "redirect", ["restored", "byte 65", "restored", "error 2", "original 66"], [feed, tmp / "missing"]


def execute(tmp, oil, host, name, source, expected, args):
    program = lower(tmp, name, source)
    check = run(oil, "check", "--json", "--all", "--checked", program)
    assert json.loads(check.stdout)["ok"], name
    for target in TARGETS.values():
        binary = tmp / (name + "-" + target)
        run(oil, "build", "--checked", program, "-o", binary, "--target", target)
        run(sys.executable, "-IB", "bootstrap/tests/targets/check_elf.py", target, binary)
        if target == host:
            for _ in range(2):
                out = run(binary, *args, data=b"B").stdout
                assert out == ("\n".join(expected) + "\n").encode(), (name, out, expected)


def refusals(tmp, oil):
    bad = tmp / "refuse.oil"
    for text, diagnostic in [
        ("on_exit close()", "expected on_exit"),
        ("on_exit close;", "expected on_exit"),
        ("on_exit { close() };", "expected on_exit"),
        ("on_exit close(1,);", "empty cleanup argument"),
        ("on_exit close(try open());", "bind this cleanup argument"),
        ("on_exit close(if true { 1 } else { 2 });", "bind this cleanup argument"),
        ("on_exit process_exit(2);", "returning unit"),
        ("on_exit close(); process_exit(1)", "cannot unwind"),
        ("on_exit close(); if true { let n = fault(\"x\", 1); }", "cannot unwind"),
        ("let v = on_exit close();", "standalone statement"),
        ("on_exit close(); return 2;", "last expression"),
        ("on_exit close(); let x: u64 = try f();", "expected let"),
        ("on_exit close(); break", "outside a loop"),
        ("on_exit close(];", "unmatched closing"),
    ]:
        bad.write_text("fn main() -> unit {\n  " + text + "\n}\n")
        p = run(TOOL, bad, reject=True)
        assert not p.stdout and b":2:" in p.stderr and diagnostic.encode() in p.stderr, (text, p)
    # Byte columns count the two bytes of the accented letter.
    bad.write_text('fn main() -> unit {\n print("é"); on_exit close;\n}\n', encoding="utf-8")
    p = run(TOOL, bad, reject=True)
    assert not p.stdout and b":2:15: oscope:" in p.stderr, p
    for i, (source, message) in enumerate([
        ("fn close() -> result { ok(7) } fn main() -> unit { on_exit close(); }", "discarded result"),
        ("fn main() -> unit { on_exit print(1); }", "missing effect"),
        ("fn clear() -> unit needs { native } { let changed = put_cell(0, 0); }"
         " fn main() -> unit needs { native, stdout } { borrow held = packed_slice(0, 1);"
         " on_exit clear(); print(slice_len(held)) }", "write overlaps borrowed slice"),
        ('fn other() -> result<u64, bytes> { err("x") }'
         ' fn f() -> result needs { stdout } { on_exit print(1); let n = try other(); ok(n) }'
         ' fn main() -> unit {}', "try error type mismatch"),
    ]):
        program = lower(tmp, f"reject{i}", source.encode())
        check = run(oil, "check", "--json", "--all", "--checked", program, reject=True)
        assert message in json.loads(check.stdout)["diagnostics"][0]["message"], check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", action="store_true", help="use the verified v0.3.0 Git tag seed")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() not in TARGETS:
        sys.exit("oscope verification requires Linux x64 or ARM64")
    host = TARGETS[platform.machine()]
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        oil = compiler(tmp, host, args.release)
        plain = tmp / "plain.oil"
        plain.write_bytes(b'// on_exit clear();\r\nfn on_exit(x: bool) -> unit {}\r\n'
                          b'fn f(on_exit: bool) -> unit { if on_exit { } }\r\n'
                          b'fn main() -> unit { for on_exit in range(1) { f(true) };'
                          b' let text = "\\" on_exit close(); // {}"; on_exit(false) }')
        assert run(TOOL, plain).stdout == plain.read_bytes()
        for name, expected, argv in traces(tmp):
            execute(tmp, oil, host, name, (HERE / (name + ".oil")).read_bytes(), expected, argv)
        extra = b'''enum Event { Tick(u64) }
fn read(e: Event) -> bool needs { stdout } {
    match e {
        Event.Tick(n) if n == 5 { on_exit print(n); n }
        Event.Tick(other) { other }
    } == 5
}
fn main() -> unit needs { stdout } {
    if read(Event.Tick(5)) { print("true") };
    on_exit print("last");
    // on_exit fake(); { try }
    print("on_exit fake();")
}
'''
        execute(tmp, oil, host, "guards", extra, ["5", "true", "on_exit fake();", "last"], [])
        refusals(tmp, oil)
        print(f"oscope passed, both Linux targets built, ran {host} twice per trace")


if __name__ == "__main__":
    main()
