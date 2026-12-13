"""Check the composed passes, their manifest and the compiled program."""
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
CLI = HERE / "oextend"
EXAMPLE = HERE / "readings.oil"
EXPECTED = b"Reading 41\nNo reading\nReading 43\nReleased 3 slots\n"
HOST = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]
SEED = HERE.parents[1] / "seeds" / ("oil-" + HOST)


def run(*args, reject=False):
    p = subprocess.run(args, capture_output=True, timeout=30)
    assert (p.returncode > 0 if reject else p.returncode == 0), (args, p.stderr, p.stdout)
    assert b"Traceback" not in p.stderr, p.stderr
    return p.stdout


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def located(row, path, token, *, span=False, generated=None):
    data = path.read_bytes()
    at = data.rindex(token)
    expected = dict(file=str(path), byte=at, line=data.count(b"\n", 0, at) + 1,
                    column=at - data.rfind(b"\n", 0, at), sha256=digest(path))
    if generated:
        expected["generatedBy"] = generated
    if span:
        expected["endByte"] = at + len(token)
    assert row["source"] == expected, (row, expected)


def diagnostics(tmp):
    app = tmp / "app.oil"
    lib = tmp / "lib.oil"

    def reject(data, *other, mode="check"):
        app.write_bytes(data)
        dest = tmp / "unpublished"
        output = ["-o", dest] if mode in ("build", "lower") else []
        report = json.loads(run(CLI, mode, *other, app, *output, reject=True))
        assert not report["ok"] and not dest.exists() and app.read_bytes() == data
        return report["diagnostics"]

    # The spelling occurs in comments too. Trace the cleanup called from
    # the generated try error arm back to its earlier registration.
    failed = (b"// absent release\r\n" + EXAMPLE.read_bytes().replace(
        b"{n}", b"{absent}").replace(b"on_exit close(", b"on_exit release("))
    rows = reject(failed, mode="lower")
    assert len(rows) == 2 and all("suggestion" not in d for d in rows)
    located(rows[0], app, b"absent")
    located(rows[1], app, b"release(")
    assert rows[1]["line"] == rows[1]["source"]["line"] + 1
    row, = reject(EXAMPLE.read_bytes().replace(b"on_exit close(slot)", b"on_exit close(missing)"))
    located(row, app, b"missing")
    row, = reject(b'fn main()->unit{print(f"n={4}")}', mode="run")
    located(row, app, b"print", generated="osyntax")
    assert "suggestion" not in row

    # Exercise errors in each pass, with expansion before the reported byte.
    prefix = b'workspace B: bytes(1); fn main()->unit needs{stdout,native}{for n in [1,2] {'
    for code, data, token in [
            ("ospace", prefix + b'print(f"{cell(B)}")}}', b"B"),
            ("oenum", EXAMPLE.read_bytes().replace(b"Reading<u64>.Missing", b"Reading<u64>.Absent"),
             b"Absent"),
            ("oscope", prefix + b'on_exit close(try x());}}', b"try")]:
        row, = reject(data)
        assert row["code"] == code and row["byte"] != row["source"]["byte"]
        located(row, app, token)

    row, = reject(b'fn main()->unit needs{stdout}{print(f"literal } here")}')
    assert row["code"] == "osyntax" and row["suggestion"]["replacement"] == "}}"
    located(row, app, b"} here")
    # The brace repair would still leave an unknown binding.
    row, = reject(b'fn main()->unit needs{stdout}{print(f"{missing}}")}')
    assert "suggestion" not in row

    lib.write_bytes(b"workspace PAD: cells(1); enum Box<T> { Item(T), Empty }\n"
                    b"fn choose(x: Box<u64>, flag:bool)->u64{if flag {1} else {2}}")
    data = ('// "true"\r\nfn main()->unit needs{stdout}{for n in [1,2] {'
            'print(f"été {choose(Box.Item(n), "true")}")}}').encode()
    row, = reject(data, lib, mode="build")
    assert row["combinedByte"] > row["byte"] and row["detail"]["code"] == "call.type"
    located(row, app, b"choose")
    located(row["detail"], app, b'"true"', span=True)
    # The flag name appears again in the body. Verify the declaration span.
    declaration = row["detail"]["declaration"]["source"]
    assert declaration["byte"] == lib.read_bytes().index(b"flag")
    assert declaration["endByte"] == declaration["byte"] + 4 and declaration["file"] == str(lib)
    edit = row["suggestion"]
    assert edit == dict(file=str(app), byte=data.rindex(b'"true"'), endByte=data.rindex(b'"true"') + 6,
                        sha256=digest(app), expected='"true"', replacement="true")
    app.write_bytes(data[:edit["byte"]] + edit["replacement"].encode() + data[edit["endByte"]:])
    assert json.loads(run(CLI, "check", lib, app))["ok"]
    row, = reject(EXAMPLE.read_bytes().replace(b"try read(n)", b'try read("42")'))
    assert row["suggestion"]["replacement"] == "42"
    located(row["detail"], app, b'"42"', span=True)
    for call, code, width in [(b"wrap_add(2)", "call.missing", 0),
                              (b"wrap_add(2,3,4)", "call.excess", 1)]:
        source = b'fn main()->unit needs{stdout}{print(f"{' + call + b'}")}'
        row, = reject(source)
        assert row["detail"]["code"] == code and "suggestion" not in row
        arg = row["detail"]["source"]
        assert arg["endByte"] == source.index(b")}") and arg["byte"] == arg["endByte"] - width
    for spelling in (b'"01"', b'"18446744073709551616"', b'true'):
        row, = reject(b'fn main()->unit needs{stdout}{print(wrap_add(1,' + spelling + b'))}')
        assert row["detail"]["code"] == "call.type" and "suggestion" not in row


