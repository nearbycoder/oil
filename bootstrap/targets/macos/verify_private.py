"""Exercise file-local function lookup with the cross and native Darwin compilers."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

from verify import expect, verify_image

FIXTURES = Path(__file__).resolve().parents[2] / "tests/private-functions"
OUTPUT = b"22\n42\n"


def verify(compiler, folder):
    folder.mkdir()
    for source in FIXTURES.glob("*.oil"):
        shutil.copyfile(source, folder / source.name)
    main = folder / "main.oil"

    def run(*args, status=0, stderr=b""):
        result = subprocess.run([*compiler, *args], capture_output=True, timeout=15)
        expect((result.returncode, result.stderr), (status, stderr))
        return result.stdout

    # Both imports pass their own adjust callback, which calls a local generic pick.
    report = json.loads(run("check", "--json", main))
    expect((report["ok"], report["count"], report["diagnostics"]), (True, 9, []))
    expect(json.loads(run("check", "--json", "--all", main)), report)
    app = folder / "app"
    expect(run("build", main, "-o", app), b"")
    expect(app.stat().st_size, report["imageBytes"])
    verify_image(app.read_bytes())

    # A caller in a third file can neither invoke nor pass either private helper.
    # Duplicate declarations are diagnosed at the token after the name.
    caller = folder / "caller.oil"
    invalid = folder / "invalid"
    imports = "use left;\nuse right;\n"
    for body, marker, code, message in [
        ("fn main()->unit{let n=adjust(1);}", "adjust", "name", "unknown function"),
        ("fn main()->unit{let n=apply(adjust,1);}", "adjust", "name", "unknown function"),
        ("fn adjust(x:u64)->u64{x} fn main()->unit{}", "(", "check", "duplicate function"),
    ]:
        caller.write_text(imports + body)
        offset = len(imports) + body.index(marker)
        issue = dict(code=code, message=message, file=str(caller), byte=offset,
                     combinedByte=offset, line=3, column=body.index(marker) + 1)
        for flags in [("--json",), ("--json", "--all")]:
            report = json.loads(run("check", *flags, caller, status=2))
            expect((report["ok"], report["diagnostics"]), (False, [issue]))
        error = f"{message} {offset}\n".encode()
        expect(run("check", caller, status=2, stderr=error), b"")
        expect(run("build", caller, "-o", invalid, status=2, stderr=error), b"")
        expect(invalid.exists(), False)
    return app


if __name__ == "__main__":
    app = verify([sys.argv[1]], Path(sys.argv[2]) / "private")
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict", app], check=True, timeout=30)
    result = subprocess.run([app], check=True, capture_output=True, timeout=15)
    expect((result.stdout, result.stderr), (OUTPUT, b""))
    print("Verified native private callbacks, import visibility and duplicate declarations")
