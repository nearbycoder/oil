"""Build Oil's agent tools on Apple silicon and compare with Linux oracles."""

import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent


def modules(directory, names):
    return [f"{directory}/{name}.oil" for name in names.split()]


INDEX = modules("tools/oindex", "scan declarations links query buffer json")
SOURCES = {
    "ofmt": modules("tools/ofmt", "io lex groups layout main"),
    "oindex": INDEX + ["tools/olint/builtins.oil"] + modules("tools/oindex", "rename main"),
    "olint": modules("tools/oindex", "scan declarations links buffer")
             + modules("tools/olint", "report options expressions flow builtins effects bindings analysis main"),
    "odoc": modules("lib/utf8", "codec packed") + INDEX
            + modules("tools/odoc", "search options comments render markdown versions diff main"),
}
EXAMPLES = ["smoke.oil", *modules("models", "fixed counter"),
            *modules("tools/odoc/examples", "records v1 v2")]


def cases(folder):
    # Pin exit codes independently of either toolchain. Keep file names
    # relative because they appear verbatim in both platforms' JSON.
    return {
        "ofmt": [
            ("", b"fn main()->unit{let x=ok(7);}", 0),
            ("--check", (folder / "smoke.oil").read_bytes(), 0),
            ("--edits", "/// café\nfn f(x:u64)->u64{x}".encode(), 1),
            ("--crlf --width 40", (folder / "records.oil").read_bytes(), 0),
            ("--json", b"fn main()->unit {", 2),
            ("--json", b"bad\0byte", 2),
            ("--bogus", b"", 2),
        ],
        "oindex": [
            ("--arguments --refs cost smoke.oil", b"", 0),
            ("--graph records.oil", b"", 0),
            ("--position 0 1 4 smoke.oil", b"", 0),
            ("--rename update tick fixed.oil counter.oil", b"", 0),
            ("--locals --deps total", b"fn cost(x:u64)->u64{x}\nfn total()->u64{cost(3)}", 0),
            ("--rename cost main smoke.oil", b"", 2),
            ("missing.oil", b"", 2),
        ],
        "olint": [
            ("--json records.oil", b"", 0),
            ("--strict fixed.oil counter.oil", b"", 0),
            ("--context --only self-comparison", b"fn test(x:u64)->bool{x==x}", 1),
            ("--context --only shadowed-binding", b"fn test(x:u64)->u64{let x=1;x}", 1),
            ("--context --only missing-effect", b"fn test()->unit{print(1)}", 1),
            ("--only record-arity", b"record P(x:u64);fn main()->unit{let p=P(1,2);}", 1),
            ("--only bogus", b"", 2),
        ],
        "odoc": [
            ("--json --search quota v1.oil", b"", 0),
            ("--all --markdown --name Point records.oil", b"", 0),
            ("--diff --rename admit allow v1.oil v2.oil", b"", 1),
            ("--all --require-docs records.oil", b"", 1),
            ("--require-docs", "/// π\nexport fn answer()->u64{42}".encode(), 0),
            ("--signature ... records.oil", b"", 2),
            ("--diff --before-files 2 v1.oil v2.oil", b"", 2),
        ],
    }


def build(compiler, folder, name, output):
    subprocess.run([compiler, "build", *SOURCES[name], "-o", output],
                   cwd=folder / "src", env={}, check=True, timeout=60)


def exercise(program, folder, case):
    args, data, status = case
    result = subprocess.run([program, *args.split()], input=data, cwd=folder,
                            env={}, capture_output=True, timeout=15)
    if result.returncode != status:
        raise RuntimeError(f"{program.name} {args}: expected {status}, got {result.returncode}, "
                           f"stderr {result.stderr[:200]!r}")
    # All reports are UTF-8. Decode bytes directly so CRLF stays intact.
    return [result.stdout.decode(), result.stderr.decode()]


def stage(folder, linux, cross):
    root = HERE.parents[3]
    folder.mkdir()
    shutil.copyfile(__file__, folder / "verify.py")
    for src in sorted(set().union(*SOURCES.values())):
        dest = folder / "src" / src
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / src, dest)
    examples = folder / "examples"
    examples.mkdir()
    for src in EXAMPLES:
        shutil.copyfile(root / src, examples / Path(src).name)
    expected = {}
    (folder / "cross").mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        for name, probes in cases(examples).items():
            program = Path(tmp) / name
            build(linux, folder, name, program)
            build(cross, folder, name, folder / "cross" / name)
            expected[name] = [exercise(program, examples, probe) for probe in probes]
    (folder / "manifest.json").write_text(json.dumps(expected))


def native(compiler):
    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        sys.exit("Requires native Apple silicon Python")
    expected = json.loads((HERE / "manifest.json").read_bytes())
    count = 0
    examples = HERE / "examples"
    with tempfile.TemporaryDirectory() as tmp:
        for name, probes in cases(examples).items():
            program = Path(tmp) / name
            build(compiler, HERE, name, program)
            subprocess.run(["/usr/bin/codesign", "--verify", "--strict", program],
                           check=True, timeout=30)
            if program.read_bytes() != (HERE / "cross" / name).read_bytes():
                raise RuntimeError(f"{name}: native and cross-built Mach-O differ")
            if len(expected[name]) != len(probes):
                raise RuntimeError(f"{name}: unexpected number of Linux cases")
            for i, probe in enumerate(probes):
                actual = exercise(program, examples, probe)
                if actual != expected[name][i]:
                    raise RuntimeError(f"{name} case {i+1} ({probe[0]}): output differs from Linux")
                count += 1
    print(f"Verified {len(SOURCES)} byte-identical native tool builds and {count} Linux comparisons")


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--stage":
        stage(*(Path(arg).absolute() for arg in sys.argv[2:]))
    elif len(sys.argv) == 3 and sys.argv[1] == "--native":
        native(Path(sys.argv[2]).absolute())
    else:
        sys.exit("Usage: verify.py --stage NEW_DIRECTORY LINUX_SEED CROSS_COMPILER | --native MAC_COMPILER")
