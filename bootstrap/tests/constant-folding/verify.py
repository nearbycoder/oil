"""Compare native constant evaluation, literal peers and Python integers."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import cases
from generics.verify import hosts


def run(args, statuses=(0,)):
    p = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    assert p.returncode in statuses, p
    return p


def check(compiler, path, statuses=(0,), flags=()):
    p = run([*compiler, "check", "--json", *flags, path], statuses)
    assert not p.stderr, p
    report = json.loads(p.stdout)
    assert report["schema"] == "oil.check.v1" and report["ok"] is (p.returncode == 0), report
    assert (report["diagnostics"] == []) == report["ok"], report
    return report


def diagnostic(path, before, message, code="range", base=0):
    return dict(file=str(path), code=code, message=message,
                byte=len(before), combinedByte=base + len(before),
                line=1 + before.count(b"\n"), column=len(before) - before.rfind(b"\n"))


def reject(compiler, targets, folder, case):
    root = folder / "main.oil"
    path, base = root, 0
    before, after = case.marked.encode().split(b"@")
    if case.imported:
        root.write_bytes(b"use bad;\nfn main()->unit{}")
        path = folder / "bad.oil"
        base = root.stat().st_size + 1
    elif b"fn main(" not in before:
        after += b"\nfn main()->unit{}"
    path.write_bytes(before + after)
    expected = diagnostic(path, before, case.message, case.code, base)
    report = check(compiler, root, (2,))
    assert report["diagnostics"] == [expected], (report, expected, before[-50:], after[:50])
    exe, mapping = folder / "bad", folder / "bad.map"
    for target in targets:
        p = run([*compiler, "build", "--map", mapping, root, "-o", exe, "--target", target], (2,))
        assert not p.stdout and p.stderr == f"{case.message} {base+len(before)}\n".encode(), p
        assert not exe.exists() and not mapping.exists(), (case.message, target)


def accepted(compiler, host, targets, runners, folder, images, program):
    expected = "".join(f"{n}\n" for n in program.output).encode()
    for variant, files in [("expressions", program.files), ("literals", {"main": program.literal})]:
        for name, text in files.items():
            (folder / f"{name}.oil").write_bytes(text.encode())
        root = folder / "main.oil"
        report = check(compiler, root)
        size = sum(len(s.encode()) + 1 for s in files.values()) - 1
        assert report["sourceBytes"] == size, (program.name, report)
        if program.name == "flat" and variant == "expressions":
            assert report["tokenSlots"] == 1048576, report
        for target in targets:
            exe = folder / "app"
            p = run([*compiler, "build", root, "-o", exe, "--target", target])
            assert not p.stdout and not p.stderr, p
            data = exe.read_bytes()
            if target == host:
                assert len(data) == report["imageBytes"], report
            key = (program.name, target)
            assert images.setdefault(key, data) == data, (key, host, variant)
            if target in runners:
                p = run([*runners[target], exe])
                assert not p.stderr, p
                if p.stdout != expected:
                    lines = zip(p.stdout.splitlines(), expected.splitlines())
                    bad = next(((i, a, b) for i, (a, b) in enumerate(lines, 1) if a != b), None)
                    raise AssertionError((key, host, variant, bad, len(p.stdout), len(expected)))
            exe.unlink()


def precision(compiler, folder):
    # singletons() checked constants, bounds and runtime values. Ask for
    # exact inline returns in batches below --all's 32-error cap.
    rows = cases.small()
    misses = []
    path = folder / "proof.oil"
    for start in range(0, len(rows), 30):
        source = b""
        locations = {}
        for i, (op, text, n) in enumerate(rows[start:start+30]):
            at = source + b"fn "
            issue = diagnostic(path, at, "return outside declared range")
            locations[len(at)] = (issue, op, text)
            source += f"fn f{i}()->u64[{n}..={n}]{{{text}}}\n".encode()
        path.write_bytes(source + b"fn main()->unit{}")
        report = check(compiler, path, (0, 2), ("--all",))
        for actual in report["diagnostics"]:
            expected, op, text = locations.pop(actual["byte"])
            assert actual == expected and op in "%&^|", (actual, expected, text)
            misses.append((op, text))
    counts = Counter(op for op, _ in misses)
    # Allow improvements without masking regressions in another operator.
    for op, limit in {"%": 21, "&": 49, "^": 63, "|": 38}.items():
        assert counts[op] <= limit, (op, counts)
    print(f"  Exact returns proved for {len(rows)-len(misses)}/{len(rows)} expressions. "
          f"Misses by operator {dict(counts)}")
    # controls() also runs the identical division with a named divisor.
    before = b"fn f()->u64{1"
    path.write_bytes(before + b"/(3%2)} fn main()->unit{}")
    issues = check(compiler, path, (0, 2))["diagnostics"]
    if issues:
        assert issues == [diagnostic(path, before, "possible division by zero")], issues
        print("  Inline 1/(3%2) loses the nonzero proof retained by the named divisor")
    return misses, issues


def verify(folder, args):
    runners, targets = hosts()
    if "linux-x64" not in targets:
        raise SystemExit("Need Linux x64 or Linux ARM64")
    if args.both and len(runners) != 2:
        raise SystemExit("Set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64 for --both")
    programs = list(cases.programs(args.graph_seed))
    failures = list(cases.failures())
    assert all("const " not in p.literal for p in programs)
    assert len({p.name for p in programs}) == len(programs)
    assert len({f.marked for f in failures}) == len(failures)
    images = {}
    baseline = None
    for host, runner in runners.items():
        compiler = [*runner, args.directory.resolve() / f"oil-{host}"]
        print(f"Testing {host} with targets {', '.join(targets)}", flush=True)
        for program in programs:
            try:
                accepted(compiler, host, targets, runners, folder, images, program)
            except AssertionError as error:
                raise AssertionError((host, program.name)) from error
        for case in failures:
            try:
                reject(compiler, targets, folder, case)
            except AssertionError as error:
                pos = case.marked.index("@")
                raise AssertionError((host, case.message, case.marked[max(0, pos-60):pos+60])) from error
        misses = precision(compiler, folder)
        if baseline is not None:
            assert misses == baseline, host
        baseline = misses
        print(f"  {len(programs)} literal pairs, {sum(len(p.output) for p in programs)} "
              f"output values, {len(failures)} rejections verified", flush=True)
    print(f"Verified {len(images)} distinct program/target pairs. Executed {', '.join(runners)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=HERE.parents[1] / "seeds",
                        help="compiler directory (default: checked-in seeds)")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    parser.add_argument("--graph-seed", type=int, default=0xC0FFEE,
                        help="integer seed for the shared graph (default: 12648430)")
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp), parser.parse_args())
