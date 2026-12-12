"""Compare three native Oil compilers on the same local source snapshots."""

import argparse
import json
import os
import platform
import random
import statistics
import subprocess
import tempfile
import time
from importlib import import_module
from pathlib import Path

from bench import gaps, selfhost
from bench.language.workloads import fanout
from bench.selfhost import ARM, X64, sha
from bootstrap.tests.targets.check_elf import check_elf

BASE = "69248b72a146247eec351decb217fc2c362a4916"
CANDIDATE = "d8140132142af9d7ca63e51c90e4b83d3ed6fc7a"
SOURCE = "bootstrap/oil.oil"
SEEDS = {target: f"bootstrap/seeds/oil-{target}" for target in (X64, ARM)}
ROUTER = "bootstrap/examples/frame-router"
APPS = {
    "oil": [SOURCE],
    "ojq": import_module("bench.compile-apps.run").OJQ,
    "oawk": [f"bootstrap/tools/oawk/{name}.oil"
             for name in ("number", "regex", "records", "engine", "main")],
    "router": [f"{ROUTER}/main.oil"],
}
BAD = [
    "bootstrap/tests/generic-records/fail/argument.oil",
    "bootstrap/tests/updates/fail/range.oil",
    "bootstrap/tests/match-guards/fail/fallback-proof.oil",
    "bootstrap/tests/option/fail/call.oil",
]
SIDES = ("before", "reader", "after")
JOBS = ("check", X64, ARM)
WARMUPS, RUNS, SHUFFLE = 2, 31, 73547


