"""Verify capture_end borrow boundaries on Linux and Apple silicon."""
import argparse
from collections import Counter
from itertools import accumulate
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
from generics.verify import build, hosts
from programs import cases

OVERLAP = "write overlaps borrowed slice"


def run(*args, stdin=b""):
    return subprocess.run(args, input=stdin, capture_output=True, timeout=30)


def check(compiler, source, flags=(), *, with_codes=False):
    proc = run(*compiler, "check", "--json", "--all", *flags, source)
    assert not proc.stderr, proc
    report = json.loads(proc.stdout)
    issues = report["diagnostics"]
    assert report["schema"] == "oil.check.v1" and report["ok"] is (not issues), proc
    assert proc.returncode == (2 if issues else 0), proc
    for row in issues:
        assert row["file"] == str(source) and row["combinedByte"] == row["byte"], row
        if not with_codes:
            assert row["code"] == "check", row
    if with_codes:
        return [(row["code"], row["message"], row["byte"]) for row in issues]
    return [(row["message"], row["byte"]) for row in issues]


def strip_markers(marked):
    raw = marked.encode("utf-8")
    parts = raw.split(b"@")
    sites = list(accumulate(len(p) for p in parts[:-1]))
    return b"".join(parts), sites


def build_and_run(compiler, host, source, suffix, flags, expected_error, expected_out, expected_err, expected_exit=0):
    image = source.with_suffix(f".{suffix}")
    side = source.with_suffix(f".{suffix}.map")
    mapped = host.startswith("linux-")
    maps = ["--map", side] if mapped else []
    target = ["--target", host] if mapped else []
    proc = run(*compiler, "build", "--must-use", *flags, *maps, source, "-o", image, *target)
    if expected_error is not None:
        message, byte = expected_error
        assert proc.returncode == 2 and not proc.stdout, proc
        assert proc.stderr == f"{message} {byte}\n".encode(), proc
        assert not image.exists() and not side.exists(), (image, side)
        return None
    assert proc.returncode == 0 and not proc.stdout and not proc.stderr, proc
    assert image.is_file() and side.is_file() == mapped, (image, side)
    exec_proc = run(*compiler[:-1], image)
    assert exec_proc.returncode == expected_exit, (source, expected_exit, exec_proc)
    assert exec_proc.stderr == expected_err, (source, expected_err, exec_proc.stderr)
    assert exec_proc.stdout == expected_out, (source, expected_out, exec_proc.stdout)
    return image.read_bytes(), side.read_bytes() if mapped else None


def verify_cases(compiler, host, tmp, suite, verbose, policy="--strict-borrows"):
    decisions = {}
    counts = Counter()
    for case in suite:
        before, after, _, overlaps = case.trace()
        expected_out = case.expected_stdout()
        plain_bytes, sites = strip_markers(case.marked)
        source = tmp / f"{case.name}.oil"
        source.write_bytes(plain_bytes)
        try:
            # Ordinary mode must always pass and produce the exact predicted trace.
            assert check(compiler, source) == [], case.name
            assert check(compiler, source, ("--must-use",)) == [], case.name
            plain_pair = build_and_run(
                compiler, host, source, "plain", (), None, expected_out, case.expected_stderr,
                expected_exit=case.expected_exit,
            )

            # Strict mode must agree with and without --must-use.
            strict_issues = check(compiler, source, (policy,))
            assert check(compiler, source, ("--must-use", policy)) == strict_issues, (case.name, strict_issues)

            if not case.limit:
                if overlaps:
                    assert len(sites) == 1, (case.name, sites)
                    expected = [(OVERLAP, sites[0])]
                    assert strict_issues == expected, (case.name, strict_issues, expected)
                    build_and_run(
                        compiler, host, source, "strict", (policy,), expected[0],
                        expected_out, case.expected_stderr, expected_exit=case.expected_exit,
                    )
                    verdict = "rejected"
                else:
                    assert not sites and not strict_issues, (case.name, sites, strict_issues)
                    strict_pair = build_and_run(
                        compiler, host, source, "strict", (policy,), None,
                        expected_out, case.expected_stderr, expected_exit=case.expected_exit,
                    )
                    assert strict_pair == plain_pair, (case.name, "strict/plain image or map mismatch")
                    verdict = "stable"
            else:
                assert overlaps and sites, (case.name, overlaps, sites)
                if strict_issues:
                    assert len(strict_issues) == 1, (case.name, strict_issues)
                    msg, byte = strict_issues[0]
                    assert msg == OVERLAP and byte in sites, (case.name, strict_issues, sites)
                    build_and_run(
                        compiler, host, source, "strict", (policy,), strict_issues[0],
                        expected_out, case.expected_stderr, expected_exit=case.expected_exit,
                    )
                    verdict = "limit-protected"
                else:
                    strict_pair = build_and_run(
                        compiler, host, source, "strict", (policy,), None,
                        expected_out, case.expected_stderr, expected_exit=case.expected_exit,
                    )
                    assert strict_pair == plain_pair, (case.name, "strict/plain image or map mismatch")
                    verdict = "limit"
        except Exception:
            print(host, case.name, source.read_text(encoding="utf-8"), sep="\n", file=sys.stderr)
            raise

        counts[verdict] += 1
        decisions[case.name] = (verdict, tuple(strict_issues), before, after)
        if verbose:
            detail = f" {strict_issues[0]}" if strict_issues else ""
            print(f"{host} {case.name:34} {verdict:15} {before!r} -> {after!r}{detail}")
    return decisions, counts


