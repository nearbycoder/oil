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
        print(HOST, "--checked composed passes, cleanup, map and rejection checks passed")
        print(other, "executed under QEMU" if os.getenv(env) else "built only")


if __name__ == "__main__":
    main()
