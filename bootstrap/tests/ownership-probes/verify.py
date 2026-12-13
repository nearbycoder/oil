"""Compare strict admission with writes observed by live Oil loans."""
import argparse
from collections import Counter
from itertools import accumulate
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
from generics.verify import build, hosts
from programs import cases


# The remaining gaps at ce202e53. A missing case must not turn an exact
# verification green, even if another case replaces it in the same family.
REGRESSIONS = {
    "transfer.capture-1", "transfer.capture-2", "indirect.deferred-15",
    "payload.record-15", "payload.enum-15", "payload.guard-15", "slice.result-overlap",
}


def run(*args, stdin=b""):
    return subprocess.run(args, input=stdin, capture_output=True, timeout=20)


def check(compiler, source, *flags):
    proc = run(*compiler, "check", "--json", *flags, source)
    assert not proc.stderr, proc
    report = json.loads(proc.stdout)
    rows = report["diagnostics"]
    assert report["schema"] == "oil.check.v1" and report["ok"] is (not rows), proc
    assert proc.returncode == (2 if rows else 0), proc
    if rows:
        issue, = rows
        assert issue["file"] == str(source) and issue["byte"] == issue["combinedByte"], issue
        return issue["message"], issue["byte"]


def execute(compiler, host, source, case, strict, policy="--strict-borrows"):
    flags = [policy] if strict else []
    issue = check(compiler, source, *flags)
    assert strict or not issue, (case.name, issue)
    assert issue == check(compiler, source, "--must-use", *flags), (case.name, issue)
    image = source.with_suffix(".strict" if strict else ".plain")
    target = ["--target", host] if host.startswith("linux-") else []
    proc = run(*compiler, "build", *flags, source, "-o", image, *target)
    if issue:
        message, byte = issue
        assert proc.returncode == 2 and not proc.stdout and not image.exists(), proc
        assert proc.stderr == f"{message} {byte}\n".encode(), proc
        return issue, None
    assert proc.returncode == 0 and not proc.stdout and not proc.stderr, proc
    result = run(*compiler[:-1], image, stdin=case.stdin)
    assert result.returncode == 0 and not result.stderr, result
    assert result.stdout == case.trace(), (case.name, case.trace(), result)
    return None, result.stdout


def classify(case, marked, trace, issue):
    changed = trace[:4] != trace[4:8]
    sites = list(accumulate(len(part) for part in marked.encode().split(b"@")[:-1]))
    assert sites
    if case.reject:
        # The final marker is the caller for interprocedural conflicts.
        assert changed and issue == (case.reject, sites[-1]), (case.name, issue)
        return "tracked"
    if not changed:
        assert not issue, (case.name, issue)
        return "stable"
    if not issue:
        return "gap"
    # New protection is welcome. A syntax, type or unrelated error is not.
    message, byte = issue
    assert byte in sites, (case.name, issue, sites)
    assert any(word in message.lower() for word in ("borrow", "alias", "overlap", "loan")), issue
    return "protected"


def check_batch(compiler, host, tmp, programs, policy):
    # Repeated private helper names and different orders exercise recovery
    # after each failed body. Each writer is marked after its helper.
    sources = []
    expected = {}
    for case in programs:
        if case.name not in REGRESSIONS:
            continue
        name = f"observe{len(sources)}"
        text = case.program().replace("fn ", "private fn ")
        text = text.replace("private fn main()", f"fn {name}()")
        path = tmp / f"{name}.oil"
        path.write_text(text.replace("@", ""))
        expected[str(path)] = len(text.rsplit("@", 1)[0].replace("@", "").encode())
        sources.append(path)
    entry = tmp / "entry.oil"
    calls = "".join(f"{p.stem}();" for p in sources)
    entry.write_text("fn main() -> unit needs {native, stdout} {" + calls + "}\n")
    for order in ([entry, *sources], [*reversed(sources), entry]):
        for strict in (False, True):
            flags = [policy] if strict else []
            proc = run(*compiler, "check", "--json", "--all", "--must-use", *flags, *order)
            assert not proc.stderr and proc.returncode == (2 if strict else 0), proc
            report = json.loads(proc.stdout)
            rows = [(d["file"], d["byte"], d["message"]) for d in report["diagnostics"]]
            wanted = [(str(p), expected[str(p)], "write overlaps borrowed slice")
                      for p in order if strict and p != entry]
            assert report["ok"] is (not strict) and rows == wanted, (rows, wanted)
    print(f"{host} --all recovered all seven diagnostics in both file orders")


def verify(compiler, host, tmp, programs, verbose, policy="--strict-borrows"):
    decisions = {}
    counts = Counter()
    mutations = set()
    for case in programs:
        marked = case.program()
        source = tmp / f"{case.name}.oil"
        source.write_text(marked.replace("@", ""))
        try:
            _, trace = execute(compiler, host, source, case, False)
            issue, checked = execute(compiler, host, source, case, True, policy)
            verdict = classify(case, marked, trace, issue)
        except Exception:
            print(host, case.name, source.read_text(), sep="\n", file=sys.stderr)
            raise
        counts[verdict] += 1
        if verdict in ("gap", "protected"):
            mutations.add(case.name)
        decisions[case.name] = (issue, trace, checked)
        if verbose or verdict == "protected":
            detail = f" {issue}" if issue else ""
            print(f"{host} {case.name:25} {verdict:9} {trace[:4]!r} -> {trace[4:8]!r}{detail}")
    if missing := REGRESSIONS - mutations:
        raise SystemExit(f"{host} missing ordinary mutations: {sorted(missing)}")
    if counts["stable"] < 37 or counts["tracked"] < 4 or len(mutations) < 46:
        raise SystemExit(f"{host} incomplete coverage: {dict(counts)}")
    print(f"{host} {len(programs)} ordinary executions, {counts['stable']} stable controls, "
          f"{counts['tracked']} required strict rejections, "
          f"{counts['gap']} accepted mutations, {counts['protected']} newly protected probes", flush=True)
    return decisions, counts["gap"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged native compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    parser.add_argument("--verbose", action="store_true", help="show every verdict and pair of samples")
    parser.add_argument("--exact", action="store_true", help="also fail on any accepted mutation")
    parser.add_argument("--emit", metavar="NAME", help="print one standalone program and exit")
    parser.add_argument("--checked", action="store_true", help="use the checked profile for the strict half")
    args = parser.parse_args()
    policy = "--checked" if args.checked else "--strict-borrows"
    programs = list(cases())
    assert len({c.name for c in programs}) == len({c.program() for c in programs}) == len(programs)
    if args.emit:
        for case in programs:
            if case.name == args.emit:
                print(case.program().replace("@", ""), end="")
                return
        parser.error("unknown case, use --verbose to see the names")
    if not __debug__:
        parser.error("run with Python assertions enabled")
    runners, _ = hosts()
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)
    reference = None
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            darwin = host == "macos-arm64"
            directory = args.compilers or (BOOT / "seeds" if darwin else tmp)
            stage = directory.resolve() / f"oil-{host}"
            if not args.compilers and not darwin:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            results, gaps = verify([*runner, stage], host, tmp, programs, args.verbose, policy)
            if args.exact and not gaps:
                check_batch([*runner, stage], host, tmp, programs, policy)
            if reference is not None:
                for name, result in results.items():
                    assert result == reference[name], (name, reference[name], result)
                print("Both Linux compilers agreed on diagnostics and executable traces")
            reference = results
    if args.exact and gaps:
        raise SystemExit(f"{gaps} accepted mutations of live loans")


if __name__ == "__main__":
    main()
