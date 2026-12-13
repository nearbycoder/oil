"""Check native generic enum spelling, runtime layouts and source diagnostics."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
from cases import full_table, matrix, negatives
from generics.verify import hosts


def run(args, status=0):
    p = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=45)
    assert p.returncode == status, p
    return p


def check(compiler, paths, error=False, detail=False):
    mode = "--detail" if detail else "--all"
    p = run([*compiler, "check", "--json", mode, "--checked", *paths], 2 if error else 0)
    assert not p.stderr, p
    report = json.loads(p.stdout)
    assert report["schema"] == "oil.check.v1" and report["ok"] is (not error), report
    if error:
        issue, = report["diagnostics"]
        assert issue["file"] == str(paths[0]), issue
        return issue
    assert report["diagnostics"] == [], report


def fixtures(tmp):
    good = HERE / "pass"
    programs = sorted(good.glob("*.oil")) + sorted(good.glob("*/main.oil"))
    assert set(good.rglob("*.out")) == {p.with_suffix(".out") for p in programs}
    for path in programs:
        yield path.stem, [path], path.with_suffix(".out").read_bytes()
    # Exercise the same private helper names with explicit input order
    # and declarations grouped from a later file, without use declarations.
    paths = []
    for name in ("main", "readings", "types"):
        source = (good / "imports" / f"{name}.oil").read_text()
        path = tmp / f"{name}.oil"
        path.write_text("\n".join(line for line in source.splitlines() if not line.startswith("use ")))
        paths.append(path)
    yield "explicit", paths, (good / "imports/main.out").read_bytes()
    yield "oenum", [BOOT / "tools/oenum/example.oil"], b"42\noffline\nno data\nready\n"
    path = tmp / "full.oil"
    path.write_text(full_table())
    yield "full", [path], b"42\n"
    for start, end in ((0, 255), (255, 256)):
        for generic, kind in ((True, "generic"), (False, "concrete")):
            program, expected = matrix(generic, start, end)
            path = tmp / f"{kind}-{start}.oil"
            path.write_text(program)
            yield path.stem, [path], expected


def rejections(tmp):
    seen = set()
    for name, source, message in negatives():
        assert name not in seen and source.count("@") == 1, name
        seen.add(name)
        if "fn main()" not in source:
            source += "\nfn main()->unit{}"
        before, after = ("// π\n" + source).encode().split(b"@")
        path = tmp / f"bad-{name}.oil"
        path.write_bytes(before + after)
        yield path, message, before


def build_args(compiler, paths, exe, target):
    flags = ["--target", target] if target.startswith("linux-") else []
    return [*compiler, "build", "--checked", *paths, "-o", exe, *flags]


def details(compiler, tmp):
    header = "// π\nrecord R(x:u64); enum Choice<A,B>{Left(A),Right(B),Empty}\n"
    item = "Choice<R,bytes>::Left(R(7))"
    for signature, body, bad, index, expected, actual in [
        ("(x:Choice<R,bytes>,y:Choice<bytes,R>)->unit{}",
         f"accept(Choice<R,bytes>.Empty,{item})", item, 1, "Choice<bytes,R>", "Choice<R,bytes>"),
        ("(x:result<Choice<R,bytes>,Choice<bool,u64>>)->unit{match x{ok(v){} err(e){}}}",
         'let y:result<Choice<bytes,R>,Choice<u64,bool>>=ok(Choice.Left("s"));accept(y)',
         "y", 0, "result<Choice<R,bytes>,Choice<bool,u64>>", "result<Choice<bytes,R>,Choice<u64,bool>>"),
    ]:
        path = tmp / "detail.oil"
        text = (header + "fn accept" + signature + "\nfn main()->unit{" + body + "}").encode()
        path.write_bytes(text)
        issue = check(compiler, [path], error=True, detail=True)
        assert issue["code"] == "call.type" and issue["argumentIndex"] == index, issue
        assert (issue["expectedType"], issue["actualType"]) == (expected, actual), issue
        start = text.rindex(bad.encode())
        assert (issue["byte"], issue["endByte"]) == (start, start + len(bad)), issue


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seeds", type=Path, nargs="?", default=BOOT / "seeds")
    parser.add_argument("--both", action="store_true", help="require both Linux compiler hosts")
    args = parser.parse_args()
    runners, targets = hosts()
    if args.both and len(runners) != 2:
        parser.error("set QEMU_AARCH64 or QEMU_X86_64 for the other Linux host")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        accepted, rejected = list(fixtures(tmp)), list(rejections(tmp))
        images = {}
        for host, runner in runners.items():
            binary = args.seeds.resolve() / f"oil-{host}"
            compiler = [*runner, binary]
            print(f"{host} sha256={hashlib.sha256(binary.read_bytes()).hexdigest()} "
                  f"--checked for {', '.join(targets)}", flush=True)
            for name, paths, expected in accepted:
                check(compiler, paths)
                for target in targets:
                    exe = tmp / f"{host}-{target}-{name}"
                    p = run(build_args(compiler, paths, exe, target))
                    assert not p.stdout and not p.stderr, p
                    image = exe.read_bytes()
                    assert images.setdefault((name, target), image) == image, (host, target, name)
                    if name.startswith("concrete-"):
                        assert image == images[name.replace("concrete-", "generic-"), target], name
                    if target == host:
                        p = run([*runner, exe])
                        assert not p.stderr and p.stdout == expected, (name, p.stderr, p.stdout[:300])
            for path, message, before in rejected:
                issue = check(compiler, [path], error=True)
                assert issue["message"].startswith(message), (message, issue)
                assert issue["byte"] == issue["combinedByte"] == len(before), issue
                assert issue["line"] == 1 + before.count(b"\n"), issue
                assert issue["column"] == len(before) - before.rfind(b"\n"), issue
                for target in targets:
                    exe = tmp / f"{host}-{target}-{path.stem}"
                    p = run(build_args(compiler, [path], exe, target), 2)
                    assert not p.stdout and message.encode() in p.stderr and not exe.exists(), p
            details(compiler, tmp)
            print(f"{host} verified {len(accepted)} programs, 256 matching layouts, "
                  f"{len(rejected)} rejections and two detailed call spans")
        if len(runners) == 2:
            print("Both Linux compilers produced identical images per target")


if __name__ == "__main__":
    main()