def verify_ownership_captures(compiler, host, tmp, verbose, policy="--strict-borrows"):
    # Pin transfer.capture-1, transfer.capture-2 and transfer.capture-3 directly
    # from ownership-probes/programs.py with exact capture_end byte offsets.
    programs = runpy.run_path(str(HERE.parent / "ownership-probes/programs.py"))
    want = {"transfer.capture-1", "transfer.capture-2", "transfer.capture-3"}
    found = {}
    for case in programs["cases"]():
        if case.name not in want:
            continue
        marked = case.program()
        # Keep only the @ immediately before capture_end() for overlapping cases.
        plain = marked.replace("@", "")
        trace = case.trace()
        changed = trace[:4] != trace[4:8]
        source = tmp / f"{case.name}.oil"
        source.write_text(plain, encoding="utf-8")
        assert check(compiler, source) == [], case.name
        assert check(compiler, source, ("--must-use",)) == [], case.name
        plain_pair = build_and_run(compiler, host, source, "plain", (), None, trace, b"")
        strict_issues = check(compiler, source, (policy,))
        assert check(compiler, source, ("--must-use", policy)) == strict_issues, (case.name, strict_issues)
        if changed:
            site = plain.index("capture_end()")
            assert strict_issues == [(OVERLAP, site)], (case.name, strict_issues, site)
            build_and_run(compiler, host, source, "strict", (policy,), (OVERLAP, site), trace, b"")
            verdict = "rejected"
        else:
            assert strict_issues == [], (case.name, strict_issues)
            strict_pair = build_and_run(compiler, host, source, "strict", (policy,), None, trace, b"")
            assert strict_pair == plain_pair, case.name
            verdict = "stable"
        found[case.name] = (verdict, tuple(strict_issues), trace[:4], trace[4:8])
        if verbose:
            detail = f" {strict_issues[0]}" if strict_issues else ""
            print(f"{host} {case.name:34} {verdict:15} {trace[:4]!r} -> {trace[4:8]!r}{detail}")
    assert set(found) == want, found
    return found


def verify_recovery(compiler, tmp, policy="--strict-borrows"):
    # An unfinished capture in a rejected function must not leak into the next
    # function, and effect errors on capture primitives must not break a later
    # strict capture_end overlap diagnostic.
    source = """fn value(r: result) -> u64 needs { native } {
    match r { ok(n) { n } err(e) { 0 } }
}
fn broken() -> bool needs { native, stdout } {
    let b = value(capture_begin(2, 1));
    write("!");
    0
}
fn clean_after_broken() -> unit needs { native, stdout } {
    borrow v = packed_slice(14, 4);
    let _discard_e = capture_end();
}
fn missing_native() -> unit needs { stdout } {
    let _discard_b = capture_begin(2, 1);
}
fn missing_stdout() -> unit needs { native } {
    let _discard_e = capture_end();
}
fn main() -> unit needs { native, stdout } {
    borrow v = packed_slice(14, 4);
    let b = value(capture_begin(2, 1));
    write("!");
    let n = value(capture_end());
}
"""
    path = tmp / "recovery.oil"
    path.write_text(source, encoding="utf-8")
    base = [
        ("check", "return type mismatch", source.index("broken(")),
        ("effect", "missing effect", source.index("capture_begin(2, 1);", source.index("missing_native"))),
        ("effect", "missing effect", source.index("capture_end();", source.index("missing_stdout"))),
    ]
    strict_expected = [*base, ("check", OVERLAP, source.rindex("capture_end()"))]
    for strict in ((), (policy,)):
        expected = strict_expected if strict else base
        for extra in ((), ("--must-use",)):
            actual = check(compiler, path, flags=strict + extra, with_codes=True)
            assert actual == expected, (strict + extra, actual, expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    parser.add_argument("--verbose", action="store_true", help="print every case decision and trace")
    parser.add_argument("--exact", action="store_true", help="also fail on any accepted limit probe")
    parser.add_argument("--emit", metavar="NAME", help="print one standalone Oil program and exit")
    parser.add_argument("--checked", action="store_true", help="use the checked profile for the strict half")
    args = parser.parse_args()
    policy = "--checked" if args.checked else "--strict-borrows"

    suite = list(cases())
    assert len({c.name for c in suite}) == len(suite), "duplicate case names"

    if args.emit:
        for case in suite:
            if case.name == args.emit:
                plain, _ = strip_markers(case.marked)
                sys.stdout.buffer.write(plain)
                return
        parser.error("unknown case, use --verbose to see case names")

    runners, _ = hosts()
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)

    reference = None
    last_limits = 0
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            darwin = host == "macos-arm64"
            directory = args.compilers or (BOOT / "seeds" if darwin else tmp)
            stage = directory.resolve() / f"oil-{host}"
            if not args.compilers and not darwin:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            decisions, counts = verify_cases(compiler, host, tmp, suite, args.verbose, policy)
            owned = verify_ownership_captures(compiler, host, tmp, args.verbose, policy)
            verify_recovery(compiler, tmp, policy)
            combined = {**decisions, **owned}
            print(
                f"{host} verified {counts['rejected']} exact rejections, {counts['stable']} untouched controls, "
                f"3 ownership capture probes, diagnostic recovery, "
                f"{counts['limit-protected']} protected and {counts['limit']} documented limit probes",
                flush=True,
            )
            if reference is not None:
                for name, result in combined.items():
                    assert result == reference[name], (name, reference[name], result)
                print("Both Linux compilers agreed on diagnostics and executable traces", flush=True)
            reference = combined
            last_limits = counts["limit"]
    if args.exact and last_limits:
        raise SystemExit(f"{last_limits} limit probes accepted mutations of live loans")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    main()
