"""Compare literal workspace loans with oloan and both Linux borrow modes."""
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
from programs import DATA, cases, program

SOURCES = [BOOT / "tools" / tool / (name + ".oil") for tool, names in (
    ("oindex", "scan declarations links buffer"),
    ("olint", "builtins"),
    ("oloan", "scopes views report writes capture analysis main"),
) for name in names.split()]


def run(*args, stdin=b""):
    return subprocess.run(args, input=stdin, capture_output=True, timeout=30)


def check(compiler, *sources, flags=()):
    proc = run(*compiler, "check", "--json", "--all", *flags, *sources)
    assert not proc.stderr, proc
    report = json.loads(proc.stdout)
    issues = report["diagnostics"]
    assert report["schema"] == "oil.check.v1" and report["ok"] is (not issues), proc
    assert proc.returncode == (2 if issues else 0), proc
    return issues


def write_batch(path, batch):
    source = program(batch)
    path.write_text(source, encoding="ascii")
    sites = {}
    pos = 0
    for c in batch:
        loan = source.index("borrow v =", pos) + len("borrow ")
        pos = source.index(c.op + "(", loan)
        sites[pos] = c, loan
    return source, sites


def analyze(tool, path, source, sites):
    proc = run(*tool, "--json", path)
    expected = {p: pair for p, pair in sites.items() if pair[0].overlap}
    assert proc.returncode == int(bool(expected)) and not proc.stderr, proc
    doc = json.loads(proc.stdout)
    rows = doc["diagnostics"]
    assert doc["schema"] == "oil.loan.v1" and doc["ok"] is True, doc
    assert doc["loans"] == len(sites) and doc["unknowns"] == 0, doc
    assert doc["status"] == ("conflict" if expected else "clear"), doc
    assert doc["count"] == doc["conflicts"] == len(rows), doc
    actual = [d["byte"] for d in rows]
    if actual != list(expected):
        missing = [c.name for p, (c, _) in expected.items() if p not in actual]
        extra = [d for d in rows if d["byte"] not in expected]
        raise AssertionError(f"oloan missing {missing}, extra {extra}, sites {actual}")
    for d in rows:
        pos = d["byte"]
        c, loan = expected[pos]
        assert d["kind"] == "conflict" and d["code"] == "write-during-borrow", (c, d)
        assert d["evidence"] == "packed-overlap" and d["argument"] == 1, (c, d)
        assert d["file"] == 0 and d["combinedByte"] == pos and d["endByte"] == pos + len(c.op), (c, d)
        assert d["borrow"]["byte"] == d["root"]["byte"] == loan, (c, d)
        arg = f"packed_slice({c.dest}, {c.count})" if c.op == "slice_put" else str(c.dest)
        start = source.index("(", pos) + 1
        assert d["argumentSpan"] == [start, start + len(arg)], (c, d)


def execute(runner, image, batch):
    data = b"".join(DATA[:c.count] for c in batch if c.op == "packed_read")
    proc = run(*runner, image, stdin=data)
    cursor = 0
    for c in batch:
        expected = c.trace()
        actual = proc.stdout[cursor:cursor + len(expected)]
        assert actual == expected, (c.name, actual, expected, proc.returncode, proc.stderr, c.function())
        cursor += len(expected)
        n = len(c.loan)
        yield c.name, ("gap" if actual[:n] != actual[n:2*n] else "stable", actual)
    assert proc.returncode == 0 and not proc.stderr and cursor == len(proc.stdout), proc


