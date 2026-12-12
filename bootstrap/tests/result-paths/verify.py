"""Run generated Oil programs, then compare their reads with --must-use."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
from generics.verify import build, hosts
from programs import FAMILIES, HELPERS, limits

STRICT = ("--strict-borrows",)
MUST = ("--must-use",)


def check(compiler, path, *flags):
    p = subprocess.run([*compiler, "check", "--json", "--all", *flags, path],
                       capture_output=True, timeout=30)
    assert not p.stderr and p.stdout.count(b"\n") == 1, p
    report = json.loads(p.stdout)
    rows = report["diagnostics"]
    assert report["schema"] == "oil.check.v1" and report["ok"] is (not rows), p
    assert p.returncode == (2 if rows else 0), p
    return rows


def program(cases, trim=False):
    functions, calls = [], []
    for i, case in enumerate(cases):
        name = f"test{i}"
        functions.append(case.source.replace("probe", name))
        calls.extend(f"show({name}({args}));" for args, _ in case.samples)
    main = "fn main()->unit needs{stdout,native}{" + "".join(calls) + "}"
    header = HELPERS
    if trim:
        # Definitions precede their callers in HELPERS.
        used = "\n".join(functions + [main])
        header = ""
        for line in reversed(HELPERS.splitlines()):
            name = re.match(r"(?:fn|enum|record) (\w+)", line)[1]
            if re.search(rf"\b{name}\b", used):
                header = line + "\n" + header
                used += "\n" + line
    marked = header + "\n".join(functions + [main]) + "\n"
    assert marked.isascii() and marked.count("@") == len(cases)
    return marked


def locations(marked, path, code="discarded-result"):
    offset = 0
    for line, text in enumerate(marked.splitlines(), 1):
        if "@" in text:
            column = text.index("@")
            yield dict(code=code, file=str(path), line=line, column=column + 1,
                       byte=offset + column, combinedByte=offset + column)
        offset += len(text.replace("@", "")) + 1


def run(compiler, host, path, cases):
    # Also execute bodies the optional checker rejects. No invocation
    # after a terminating one could provide evidence, so run exits alone.
    image = path.with_suffix(".exe")
    if image.exists():
        image.unlink()
    build(compiler, path, image, host)
    p = subprocess.run([*compiler[:-1], image], capture_output=True, timeout=15)
    if any(c.status for c in cases):
        assert len(cases) == len(cases[0].samples) == 1
    assert p.returncode == cases[-1].status and p.stderr == cases[-1].stderr.encode(), p
    assert p.stdout.endswith(b"\n") == (p.returncode == 0), p
    lines = p.stdout.decode("ascii").splitlines()
    assert len(lines) == sum(len(c.samples) for c in cases), p
    traces = []
    for c in cases:
        traces.append(lines[:len(c.samples)])
        del lines[:len(c.samples)]
    return traces


def unread(trace):
    prefix, *visits = trace.split("B")
    assert "R" not in prefix, trace
    return next((i for i, visit in enumerate(visits, 1) if "R" not in visit), None)


def witness(case, traces):
    for (args, _), trace in zip(case.samples, traces):
        visit = unread(trace)
        if visit:
            return f"({args}), visit {visit}, trace {trace}"
    return None


def mismatch(row, location, drop):
    if row is None:
        return "missed drop" if drop else None
    if any(row.get(k) != v for k, v in location.items()):
        return "wrong diagnostic"
    return None if drop else "extra rejection"


def untraced(marked):
    # Check the same code without the event writes, including in helpers.
    # Leave show() alone. It runs after each function returns.
    return re.sub(r'write\("[a-zBR]"\);', "", marked)


def reductions(source):
    # Only shrink constructs from this grammar. Keep the binding and
    # instrumentation intact. Recheck retained traces after each edit.
    for match in re.finditer(r'touch\(ticket\);|relay\((\w+)\)|range\(([12])\)', source):
        replacement = match[1] or (f"range({int(match[2]) - 1})" if match[2] else "")
        yield source[:match.start()] + replacement + source[match.end():]


def minimize(compiler, host, path, case, traces, kind, flags=(), strip=False):
    # Each candidate has to exhibit the same discrepancy in isolation.
    # Keep all inputs for an extra rejection. A single witness suffices
    # for a missed drop or a runtime difference.
    observed = {args: trace for (args, _), trace in zip(case.samples, traces)}

    def reproduces(candidate):
        marked = program([candidate], trim=True)
        path.write_text(marked.replace("@", ""))
        if check(compiler, path, *flags):
            return False
        actual, = run(compiler, host, path, [candidate])
        if actual != [observed[args] for args, _ in candidate.samples]:
            return False
        if kind == "runtime":
            return any(trace != wanted for (_, wanted), trace in zip(candidate.samples, actual))
        if strip:
            marked = untraced(marked)
            path.write_text(marked.replace("@", ""))
            if check(compiler, path, *flags):
                return False
        rows = check(compiler, path, *MUST, *flags)
        location, = locations(marked, path)
        if len(rows) > 1 or (rows and rows[0]["line"] != location["line"]):
            return False
        drop = any(unread(trace) for trace in actual)
        return mismatch(rows[0] if rows else None, location, drop) == kind

    if not reproduces(case):
        return None
    if kind in ("missed drop", "runtime"):
        for sample in case.samples:
            args, expected = sample
            fails = observed[args] != expected if kind == "runtime" else unread(observed[args])
            if fails:
                smaller = replace(case, samples=(sample,))
                if reproduces(smaller):
                    case = smaller
                    break
    while True:
        for source in reductions(case.source):
            smaller = replace(case, source=source)
            if reproduces(smaller):
                case = smaller
                break
        else:
            marked = program([case], trim=True)
            return (untraced(marked) if strip else marked).replace("@", "")


def compare(compiler, host, path, cases, allowed=None):
    marked = program(cases)
    repro = path.with_name("repro.oil")
    results = []
    for strip in (False, True):
        source = untraced(marked) if strip else marked
        path.write_text(source.replace("@", ""))
        for flags in [(), STRICT]:
            errors = check(compiler, path, *flags)
            if errors:
                line = source.splitlines()[errors[0]["line"] - 1]
                raise AssertionError(f"Baseline failed {flags}\n{line}\n{errors[0]}")
        if not strip:
            traces = run(compiler, host, path, cases)
            for c, lines in zip(cases, traces):
                for (args, wanted), trace in zip(c.samples, lines):
                    if wanted != trace:
                        small = minimize(compiler, host, repro, c, lines, "runtime")
                        raise AssertionError(f"Runtime mismatch on ({args})\n{c.source}\n"
                                             f"Expected {wanted!r}, received {trace!r}\n"
                                             f"{small or source.replace('@', '')}")
            drops = [witness(c, lines) for c, lines in zip(cases, traces)]

        places = list(locations(source, path))
        for flags in [(), STRICT]:
            rows = check(compiler, path, *MUST, *flags)
            by_line = {row["line"]: row for row in rows}
            assert len(rows) == len(by_line), rows
            outcomes = []
            for c, place, lines, drop in zip(cases, places, traces, drops):
                row = by_line.pop(place["line"], None)
                kind = mismatch(row, place, drop)
                if kind and kind != allowed:
                    small = minimize(compiler, host, repro, c, lines, kind, flags, strip)
                    raise AssertionError(f"{host} {kind} {flags}\n{c.source}\n"
                                         f"Unread witness {drop}\nBinding {place}\nReceived {row}\n"
                                         f"Reproducer\n{small or source.replace('@', '')}")
                outcomes.append((drop, kind))
            assert not by_line, by_line
            results.append(outcomes)
    assert all(result == results[0] for result in results), results
    return results[0]


def probes(compiler, host, path, exact):
    gaps = 0
    for name, allowed, c in limits():
        (drop, kind), = compare(compiler, host, path, [c], allowed)
        if kind:
            gaps += 1
            small = minimize(compiler, host, path, c, [trace for _, trace in c.samples], kind)
            assert small, name
            print(f"{host} {name}  {kind}  {drop or 'all executions read ticket'}")
            if exact:
                print(small)
    return gaps


def invalid(compiler, host, path):
    # Dead actions still undergo ordinary checks. A bare result statement
    # is already invalid without --must-use and changes diagnostic with it.
    controls = [
        ("if false{let t:result<bool,u64>=ok(@3);};ok(1)", "result payload type mismatch"),
        ("if false{let p=@relay(1);};ok(1)", "result argument mismatch"),
        ("let y=try err(1);let z=@try issue(true);ok(1)", "try error type mismatch"),
        ("match Route.Sale(true){Route.Void(x) if 3@{ok(2)} _{ok(1)}}", "expected bool"),
        ("while true{let n=fold i in range(0) with a=ok(1){@break;a};break};ok(1)",
         "loop control cannot cross fold"),
    ]
    for flags in [(), STRICT, MUST, MUST + STRICT]:
        bare = ("let y=try err(1);@issue(true);ok(2)", None) if "--must-use" in flags else (
            "let y=try err(1);issue(true);@ok(2)", "unused expression")
        for body, message in controls + [bare]:
            marked = HELPERS + "fn bad()->result{" + body + "}\nfn main()->unit{}\n"
            path.write_text(marked.replace("@", ""))
            row, = check(compiler, path, *flags)
            place, = locations(marked, path, "check" if message else "discarded-result")
            assert all(row.get(k) == v for k, v in place.items()), (flags, body, row)
            assert not message or row["message"] == message, (flags, body, row)
    print(f"{host} {len(controls) + 1} invalid controls rejected in all four modes")


def matrix(compiler, host, path):
    unique = set()
    accepted = []
    invocations = 0
    for family in FAMILIES:
        cases = list(family())
        good = []
        # check --all stops at 32 bodies. A terminating program runs alone.
        size = 1 if any(c.status for c in cases) else 32
        for c in cases:
            assert c.source not in unique and c.samples, c
            assert len(set(args for args, _ in c.samples)) == len(c.samples), c
            unique.add(c.source)
            invocations += len(c.samples)
        for i in range(0, len(cases), size):
            batch = cases[i:i + size]
            outcomes = compare(compiler, host, path, batch)
            good.extend(c for c, (drop, _) in zip(batch, outcomes) if not drop)
        assert 0 < len(good) < len(cases), family.__name__
        print(f"{host} {family.__name__}  {len(good)} accepted, {len(cases) - len(good)} rejected")
        accepted.extend(good)

    # Exercise the non-collection path on all positive functions together.
    # Keep just one call per body here. Runtime coverage was checked above.
    source = program([replace(c, samples=c.samples[:1]) for c in accepted])
    path.write_text(source.replace("@", ""))
    plain, checked = path.with_suffix(".plain"), path.with_suffix(".checked")
    build(compiler, path, plain, host)
    p = subprocess.run([*compiler, "build", *MUST, *STRICT, path, "-o", checked, "--target", host],
                       capture_output=True, timeout=30)
    assert p.returncode == 0 and not p.stdout and not p.stderr, p
    assert plain.read_bytes() == checked.read_bytes()
    print(f"{host} {len(unique)} functions, {invocations} executions, "
          f"identical builds of {len(accepted)} accepted functions")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged Linux compilers")
    parser.add_argument("--exact", action="store_true", help="print reproducers and fail on known gaps too")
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
            path = tmp / "paths.oil"
            matrix(compiler, host, path)
            invalid(compiler, host, path)
            gaps += probes(compiler, host, path, args.exact)
    if gaps and args.exact:
        raise SystemExit(f"{gaps} remaining result path disagreements across compiler hosts")


if __name__ == "__main__":
    main()
