"""Exercise shared generic function bodies with the self-hosted compilers."""
import itertools
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LINUX = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}


def hosts():
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        return {"macos-arm64": []}, ["macos-arm64"]
    cpu = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(platform.machine())
    if platform.system() != "Linux" or not cpu:
        raise SystemExit("Need Linux x64, Linux ARM64 or Apple silicon")
    runners = {cpu: []}
    for other, key in LINUX.items():
        if other != cpu and os.environ.get(key):
            runners[other] = [os.environ[key]]
    return runners, list(LINUX)


def sample(kind, row, index):
    value = 4 * row + index
    flag = (row // 4 + index) % 2
    return [
        (str(value), str(value)),
        ("true" if flag else "false", "yes" if flag else "no"),
        (f'"text{value}"', f"text{value}"),
        (f"packed_slice(0,{value})", str(value)),
    ][kind]


def matrix(source):
    # All 4**4 substitutions in one program. Forward four abstract types in
    # a different order, then use the concrete return type at each call site.
    lines = [
        "fn relay<A,B,C,D>(a:A,b:B,c:C,d:D)->D { pick(c,d,b,a) }",
        "fn pick<A,B,C,D>(a:A,b:B,c:C,d:D)->B { b }",
        "fn main()->unit needs{stdout}{",
    ]
    output = []
    for row, kinds in enumerate(itertools.product(range(4), repeat=4)):
        values = [sample(kind, row, index) for index, kind in enumerate(kinds)]
        call = "relay(" + ",".join(expr for expr, _ in values) + ")"
        if kinds[-1] == 1:
            call = f'if {call} {{ "yes" }} else {{ "no" }}'
        elif kinds[-1] == 3:
            call = f"slice_len({call})"
        lines.append(f"print({call});")
        output.append(values[-1][1])
    source.write_text("\n".join(lines + ["}"]))
    return ("\n".join(output) + "\n").encode()


def cases(tmp, directory, matrix):
    good = directory / "pass"
    programs = sorted(good.glob("*.oil")) + sorted(good.glob("*/main.oil"))
    assert programs and set(good.rglob("*.out")) == {p.with_suffix(".out") for p in programs}
    accepted = {p: p.with_suffix(".out").read_bytes() for p in programs}
    if matrix:
        generated = tmp / "matrix.oil"
        accepted[generated] = matrix(generated)

    bad = directory / "fail"
    rejected = {}
    for row in (bad / "expected.tsv").read_text().splitlines():
        name, message = row.split("\t")
        source = bad / name
        assert source not in rejected and message, row
        rejected[source] = message
    assert rejected and set(bad.glob("*.oil")) == set(rejected), "check fail/expected.tsv"
    return accepted, rejected


def check(compiler, source, message=None):
    p = subprocess.run([*compiler, "check", "--json", source], capture_output=True, timeout=15)
    assert p.returncode == (2 if message else 0) and not p.stderr, p
    report = json.loads(p.stdout)
    assert report["schema"] == "oil.check.v1" and report["ok"] is (message is None), p
    if message:
        issue, = report["diagnostics"]
        assert message in issue["message"] and issue["file"] == str(source), p
        assert 0 <= issue["byte"] <= source.stat().st_size, p
    else:
        assert report["diagnostics"] == [], p


def build(compiler, source, exe, target, message=None):
    args = ["--target", target] if target in LINUX else []
    p = subprocess.run([*compiler, "build", source, "-o", exe, *args], capture_output=True, timeout=15)
    if message:
        assert p.returncode == 2 and not p.stdout and message.encode() in p.stderr and not exe.exists(), p
    else:
        assert p.returncode == 0 and not p.stdout and not p.stderr and exe.is_file(), p


def verify_erasure(compiler, tmp, host, target):
    # For the same call site, an abstract selector and a concrete one should
    # agree down to the instruction bytes, including parameter passing.
    source = tmp / "selector.oil"
    selector = "fn choose<T>(flag:bool,a:T,b:T)->T { if flag {a} else {b} }"
    for kind, args in [
        ("u64", "0,18446744073709551615"),
        ("bool", "true,false"),
        ("bytes", '"yes","no"'),
        ("slice", "packed_slice(0,3),packed_slice(4,5)"),
    ]:
        program = selector + "fn main()->unit{let x=choose(false," + args + ");}"
        concrete = program.replace("<T>", "").replace("T", kind)
        generic = tmp / f"generic-{host}-{target}-{kind}"
        plain = tmp / f"plain-{host}-{target}-{kind}"
        source.write_text(program)
        build(compiler, source, generic, target)
        source.write_text(concrete)
        build(compiler, source, plain, target)
        assert generic.read_bytes() == plain.read_bytes(), (host, target, kind)


def verify(tmp, seeds, directory, matrix=None, erasure=None, extra=""):
    runners, targets = hosts()
    accepted, rejected = cases(tmp, directory, matrix)
    images = {}
    for host, runner in runners.items():
        compiler = [*runner, seeds / f"oil-{host}"]
        for index, (source, expected) in enumerate(accepted.items()):
            check(compiler, source)
            for target in targets:
                exe = tmp / f"{index}-{source.stem}-{host}-{target}"
                build(compiler, source, exe, target)
                data = exe.read_bytes()
                assert images.setdefault((source, target), data) == data, (source, target, host)
                if target == host:
                    p = subprocess.run([*runner, exe], capture_output=True, timeout=15)
                    assert p.returncode == 0 and p.stdout == expected and not p.stderr, (source, p)
        for source, message in rejected.items():
            check(compiler, source, message)
            for target in targets:
                build(compiler, source, tmp / "invalid", target, message)
        if erasure:
            for target in targets:
                erasure(compiler, tmp, host, target)
        print(f"{host} verified {len(accepted)} programs{extra}, "
              f"{len(rejected)} rejections for {', '.join(targets)}")
    if len(runners) > 1:
        print("Both Linux compilers produced identical images per target")


def main(directory, matrix=None, erasure=None, extra=""):
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [SEEDS_DIRECTORY]")
    seeds = Path(sys.argv[1]) if len(sys.argv) == 2 else HERE.parents[1] / "seeds"
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder), seeds, directory, matrix, erasure, extra)


if __name__ == "__main__":
    main(HERE, matrix, verify_erasure, " including 256 substitutions and selector erasure")