def compare(compiler, target, path, batch, sites, strict):
    flags = ("--strict-borrows",) if strict else ()
    mode = "strict" if strict else "ordinary"
    original = path
    decisions = {}
    while batch:
        issues = check(compiler, path, flags=flags)
        assert check(compiler, path, flags=("--must-use", *flags)) == issues, issues
        image = original.with_suffix(f".{mode}-{len(batch)}")
        proc = run(*compiler, "build", "--must-use", *flags, path, "-o", image, "--target", target)
        if not issues:
            assert proc.returncode == 0 and not proc.stdout and not proc.stderr, proc
            decisions.update(execute(compiler[:-1], image, batch))
            break

        # Accept new protections only at the offending write. Recheck every
        # remaining function, including those beyond --all's diagnostic cap.
        assert proc.returncode == 2 and not proc.stdout and not image.exists(), proc
        assert proc.stderr == f"{issues[0]['message']} {issues[0]['byte']}\n".encode(), proc
        for d in issues:
            assert d["file"] == str(path) and d["byte"] == d["combinedByte"] and d["byte"] in sites, d
            c, _ = sites[d["byte"]]
            assert c.overlap and c.name not in decisions, (c, d)
            assert any(w in d["message"].lower() for w in ("borrow", "loan", "overlap", "alias")), d
            decisions[c.name] = "protected", d["message"]
        batch = [c for c in batch if c.name not in decisions]
        if batch:
            path = original.with_suffix(f".{mode}-{len(batch)}.oil")
            _, sites = write_batch(path, batch)
    return decisions


def verify(compiler, target, tmp, probes, verbose):
    tool = tmp / "oloan"
    flags = ("--must-use", "--strict-borrows")
    issues = check(compiler, *SOURCES, flags=flags)
    assert not issues, issues
    proc = run(*compiler, "build", *flags, *SOURCES, "-o", tool, "--target", target)
    assert proc.returncode == 0 and not proc.stdout and not proc.stderr, proc
    ordinary, strict = {}, {}
    for i in range(0, len(probes), 128):
        batch = probes[i:i+128]
        path = tmp / f"cases-{i}.oil"
        source, sites = write_batch(path, batch)
        analyze([*compiler[:-1], tool], path, source, sites)
        ordinary.update(compare(compiler, target, path, batch, sites, False))
        strict.update(compare(compiler, target, path, batch, sites, True))
    if verbose:
        for c in probes:
            verdict, trace = strict[c.name]
            n = len(c.loan)
            detail = trace if verdict == "protected" else f"{trace[:n]!r} -> {trace[n:2*n]!r}"
            print(target, c.name, verdict, detail)
    assert len(ordinary) == len(strict) == len(probes)
    overlaps = sum(c.overlap for c in probes)
    plain = Counter(v for v, _ in ordinary.values())
    counts = Counter(v for v, _ in strict.values())
    print(f"{target} {len(probes)} loans, oloan matched {overlaps} conflicts and "
          f"{len(probes) - overlaps} clear controls. Ordinary observed {plain['gap']} mutations. "
          f"Strict observed {counts['gap']} accepted mutations, {counts['protected']} protected, "
          f"{counts['stable']} stable.", flush=True)
    return ordinary, strict


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    parser.add_argument("--verbose", action="store_true", help="print strict decisions and loan samples")
    parser.add_argument("--exact", action="store_true", help="fail on any strict acceptance changing a loan")
    parser.add_argument("--emit", metavar="NAME", help="print a standalone Oil case and exit")
    args = parser.parse_args()
    probes = sorted(cases(), key=lambda c: (c.op, c.overlap))
    assert len({c.name for c in probes}) == len(probes)
    operations = {"packed_set", "packed_put_word", "put_cell", "packed_copy",
                  "packed_read", "packed_remove", "slice_put"}
    for overlap in (False, True):
        assert {c.op for c in probes if c.overlap == overlap} == operations
    if args.emit:
        for c in probes:
            if c.name == args.emit:
                print(program([c]), end="")
                return
        parser.error("unknown case, see --verbose for names")
    if not sys.platform.startswith("linux"):
        parser.error("requires Linux x64 or ARM64")
    runners, _ = hosts()
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)
    reference = None
    with tempfile.TemporaryDirectory() as folder:
        for target, runner in runners.items():
            tmp = Path(folder) / target
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{target}"
            if not args.compilers:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, target)
            results = verify([*runner, stage], target, tmp, probes, args.verbose)
            if reference is not None:
                assert results == reference, "Linux targets disagree"
                print("Both Linux targets agreed on compiler decisions and traces")
            reference = results
    gaps = sum(v == "gap" for v, _ in results[1].values())
    if args.exact and gaps:
        raise SystemExit(f"{gaps} strict acceptances changed borrowed bytes")


if __name__ == "__main__":
    main()
