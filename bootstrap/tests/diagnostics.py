"""Check the self-hosted diagnostic contract, including odd Unix filenames."""
import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(argv, ok=False):
    proc = subprocess.run(argv, capture_output=True, timeout=10)
    assert proc.returncode == (0 if ok else 2) and not proc.stderr, proc
    assert proc.stdout.count(b"\n") == 1, proc.stdout
    response = json.loads(proc.stdout)
    assert response["schema"] == "oil.check.v1" and response["ok"] is ok
    if ok:
        assert response["diagnostics"] == [] and response["reused"] == 0
        sources = [Path(item) for item in argv[argv.index("check")+1:] if item != "--json"]
        assert response["sourceBytes"] == sum(p.stat().st_size + 1 for p in sources)-1
        slots = (ROOT / "oil.oil").read_bytes().count(b'builtin("') + 1
        assert response["tokenSlots"] == response["tokens"] + slots
        assert 0 < response["imageBytes"] <= 16 * 1024 * 1024
        return response["count"]
    assert len(response["diagnostics"]) == 1, response
    return response["diagnostics"][0]


def verify(compiler, folder):
    command = [*compiler, "check"]
    prefix = folder / "support.oil"
    empty = folder / "blank.oil"
    empty.touch()
    prefix.write_text("fn support()->u64{7}\n// no final newline")
    path = folder / 'file "∆" 😃\\\r\n\t\x03.oil'
    previous = [prefix, empty, empty]
    base = sum(p.stat().st_size + 1 for p in previous)
    for body, token, message, code in [
        ("let x=unbound;", "unbound", "unknown binding", "name"),
        ("let x=undefined();", "undefined", "unknown function", "name"),
        ("print(3)", "print", "missing effect", "effect"),
        ("let x=support(1);", "support", "invalid arguments", "check"),
        ("let x=1/0;", "/", "possible division by zero", "range"),
        ("let x=7%0;", "%", "possible division by zero", "range"),
        ("let x=packed_slice(33554432,1);", "packed_slice", "slice outside workspace", "range"),
        ("let x=0-1;", "-", "possible underflow", "range"),
        ("let x=18446744073709551615+1;", "+", "possible addition overflow", "range"),
    ]:
        head = '// UTF-8 ß\r\nfn main()->unit{\n    let text="λ"; '
        path.write_text(head + body + "\n}")
        byte = len(head.encode()) + body.index(token)
        result = check([*command, *previous, path, "--json"])
        assert result == dict(code=code, message=message, file=str(path), byte=byte,
                              combinedByte=base+byte, line=3,
                              column=1+len(head.split("\n")[-1].encode())+body.index(token)), result
        assert result == check([*command, "--json", *previous, path])
    path.write_text("fn main()->unit {let x=support();}")
    assert check([*command, "--json", *previous, path], True) == 2
    assert check([*command, ROOT / "oil.oil", "--json"], True) > 100
    # The last result must fit both its payload and tag. If it cannot,
    # identify the declaration even when only the hidden tag would overflow.
    pairs = "".join(f"let v{i}=ok(0);" for i in range(31))
    full = pairs + "let v31=ok(0);"
    head = "fn main()->unit{"
    path.write_text(head + full + "}")
    assert check([*command, "--json", path], True) == 1
    capacity = "too many local slots (limit 64)"
    for before, declaration, message, code in [
        (full, "let v32=ok(0);", capacity, "check"),
        (pairs + "let n=1;", "let last=err(1);", capacity, "check"),
        (full, "let v0=0;", "shadowed binding", "name"),
        ("let x=1;", "let x=2;", "shadowed binding", "name"),
    ]:
        path.write_text(head + before + "\n" + declaration + "}")
        issue = check([*command, "--json", *previous, path])
        byte = len(head + before + "\nlet ")
        assert issue == dict(code=code, message=message, file=str(path), byte=byte,
                             combinedByte=base+byte, line=2, column=5), issue
    # Reconcile the checker's budget report with a real binary, accounting
    # for multibyte characters, empty files, comments and virtual separators.
    path.write_text('// λ is UTF-8\nfn main() -> unit {}')
    report = json.loads(subprocess.check_output([*command, *previous, path, "--json"]))
    assert report["tokens"] == 17, report
    assert report["sourceBytes"] == base + path.stat().st_size
    image = folder / "sample"
    subprocess.run([*compiler, "build", *previous, path, "-o", image], check=True)
    assert report["imageBytes"] == image.stat().st_size
    # Source beyond the old input ceiling still belongs to the correct file.
    huge = folder / "huge.oil"
    huge.write_bytes(b" " * (3 * 1024 * 1024))
    path.write_bytes(b"fn main()->unit{let a=x;}")
    issue = check([*command, "--json", huge, empty, path])
    assert issue["file"] == str(path) and issue["byte"] == 22, issue
    assert issue["combinedByte"] == huge.stat().st_size + 24
    path.write_bytes(b"\n" + b" " * 4096 + b"\0")
    issue = check([*command, "--json", *previous, path])
    assert issue["line"] == 2 and issue["column"] == 4097, issue
    assert issue["byte"] == 4097 and issue["combinedByte"] == base+4097, issue
    missing = folder / "missing"
    issue = check([*command, "--json", *previous, missing])
    assert issue["file"] == str(missing) and issue["errno"] == 2, issue
    assert issue["byte"] == 0 and issue["combinedByte"] == base, issue
    issue = check([*command, "--json", *previous, folder])
    assert issue["file"] == str(folder) and issue["errno"] == 21, issue
    raw = os.fsencode(folder) + b"/\xff\xed\xa0\x80"
    assert "\ufffd" in check([*command, "--json", raw])["file"]
    assert check([*command, "--json"])["message"].startswith("usage")
    # Injecting a boundary inside a string must still reject the newline.
    path.write_text('fn main()->unit{let a="hello')
    empty.write_text('world";}')
    assert check([*command, path, empty, "--json"])["message"] == "invalid string byte"
    empty.write_bytes(b"")


if __name__ == "__main__":
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    runners = {host: []}
    if host == "x64" and os.environ.get("QEMU_AARCH64"):
        runners["arm64"] = [os.environ["QEMU_AARCH64"]]
    for arch, runner in runners.items():
        with tempfile.TemporaryDirectory() as d:
            verify([*runner, ROOT / "seeds" / f"oil-linux-{arch}"], Path(d))
        print(f"Verified multi-file JSON diagnostics on linux-{arch}")
