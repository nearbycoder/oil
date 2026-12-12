"""Compare generated paths with the native Oil result checker on Linux."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
from generics.verify import build, hosts
from model import predict
from programs import FAMILIES, HEADER


def check(compiler, path, *flags):
    p = subprocess.run([*compiler, "check", "--json", "--all", *flags, path],
                       capture_output=True, timeout=30)
    assert not p.stderr and p.stdout.count(b"\n") == 1, p
    report = json.loads(p.stdout)
    rows = report["diagnostics"]
    assert report["schema"] == "oil.check.v1" and report["ok"] is (not rows), p
    assert p.returncode == (2 if rows else 0), p
    return rows


def expect(row, path, line, start, column, context):
    wanted = dict(code="discarded-result", file=str(path), line=line, column=column,
                  byte=start + column - 1, combinedByte=start + column - 1)
    if not row or any(row.get(key) != value for key, value in wanted.items()):
        raise AssertionError(f"{context}\nExpected {wanted}\nReceived {row}")


def program(cases):
    return HEADER + "".join(case.source + "\n" for case in cases) + "fn main()->unit{}\n"


def compare(compiler, path, cases):
    # --all reports one diagnostic per body, at most 32. One case per
    # line lets us identify both missed drops and unexpected rejections.
    path.write_text(program(cases))
    for flags in [(), ("--strict-borrows",)]:
        rows = check(compiler, path, "--must-use", *flags)
        by_line = {row["line"]: row for row in rows}
        assert len(rows) == len(by_line), rows
        start = len(HEADER)
        for line, case in enumerate(cases, HEADER.count("\n") + 1):
            row = by_line.pop(line, None)
            context = f"{compiler} --must-use {flags}\n{case.source}\nUnread witnesses {case.missing}"
            if case.valid:
                if row:
                    raise AssertionError(f"{context}\nUnexpected {row}")
            else:
                expect(row, path, line, start, case.offset + 1, context)
            start += len(case.source) + 1
        assert not by_line, by_line


def matrix(compiler, tmp, host):
    path = tmp / "matrix.oil"
    accepted = []
    signatures = set()
    for family in FAMILIES:
        cases = [predict(f"{family.__name__}{i}", *args) for i, args in enumerate(family())]
        for case in cases:
            # Ignore the generated function name when counting unique cases.
            signature = case.source[case.source.index("("):]
            assert signature not in signatures, case.source
            signatures.add(signature)
        good = [case for case in cases if case.valid]
        assert 0 < len(good) < len(cases), family.__name__
        # A malformed generator or borrow conflict must never pass as a drop.
        path.write_text(program(cases))
        for flags in [(), ("--strict-borrows",)]:
            rows = check(compiler, path, *flags)
            if rows:
                source = path.read_text().splitlines()[rows[0]["line"] - 1]
                raise AssertionError(f"Baseline check {flags} failed\n{source}\n{rows[0]}")
        for i in range(0, len(cases), 32):
            compare(compiler, path, cases[i:i + 32])
        accepted.extend(good)
        print(f"{host} {family.__name__}  {len(good)} accepted, {len(cases) - len(good)} rejected")

    # Compile all positive cases together as an additional check on
    # acceptance and erasure outside diagnostic collection mode.
    path.write_text(program(accepted))
    plain, checked = tmp / "plain", tmp / "checked"
    build(compiler, path, plain, host)
    p = subprocess.run([*compiler, "build", "--must-use", "--strict-borrows", path,
                        "-o", checked, "--target", host], capture_output=True, timeout=30)
    assert p.returncode == 0 and not p.stdout and not p.stderr, p
    assert plain.read_bytes() == checked.read_bytes()
    print(f"{host} matched {len(signatures)} functions in both modes. "
          f"Builds of all {len(accepted)} accepted functions were byte-identical.")


def precision(compiler, tmp, host):
    # These cases ask a different question: can the checker prove a
    # concrete, unconditional read beyond its bounded flow model?
    probes = {
        "boolAlias": "let b=true;if b{READ}",
        "optionAlias": "let o=some(1);match o{some(v){READ}none{}}",
        "emptyFold": "match (fold i in range(0) with s=ok(1){s}){ok(v){READ}err(e){}}",
        "enumTag": "match Event.A(true){Event.A(x){READ}Event.B(y){}}",
    }
    lines = ["enum Event{A(bool),B(bool)}",
             'fn mark(r:result,id:u64)->unit needs{stdout}{print(id);'
             'match r{ok(x){print("ok")}err(e){print("err")}}}']
    calls = []
    expected = ""
    for i, (name, body) in enumerate(probes.items()):
        lines.append(f"fn {name}(r:result)->unit needs{{stdout}}"
                     "{" + body.replace("READ", f"mark(r,{i})") + "}")
        calls.append(f"{name}(ok(0));{name}(err(0));")
        expected += f"{i}\nok\n{i}\nerr\n"
    lines.append("fn main()->unit needs{stdout}{" + "".join(calls) + "}")
    path, image = tmp / "precision.oil", tmp / "probes"
    path.write_text("\n".join(lines))
    build(compiler, path, image, host)
    p = subprocess.run([*compiler[:-1], image], capture_output=True, timeout=15)
    assert p.returncode == 0 and not p.stderr and p.stdout == expected.encode(), p
    rows = check(compiler, path, "--must-use")
    assert rows == check(compiler, path, "--strict-borrows", "--must-use")
    assert len({row["line"] for row in rows}) == len(rows)
    for row in rows:
        line = row["line"]
        assert 3 <= line <= len(lines) - 1, row
        source = lines[line - 1]
        start = sum(len(s) + 1 for s in lines[:line - 1])
        expect(row, path, line, start, source.index("r:result") + 1, source)
        print(f"{host} flagged r despite reads on both inputs\n{source}")
    print(f"{host} {len(rows)} conservative rejections in {len(probes)} runtime probes")
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="staged Linux compilers directory")
    parser.add_argument("--exact", action="store_true", help="also require every runtime probe to pass")
    args = parser.parse_args()
    if not sys.platform.startswith("linux"):
        parser.error("requires Linux x64 or ARM64")
    runners, _ = hosts()
    native = next(host for host, runner in runners.items() if not runner)
    gaps = 0
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            matrix(compiler, tmp, host)
            gaps += precision(compiler, tmp, host)
    if gaps and args.exact:
        raise SystemExit(f"{gaps} runtime probe disagreements across compiler hosts")


if __name__ == "__main__":
    main()
