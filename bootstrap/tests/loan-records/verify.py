"""Measure record-routed writes observed through live loans on Linux."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
from generics.verify import build, hosts
from programs import ORIGIN, cases


def run(*args):
    return subprocess.run(args, input=b"", capture_output=True, timeout=20)


def check(compiler, source, *flags):
    proc = run(*compiler, "check", "--json", "--all", *flags, source)
    assert not proc.stderr, proc
    report = json.loads(proc.stdout)
    rows = report["diagnostics"]
    assert report["schema"] == "oil.check.v1" and report["ok"] is (not rows), proc
    assert proc.returncode == (2 if rows else 0), proc
    if rows:
        issue, = rows
        assert issue["code"] == "check" and issue["file"] == str(source), issue
        assert issue["combinedByte"] == issue["byte"], issue
        return issue["message"], issue["byte"]


def execute(compiler, host, source, expected, strict, policy="--strict-borrows"):
    flags = [policy] if strict else []
    issue = check(compiler, source, *flags)
    assert issue == check(compiler, source, "--must-use", *flags), (source, issue)
    assert strict or not issue, (source, issue)
    image = source.with_suffix(".strict" if strict else ".ordinary")
    target = ["--target", host] if host.startswith("linux-") else []
    proc = run(*compiler, "build", *flags, source, "-o", image, *target)
    if issue:
        message, byte = issue
        assert proc.returncode == 2 and not proc.stdout and not image.exists(), proc
        assert proc.stderr == f"{message} {byte}\n".encode(), proc
        return issue, None
    assert proc.returncode == 0 and not proc.stdout and not proc.stderr, proc
    result = run(*compiler[:-1], image)
    assert result.returncode == 0 and not result.stderr and result.stdout == expected, (result, expected)
    return None, result.stdout


def classify(case, site, changed, issue):
    if case.required:
        assert changed and issue == (case.required, site), (case.name, issue, site)
        return "tracked"
    if case.shared:
        assert not changed and issue in (None, (ORIGIN, site)), (case.name, issue, site)
        return "conservative" if issue else "stable"
    if not changed:
        assert issue is None, ("disjoint control rejected", case.name, issue)
        return "stable"
    if not issue:
        return "gap"
    message, byte = issue
    assert byte == site, (case.name, issue, site)
    assert any(word in message.lower() for word in ("borrow", "loan", "overlap", "alias")), issue
    return "protected"


def verify(compiler, host, tmp, programs, verbose, policy="--strict-borrows"):
    decisions = {}
    counts = Counter()
    for case in programs:
        prefix, suffix = case.marked.split("@")
        source = tmp / f"{case.name}.oil"
        source.write_text(prefix + suffix, encoding="ascii")
        try:
            expected = case.trace()
            _, trace = execute(compiler, host, source, expected, False)
            issue, checked = execute(compiler, host, source, expected, True, policy)
            n = len(case.loan)
            before, after = trace[:n], trace[n:2*n]
            verdict = classify(case, len(prefix), before != after, issue)
        except Exception:
            print(host, case.name, source.read_text(), sep="\n", file=sys.stderr)
            raise
        decisions[case.name] = (issue, trace, checked)
        counts[verdict] += 1
        if verbose:
            detail = f" {issue}" if issue else ""
            print(f"{host} {case.name:30} {verdict:12} {before!r} -> {after!r}{detail}")
    print(f"{host} {len(programs)} ordinary executions, {counts['stable']} stable controls, "
          f"{counts['conservative']} conservative rejections, {counts['tracked']} required rejections, "
          f"{counts['gap']} accepted mutations, {counts['protected']} newly protected", flush=True)
    return decisions, counts["gap"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux compiler hosts")
    parser.add_argument("--verbose", action="store_true", help="show observations and diagnostics")
    parser.add_argument("--exact", action="store_true", help="fail on any strict acceptance changing a loan")
    parser.add_argument("--emit", metavar="NAME", help="print one standalone Oil program and exit")
    args = parser.parse_args()
    programs = list(cases())
    assert len({c.name for c in programs}) == len({c.marked for c in programs}) == len(programs)
    if args.emit:
        for case in programs:
            if case.name == args.emit:
                print(case.marked.replace("@", ""), end="")
                return
        parser.error("unknown case, use --verbose to see the names")
    if not sys.platform.startswith("linux"):
        parser.error("requires Linux x64 or ARM64")
    runners, _ = hosts()
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)
    reference = None
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            results, gaps = verify([*runner, stage], host, tmp, programs, args.verbose)
            if reference is not None:
                for name, decision in results.items():
                    assert decision == reference[name], (name, decision, reference[name])
                print("Both Linux hosts agreed on diagnostics and executable traces")
            reference = results
    if args.exact and gaps:
        raise SystemExit(f"{gaps} accepted mutations of live loans")


if __name__ == "__main__":
    main()