def generated():
    # The two spellings must produce identical images. Test both directions
    # of immediate comparisons and use a binding as a right operand too.
    named = "const Low:u64=1; const Max:u64=254-Low;\n"
    body = "".join(
        f"fn f{i}(x:u64,y:u64)->u64{{let k=wrap_add(y,Low);"
        f"if {'Max<x' if i%2 else 'x>Max'}{{wrap_mul(k,x)}}else{{x+Low}}}}\n"
        for i in range(1250)
    ) + "fn main()->unit needs{stdout}{print(f1(7,1))}"
    yield "plain", body.replace("Max", "253").replace("Low", "1").encode(), b"8\n"
    yield "named", (named + body).encode(), b"8\n"

    # A constant hit must not need a linear walk over 64 live bindings.
    crowded = "const vi:u64=1; fn main()->unit needs{stdout}{"
    crowded += "".join(f"let v{i}={i};" for i in range(64)) + "print(vi);" * 5800 + "}"
    yield "crowded", crowded.encode(), b"1\n" * 5800

    reverse = fanout().with_reverse_order().forward
    yield "forward", reverse.files["main.oil"], reverse.stdout

    mixed = """const ONE:u64=1;
record Box<T>(value:T,flag:bool);
enum Event{Data(u64),End(bool)}
fn mark<T>(row:Box<T>)->Box<T>{Box(flag:true,..row)}
fn unwrap(x:option<u64>)->u64{match x{some(n){n}none{0}}}
fn main()->unit needs{stdout}{
"""
    output = []
    for i in range(768):
        value = i % 4
        event = "Event.End(true)" if i % 5 == 0 else f"Event.Data({value})"
        mixed += f"print(unwrap(route{i}({event},84)));\n"
        output.append(84 // value if value and i % 5 else 0)
    mixed += "}\n" + "".join(
        f"fn route{i}(event:Event,dividend:u8)->option<u64>{{match event{{"
        f"Event.Data(n) if {'ONE<=n' if i%2 else 'n>=ONE'}"
        "{some(mark(Box(dividend/n,false)).value)} Event.End(b){none} Event.Data(n){none}}}\n"
        for i in range(768)
    )
    yield "mixed", mixed.encode(), "".join(f"{n}\n" for n in output).encode()


def prepare(root):
    manifest = "bootstrap/SHA256SUMS"
    paths = {SOURCE, *SEEDS.values(), manifest}
    selfhost.archive(root, BASE, paths.union(BAD, [f"{ROUTER}/protocol.oil"], *APPS.values()))
    selfhost.archive(root / "candidate", CANDIDATE, paths)
    for folder in (root, root / "candidate"):
        digests = (folder / manifest).read_text().splitlines()
        for target, path in SEEDS.items():
            if f"{sha((folder / path).read_bytes())}  seeds/oil-{target}" not in digests:
                raise ValueError(f"unexpected seed at {folder / path}")
    seed = root / SEEDS[X64]
    seed.chmod(0o700)
    old, new = root / SOURCE, root / "candidate" / SOURCE

    def reader(path):
        source = path.read_bytes()
        start = source.index(b"fn read_input(")
        return source[start:source.index(b"fn word_byte(", start)]

    control = root / "reader.oil"
    control.write_bytes(old.read_bytes().replace(reader(old), reader(new), 1))
    compilers = {}
    for side, path in zip(SIDES, (old, control, new), strict=True):
        binary = root / side
        subprocess.run([seed, "build", path, "-o", binary, "--target", X64],
                       env={}, check=True, timeout=15)
        image = binary.read_bytes()
        check_elf(image, X64)
        if side != "reader" and image != (path.parent / "seeds" / f"oil-{X64}").read_bytes():
            raise ValueError(f"{side} did not reproduce its seed")
        if subprocess.check_output([binary], input=path.read_bytes(), env={}, timeout=15) != image:
            raise ValueError(f"{side} failed to self-rebuild")
        compilers[side] = dict(source_sha256=sha(path.read_bytes()), sha256=sha(image), bytes=len(image))
    cases = APPS.copy()
    expected = {}
    for name, source, stdout in generated():
        filename = f"{name}.oil"
        (root / filename).write_bytes(source)
        cases[name] = [filename]
        expected[name] = stdout
    return compilers, cases, expected


def invoke(root, side, files, job, *, valid=True, mapped=False, strict=False):
    image, table = root / "image", root / "map"
    checking = job not in (X64, ARM)
    if checking:
        args = ["check", "--json", *([] if job == "check" else [f"--{job}"]), *files]
    else:
        args = ["build", *(["--map", "map"] if mapped else []), *files, "-o", "image", "--target", job]
    if strict:
        args.insert(1, "--strict-borrows")
    command = [root / side, *args]
    start = time.perf_counter_ns()
    proc = subprocess.run(command, cwd=root, env={}, stdin=subprocess.DEVNULL, capture_output=True)
    ns = time.perf_counter_ns() - start
    if proc.returncode != (0 if valid else 2):
        raise ValueError(proc)
    if checking:
        report = json.loads(proc.stdout)
        if (proc.stderr or report["schema"] != "oil.check.v1" or report["ok"] is not valid
                or bool(report["diagnostics"]) == valid):
            raise ValueError(proc)
        return ns, proc.stdout
    if not valid:
        if proc.stdout or not proc.stderr or image.exists() or table.exists():
            raise ValueError(proc)
        return ns, proc.stderr
    if proc.stdout or proc.stderr or not os.access(image, os.X_OK):
        raise ValueError(proc)
    data = image.read_bytes()
    image.unlink()
    check_elf(data, job)
    if mapped:
        metadata = table.read_bytes()
        table.unlink()
        if not metadata.startswith(b"oil.map1"):
            raise ValueError("missing source map")
        return ns, (data, metadata)
    return ns, data


def compare(root, files, job, **kwargs):
    outputs = [invoke(root, side, files, job, **kwargs)[1] for side in SIDES]
    if not outputs[0] == outputs[1] == outputs[2]:
        raise ValueError(f"output mismatch for {files} {job} {kwargs}")
    return outputs[0]


def audit(root, cases, expected):
    references, inputs = {}, {}
    for name, files in cases.items():
        imports = [f"{ROUTER}/protocol.oil"] if name == "router" else []
        contents = [(root / path).read_bytes() for path in files + imports]
        row = dict(files=files, imports=imports, input_bytes=sum(map(len, contents)),
                   input_sha256=sha(b"\n".join(contents)))
        for job in ("check", "detail", "all"):
            report = compare(root, files, job)
            if job == "check":
                references[name, job] = report
                row["report"] = json.loads(report)
                row["report_sha256"] = sha(report)
            elif report != references[name, "check"]:
                raise ValueError(f"success report changed with {job} for {name}")
        for target in (X64, ARM):
            image = compare(root, files, target)
            mapped, table = compare(root, files, target, mapped=True)
            if image != mapped or (name == "named" and image != references["plain", target]):
                raise ValueError(f"image changed with map or named constants for {name} {target}")
            if name == "oil" and image != (root / SEEDS[target]).read_bytes():
                raise ValueError(f"baseline {target} seed mismatch")
            emulator = os.environ.get("QEMU_AARCH64")
            if name in expected and (target == X64 or emulator):
                exe = root / "test"
                exe.write_bytes(image)
                exe.chmod(0o700)
                command = [exe] if target == X64 else [emulator, exe]
                result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
                if (result.returncode, result.stdout, result.stderr) != (0, expected[name], b""):
                    raise ValueError(f"incorrect output for {name} {target}")
            references[name, target] = image
            row[target] = dict(bytes=len(image), sha256=sha(image), map_sha256=sha(table))
        inputs[name] = row

    invalid = {
        "shadow": b"const A:u64=1; fn main()->unit{let A=0;}",
        "call": b"const A:u64=1; fn main()->unit{let x=A();}",
        "overflow": b"fn bad(x:u8)->u8{x+1} fn main()->unit{}",
        "multi": b"fn a()->u64{1/0} fn b()->u64{missing()} fn main()->unit{let x=none;}",
        "nul": b"//" + b" " * 4094 + b"\0fn main()->unit{}",
    }
    for filename, source in invalid.items():
        (root / filename).write_bytes(source)
    failures = {}
    for path in [*BAD, *invalid]:
        reports = [compare(root, [path], job, valid=False) for job in ("check", "detail", "all")]
        messages = [compare(root, [path], target, valid=False, mapped=mapped)
                    for target in (X64, ARM) for mapped in (False, True)]
        failures[path] = dict(diagnostics=json.loads(reports[2])["diagnostics"],
                              sha256=sha(b"\0".join(reports + messages)))
    return references, inputs, failures


def verify_corpus(root):
    # Include imported siblings but invoke the compiler on their entry point alone.
    suites = ("generic-records", "generics", "labeled", "match-guards", "option",
              "parametric", "typed", "updates", "variants", "const/protocol", "narrow",
              "field-guards", "callbacks", "exclusive", "composed", "portable")
    paths = subprocess.check_output(
        ["git", "--no-replace-objects", "ls-tree", "-r", "--name-only", BASE, "--",
         *(f"bootstrap/tests/{suite}/" for suite in suites)],
        cwd=selfhost.ROOT, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"}, text=True,
    ).splitlines()
    selfhost.archive(root, BASE, {p for p in paths if p.endswith(".oil")})
    tests = root / "bootstrap/tests"
    scoped, alias = tests / "exclusive/scoped.oil", tests / "composed/alias.oil"
    updated = root / "candidate" / SOURCE
    passed = [tests / "const/protocol/main.oil", tests / "narrow/widths.oil", scoped, alias,
              updated, *tests.glob("callbacks/*.oil"), *tests.glob("portable/nested-*.oil"),
              *tests.glob("*/pass/*.oil"), *tests.glob("*/pass/*/main.oil")]
    rejected = list(tests.glob("*/fail/*.oil"))
    # The alias fixture is legal by default but writes through a live loan.
    # Check the same bytes in both modes to catch lost origin tracking.
    rows = []
    for cases, valid, strict in ((passed, True, False), (rejected, False, False),
                                 ([scoped], True, True), ([alias], False, True)):
        for path in sorted(cases):
            files = [str(path.relative_to(root))]
            reports = [compare(root, files, mode, valid=valid, strict=strict)
                       for mode in ("check", "detail", "all")]
            outputs = list(reports)
            for target in (X64, ARM):
                ordinary = compare(root, files, target, valid=valid, strict=strict)
                mapped = compare(root, files, target, valid=valid, mapped=True, strict=strict)
                if valid:
                    if ordinary != mapped[0]:
                        raise ValueError(f"map changed executable for {path} {target}")
                    if path == updated and ordinary != (root / "candidate" / SEEDS[target]).read_bytes():
                        raise ValueError(f"candidate {target} seed mismatch")
                    outputs.extend((ordinary, mapped[1]))
                else:
                    outputs.extend((ordinary, mapped))
            rows.append([files[0], strict, valid, sha(path.read_bytes()), *map(sha, outputs)])
    return dict(accepted=len(passed), rejected=len(rejected), strict_checks=2,
                sha256=sha(json.dumps(rows, separators=(",", ":")).encode()))


def summarize(samples):
    if set(samples) != set(SIDES) or any(
        len(row) != RUNS or any(type(n) is not int or n <= 0 for n in row)
        for row in samples.values()
    ):
        raise ValueError("invalid timing samples")
    ms = {side: [[v / 1e6] for v in values] for side, values in samples.items()}
    medians = {side: statistics.median(values) / 1e6 for side, values in samples.items()}
    return dict(median_ms=medians, samples_ns=samples,
                reader_minus_before=gaps.paired_wall(ms["reader"], ms["before"]),
                after_minus_before=gaps.paired_wall(ms["after"], ms["before"]),
                after_minus_reader=gaps.paired_wall(ms["after"], ms["reader"]))


def measure(root, cases, references):
    rng = random.Random(SHUFFLE)
    samples = {key: {side: [] for side in SIDES} for key in references}
    for i in range(-WARMUPS, RUNS):
        for key in rng.sample(list(references), len(references)):
            name, job = key
            for side in rng.sample(SIDES, len(SIDES)):
                ns, output = invoke(root, side, cases[name], job)
                if output != references[key]:
                    raise ValueError(f"output changed in round {i} for {key} {side}")
                if i >= 0:
                    samples[key][side].append(ns)
    return {f"{name}/{job}": summarize(row) for (name, job), row in samples.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, default=20)
    parser.add_argument("--verify", type=Path, help="repeat parity checks and recompute saved summaries")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        parser.error("requires a Linux x64 host")
    if not args.verify:
        if args.core not in os.sched_getaffinity(0):
            parser.error(f"CPU {args.core} unavailable, choose an allowed --core")
        os.sched_setaffinity(0, {args.core})
    with tempfile.TemporaryDirectory(prefix="oil-const-cost-") as tmp:
        root = Path(tmp)
        compilers, cases, expected = prepare(root)
        references, inputs, failures = audit(root, cases, expected)
        corpus = verify_corpus(root)
        report = dict(schema="oil.const-cost.v1", baseline=BASE, candidate=CANDIDATE,
                      compilers=compilers, inputs=inputs, failures=failures,
                      corpus=corpus, runs=RUNS, warmups=WARMUPS, shuffle=SHUFFLE)
        if args.verify:
            saved = json.loads(args.verify.read_text())
            results = saved["results"]
            keys = {f"{name}/{job}" for name in cases for job in JOBS}
            if any(saved[k] != v for k, v in report.items()) or set(results) != keys:
                raise ValueError("different compiler, inputs, jobs or outputs")
            for job, row in results.items():
                if summarize(row["samples_ns"]) != row:
                    raise ValueError(f"summary mismatch for {job}")
            print(f"Compared {corpus['accepted']} accepted and {corpus['rejected']} rejected "
                  f"programs plus {corpus['strict_checks']} strict borrow checks")
            print(f"Verified {len(results)} jobs and {len(failures)} rejections")
        else:
            env = selfhost.host(args.core)
            env["filesystem"] = subprocess.check_output(["stat", "-fc", "%T", root], text=True).strip()
            env["loadavg_start"] = os.getloadavg()
            report["environment"] = env
            report["results"] = measure(root, cases, references)
            env["loadavg_end"] = os.getloadavg()
            print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