def main():
    with TemporaryDirectory(prefix="oil extensions ") as directory:
        tmp = Path(directory)
        assert json.loads(run(CLI, "check", EXAMPLE))["ok"]
        assert run(CLI, "run", EXAMPLE) == EXPECTED
        original = EXAMPLE.read_text()
        head, main = original.split("fn main()")
        inputs = [tmp / "reading.oil", tmp / "main.oil"]
        inputs[0].write_text(head)
        inputs[1].write_text("fn main()" + main)
        one, two = tmp / "one", tmp / "two"
        for folder in (one, two):
            run(CLI, "lower", *inputs, "-o", folder)
        assert (one / "build.json").read_bytes() == (two / "build.json").read_bytes()
        report = json.loads((one / "build.json").read_bytes())
        assert report["flags"] == ["--checked"] and report["compilerSha256"] == digest(SEED)
        assert report["host"] == HOST and report["schema"] == "oil.extend.v1"
        assert report["files"] == [dict(file=p.name, sourceSha256=digest(p),
                                        loweredSha256=digest(one / p.name)) for p in inputs]
        assert [(r["name"], r["startByte"]) for r in report["workspace"]["allocations"]] == [
            ("OPEN", 0), ("CLOSED", 8)]
        run(CLI, "build", *inputs, "-o", tmp / "example")
        run(SEED, "build", "--checked", *(one / p.name for p in inputs), "-o", tmp / "ordinary")
        assert digest(tmp / "example") == digest(tmp / "ordinary")
        assert run(tmp / "example") == EXPECTED
        other, env = (("linux-arm64", "QEMU_AARCH64") if HOST == "linux-x64" else
                      ("linux-x64", "QEMU_X86_64"))
        run(CLI, "build", *inputs, "-o", tmp / "cross", "--target", other)
        if os.getenv(env):
            assert run(os.environ[env], tmp / "cross") == EXPECTED
        run(CLI, "lower", *inputs, "-o", one, reject=True)
        run(CLI, "build", *inputs, "-o", tmp / "example", reject=True)
        assert digest(tmp / "example") == digest(tmp / "ordinary")
        run(CLI, "check", EXAMPLE, EXAMPLE, reject=True)
        bad = tmp / "bad.oil"
        for text in ["workspace A: cells(4194305);", "fn main()->unit{on_exit foo(;}"]:
            bad.write_text(text)
            run(CLI, "lower", bad, "-o", tmp / "refused", reject=True)
            assert not (tmp / "refused").exists()
        bad.write_text("fn main()->unit needs{native}{println_missing()}")
        reply = json.loads(run(CLI, "build", bad, "-o", tmp / "bad", reject=True))
        assert not reply["ok"] and reply["diagnostics"] and not (tmp / "bad").exists()
        diagnostics(tmp)
        print(HOST, digest(SEED), "--checked composed passes, cleanup, diagnostics and suggestions passed")
        print(other, "executed under QEMU" if os.getenv(env) else "built only")


if __name__ == "__main__":
    main()
