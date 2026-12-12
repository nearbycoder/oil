"""Compare while and for against the same sequence of visits."""
import itertools
import json
import os
import platform
import resource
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


def matrix(source):
    program = ["""fn visit(limit:u64, skip:u64, stop:u64)->unit needs{native,stdout}{
        for i in range(limit) {
            if i == skip { continue };
            if i == stop { break };
            write(i)
        };
        write("/");
        let reset = put_cell(0,0);
        while cell(0) < limit {
            let j = cell(0);
            let advanced = put_cell(0,wrap_add(j,1));
            if j == skip { continue };
            if j == stop { break };
            write(j)
        };
        print(".")
    }
    fn main()->unit needs{native,stdout}{"""]
    expected = []
    for limit, skip, stop in itertools.product(range(6), repeat=3):
        program.append(f"visit({limit},{skip},{stop});")
        visits = ""
        for i in range(limit):
            if i == skip:
                continue
            if i == stop:
                break
            visits += str(i)
        expected.append(f"{visits}/{visits}.\n")
    source.write_text("\n".join(program + ["}"]))
    return "".join(expected).encode()


def failures(tmp):
    # Mark the offending byte with @, including in unreachable code.
    outside = "loop control outside loop"
    fold = "loop control cannot cross fold"
    pending = "loop control with pending operands"
    cases = [
        ("@KEY;", outside),
        ("while false {}; @KEY", outside),
        ("while true { let x = @KEY; }", "unknown binding"),
        ("for i in range(1) { @KEY 1; }", "unknown binding"),
        ("while true { let x = fold j in range(2) with n=0 { @KEY; n }; }", fold),
        ("while true { let x = fold j in range(if true { @KEY; 2 } else { 1 }) with n=0 { n }; }", fold),
        ("while true { let x = fold j in range(2) with n=if true { @KEY; 0 } else { 1 } { n }; }", fold),
        ("while true { let x = 1 + if false { @KEY; 1 } else { 0 }; }", pending),
        ("for i in range(3) { let x = wrap_add(i, if true { @KEY; 0 } else { 1 }); }", pending),
        ("while true { let x = run(defer(f,0), if true { @KEY; true } else { false }); }", pending),
        ("while false { KEY; @print(1) }", "missing effect"),
        ("for i in range(0) { KEY; let x = 1@/0; }", "possible division by zero"),
    ]
    prefix = "fn f(x:u64,b:bool)->result{ok(x)}\nfn main()->unit { "
    for key in ("break", "continue"):
        for index, (body, message) in enumerate(cases):
            source = tmp / f"{key}-{index}.oil"
            text = prefix + body.replace("KEY", key) + " }"
            source.write_text(text.replace("@", ""))
            yield source, message, text.index("@")


def small_stack():
    soft, hard = resource.getrlimit(resource.RLIMIT_STACK)
    limit = 256 * 1024
    if soft == resource.RLIM_INFINITY or soft > limit:
        resource.setrlimit(resource.RLIMIT_STACK, (limit, hard))


def verify(tmp, seeds):
    runners, targets = hosts()
    programs = {p: p.with_suffix(".out").read_bytes() for p in HERE.glob("*.oil")}
    generated = tmp / "matrix.oil"
    programs[generated] = matrix(generated)
    bad = list(failures(tmp))
    images = {}
    for host, runner in runners.items():
        compiler = [*runner, seeds / f"oil-{host}"]
        for source, message, offset in [(p, None, None) for p in programs] + bad:
            check = subprocess.run([*compiler, "check", "--json", source], capture_output=True, timeout=15)
            assert check.returncode == (2 if message else 0) and not check.stderr, check
            report = json.loads(check.stdout)
            assert report["ok"] is (message is None), check
            if message:
                issue, = report["diagnostics"]
                assert issue["message"] == message and issue["byte"] == offset, check
            for target in targets:
                exe = tmp / f"{source.stem}-{host}-{target}"
                flags = ["--target", target] if target in LINUX else []
                build = subprocess.run([*compiler, "build", source, "-o", exe, *flags],
                                       capture_output=True, timeout=15)
                if message:
                    assert build.returncode == 2 and message.encode() in build.stderr, build
                    assert not exe.exists() and not build.stdout, build
                    continue
                assert build.returncode == 0 and not build.stdout and not build.stderr, build
                data = exe.read_bytes()
                assert images.setdefault((source, target), data) == data, (source, host, target)
                if target == host:
                    stress = source.stem == "stack"
                    flags = ["-s", "262144"] if stress and runner else []
                    run = subprocess.run([*runner, *flags, exe], capture_output=True, timeout=15,
                                         preexec_fn=small_stack if stress and not runner else None)
                    assert run.returncode == 0 and run.stdout == programs[source] and not run.stderr, run
        print(f"{host} verified 216 loop cases, effects, nesting, stack use and {len(bad)} rejections")
    if len(runners) > 1:
        print("Both Linux compilers produced identical images per target")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [SEEDS_DIRECTORY]")
    seeds = Path(sys.argv[1]) if len(sys.argv) == 2 else HERE.parents[1] / "seeds"
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder), seeds)
