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
        ("let x=undefined();", "undefined", "unknown or forward function", "name"),
        ("print(3)", "print", "missing effect", "effect"),
        ("let x=support(1);", "support", "invalid arguments", "check"),
        ("let x=1/0;", "/", "possible division by zero", "range"),
        ("let x=7%0;", "%", "possible division by zero", "range"),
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
