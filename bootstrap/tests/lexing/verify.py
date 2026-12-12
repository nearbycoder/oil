"""Exercise the bootstrap lexer through check, build and native output."""
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

SEEDS = Path(__file__).resolve().parents[2] / "seeds"
EMULATORS = {"x64": "QEMU_X86_64", "arm64": "QEMU_AARCH64"}


def run(argv, status=0):
    result = subprocess.run(argv, capture_output=True, timeout=15)
    assert result.returncode == status, result
    return result


def verify(folder, compiler, runner):
    main, tail, helper = (folder / name for name in ("main.oil", "tail.oil", "helper_1.oil"))

    # Split at a comment without a final LF. CR alone must not terminate a comment.
    main.write_bytes(b'use\t// stray " \r\xff\nhelper_1;\rfn\tmain()->unit needs{stdout}{\r\n'
                     b'let _0A9z=0007;let B=_A0zZ9_a(_0A9z);// "')
    tail.write_bytes(b'if B!=0&&B<=7&&B>=7&&B==7||false {print(B)}else{print(0)};'
                     b'print(8/2-1);print(7&6|8);print(18446744073709551615);'
                     br'print("//\n\r\t\"\\");print("");'
                     b'print("\xff");}// "')
    helper.write_bytes(b'fn _A0zZ9_a(b:u64)->u64{b}// quote " \xff')
    checked = run([*compiler, "check", "--json", main, tail])
    report = json.loads(checked.stdout)
    assert not checked.stderr and report["ok"] and report["diagnostics"] == [], checked
    assert report["tokens"] == 110 and report["count"] == 2, report
    assert report["sourceBytes"] == sum(p.stat().st_size for p in (main, tail, helper)) + 2
    app = folder / "app"
    run([*compiler, "build", main, tail, "-o", app])
    assert app.stat().st_size == report["imageBytes"]
    result = run([*runner, app])
    assert result.stdout == b'7\n3\n14\n18446744073709551615\n//\n\r\t"\\\n\n\xff\n' and not result.stderr, result

    # Sharing a first byte or even a complete keyword prefix must never
    # turn an ordinary binding or call into a control-flow expression.
    main.write_bytes(b'fn iffy(if0:u64)->u64{if0} fn main()->unit needs{stdout}{'
                     b'let while_1=iffy(7);let form=while_1;let folder=form;let matches=folder;'
                     b'if !(matches!=7) {print((matches))}}')
    run([*compiler, "build", main, "-o", folder / "prefix"])
    assert run([*runner, folder / "prefix"]).stdout == b"7\n"

    def reject(paths, file, byte, message, code="check"):
        prefix = file.read_bytes()[:byte]
        combined = byte if file == main else main.stat().st_size + 1 + byte
        checked = run([*compiler, "check", "--json", *paths], 2)
        issue = dict(code=code, message=message, file=str(file), byte=byte, combinedByte=combined,
                     line=prefix.count(b"\n") + 1, column=byte - prefix.rfind(b"\n"))
        assert not checked.stderr and json.loads(checked.stdout) == dict(
            schema="oil.check.v1", ok=False, diagnostics=[issue]), (checked, issue)
        plain = run([*compiler, "check", *paths], 2)
        assert not plain.stdout and plain.stderr == f"{message} {combined}\n".encode(), plain

    head = b'// comment\r\nfn main()->unit{\tlet x='
    for token in (b"$private", b"@", b"]", b"`", b":", b"\v", b"\f", b"\xff", b"\xed\xa0\x80"):
        main.write_bytes(head + token + b";}")
        reject([main], main, len(head), "expected expression")
    for suffix, offset, message in [
        # An opening bracket consumes a token. Point to the missing element.
        (b"[;}", 1, "expected expression"),
        (b"[1,;}", 3, "expected expression"),
        (b"[];}", 1, "empty array literal"),
        (b"\0", 0, "invalid or oversized source"),
        (b"123_abc;}", 3, ";"),
        (b"123Z;}", 3, ";"),
        (b'"abc', 0, "unterminated string"),
        (b'"abc\\', 0, "unterminated string"),
        (b'"abc\\"', 0, "unterminated string"),
        (br'"a\q";}', 5, "unsupported escape"),
        (b'"a\tb";}', 5, "invalid string byte"),
        (b'"a\nb";}', 5, "invalid string byte"),
    ]:
        main.write_bytes(head + suffix)
        reject([main], main, len(head) + offset, message)
    main.write_bytes(head + b"18446744073709551616;}")
    reject([main], main, len(head) + 20, "integer overflow", "range")

    # An implicit LF must separate identifiers, numbers and punctuation.
    for left, right, offset, message in [
        (b"[", b";}", 0, "expected expression"),
        (b"true", b"9;}", 0, ";"),
        (b"4", b"2;}", 0, ";"),
        (b"2<", b"=3;}", 0, "expected expression"),
        (b"1/", b"/comment\n2;}", 0, "expected expression"),
        (b'"A', b'B";}', 2, "invalid string byte"),
    ]:
        main.write_bytes(head + left)
        tail.write_bytes(right)
        reject([main, tail], tail, offset, message)

    main.write_bytes(b"use helper_1;fn main()->unit{}// EOF")
    helper.write_bytes(b'\t// comment " \xff\r\nfn f()->bytes{"unterminated\\')
    reject([main], helper, helper.read_bytes().rindex(b'"'), "unterminated string")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [SEEDS_DIRECTORY]")
    seeds = Path(sys.argv[1]) if len(sys.argv) == 2 else SEEDS
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    for arch, variable in EMULATORS.items():
        if arch != host and not os.environ.get(variable):
            continue
        runner = [] if arch == host else [os.environ[variable]]
        with tempfile.TemporaryDirectory() as folder:
            verify(Path(folder), [*runner, seeds / f"oil-linux-{arch}"], runner)
        print(f"Verified lexer on linux-{arch}")
