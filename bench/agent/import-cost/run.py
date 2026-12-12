"""Replay local Linux import graphs and time paired fresh compiler processes."""

import argparse
import contextlib
import json
import os
import platform
import random
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from bench import gaps, selfhost
from bench.selfhost import ARM, X64, sha

BASE = "1e62d99e6014d9b426199f3a30907d1890272dd1"
CANDIDATE_BLOB = "bf8224948076377a8e2be913a96cf67a56e94273"
SOURCE = "bootstrap/oil.oil"
SEEDS = {host: f"bootstrap/seeds/oil-{host}" for host in (X64, ARM)}
APPS = {
    "oil": [SOURCE],
    "router": [f"bootstrap/examples/frame-router/{p}.oil" for p in ("main", "protocol")],
    "profile": [f"bootstrap/agent/profile/{p}.oil" for p in ("profile", "data")],
    "odescribe": [f"bootstrap/tools/odescribe/{p}.oil" for p in ("main", "image", "inventory", "limits")],
}
WARMUPS, RUNS, SHUFFLE = 2, 31, 73547
SIDES = ("before", "after")
JOBS = ("check", X64, ARM)


def execute(host, args, status=0, timed=False):
    cmd, env = args, {}
    if host == ARM:
        cmd = [os.environ["QEMU_AARCH64"], *args]
        env = {"LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", "")}
    # A polling timeout can distort measurements of sub-millisecond jobs.
    start = time.perf_counter_ns()
    p = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                       timeout=None if timed else 90)
    ns = time.perf_counter_ns() - start
    if p.returncode != status:
        raise ValueError(cmd[:5], p.returncode, p.stdout[:400], p.stderr[:400])
    return ns, p


def prepare():
    manifest = "bootstrap/SHA256SUMS"
    selfhost.archive(Path.cwd(), BASE, {manifest, *SEEDS.values()}.union(*APPS.values()))
    source = subprocess.check_output(
        ["git", "--no-replace-objects", "-C", selfhost.ROOT, "cat-file", "blob", CANDIDATE_BLOB],
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})
    Path("after.oil").write_bytes(source)
    images = {}
    for host, path in SEEDS.items():
        data = Path(path).read_bytes()
        if f"{sha(data)}  seeds/oil-{host}" not in Path(manifest).read_text().splitlines():
            raise ValueError(f"wrong {host} seed")
        images["before", host] = data
        Path(path).rename(f"before-{host}")
        Path(f"before-{host}").chmod(0o700)

    # Each seed and rebuilt compiler must produce both generations on both targets.
    for side in SIDES:
        for host in SEEDS:
            compiler = f"./{side}-{host}"
            for generation, file in zip(SIDES, (SOURCE, "after.oil"), strict=True):
                for target in SEEDS:
                    args = [compiler, "build", "--strict-borrows", "--must-use", file,
                            "-o", "stage", "--target", target]
                    _, p = execute(host, args)
                    image = Path("stage").read_bytes()
                    key = generation, target
                    if p.stdout or p.stderr or images.setdefault(key, image) != image:
                        raise ValueError(f"inconsistent compiler from {args}")
                    Path("stage").unlink()
            if side == "before" and host == X64:
                for target in SEEDS:
                    stage = Path(f"after-{target}")
                    stage.write_bytes(images["after", target])
                    stage.chmod(0o700)
    return {side: dict(source_sha256=sha(Path(file).read_bytes()), **{
        target: dict(bytes=len(images[side, target]), sha256=sha(images[side, target]))
        for target in SEEDS}) for side, file in zip(SIDES, (SOURCE, "after.oil"), strict=True)}


def generated():
    def write(path, source):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
        return str(path)

    def entry(folder, uses, calls):
        return write(folder / "main.oil", uses + "fn main()->unit needs{stdout}{\n" + calls + "}\n")

    # Every imported function is used. The four layouts of the wide
    # program have identical declarations and must emit the same code.
    long_dir = "analytics/reports/finance/quarterly/regional/exports/generated"
    for name, directory in [("wide", "wide"), ("nested", long_dir), ("deep", "deep"), ("shared", "shared")]:
        folder = Path(directory)
        count = 128 if name == "shared" else 2047
        leaves = []
        for i in range(count):
            text = f"fn val{i}()->u64{{{i}}}\n"
            if name == "deep" and i:
                text = f"use leaf{i-1};\nfn val{i}()->u64{{wrap_add(val{i-1}(),1)}}\n"
            leaves.append(write(folder / f"leaf{i}.oil", text))
        indices = [count - 1] if name == "deep" else range(count)
        uses = "".join(f"use leaf{i};\n" for i in indices)
        calls = "".join(f"print(val{i}());\n" for i in indices)
        output = "".join(f"{i}\n" for i in indices).encode()
        if name == "shared":
            for i in range(96):
                write(folder / f"report{i}.oil", uses + f"fn report{i}()->unit needs{{stdout}}{{\n" + calls + "}\n")
            uses = "".join(f"use report{i};\n" for i in range(96))
            calls = "".join(f"report{i}();\n" for i in range(96))
            output *= 96
        main = entry(folder, uses, calls)
        files = sorted(map(str, folder.glob("*.oil")))
        yield name, [main], files, output
        if name == "wide":
            yield "explicit", [*leaves, main], files, output
            flat = write(Path("flat.oil"), "".join(Path(p).read_text() for p in leaves)
                         + Path(main).read_text().removeprefix(uses))
            yield "flat", [flat], [flat], output

    folder = Path("bodies")
    for j in range(64):
        text = "const LIMIT:u64=50;\n" if j == 0 else ""
        text += "".join(f"fn f{i}(x:u64)->u64{{let n=wrap_add(x,{i});"
                        "if n>LIMIT{wrap_mul(n,n)}else{n+1}}\n" for i in range(64 * j, 64 * j + 64))
        write(folder / f"part{j}.oil", text)
    main = entry(folder, "".join(f"use part{i};\n" for i in range(64)),
                 "".join(f"print(f{i}(7));\n" for i in range(4096)))
    output = "".join(f"{n * n if n > 50 else n + 1}\n" for n in range(7, 4103)).encode()
    yield "bodies", [main], sorted(map(str, folder.glob("*.oil"))), output


def invoke(host, side, paths, job, *, mapped=False, valid=True, timed=False):
    exe, table = Path("image"), Path("map")
    compiler = f"./{side}-{host}"
    if job in SEEDS:
        args = [compiler, "build", *(["--map", "map"] if mapped else []),
                *paths, "-o", "image", "--target", job]
    else:
        args = [compiler, "check", "--json", *([] if job == "check" else [f"--{job}"]), *paths]
    ns, p = execute(host, args, 0 if valid else 2, timed)
    if job not in SEEDS:
        report = json.loads(p.stdout)
        if p.stderr or report["ok"] is not valid or bool(report["diagnostics"]) == valid:
            raise ValueError(p)
        return ns, p.stdout
    if not valid:
        if p.stdout or not p.stderr or exe.exists() or table.exists():
            raise ValueError(p)
        return ns, p.stderr
    data = exe.read_bytes()
    exe.unlink()
    if p.stdout or p.stderr or not data.startswith(b"\x7fELF"):
        raise ValueError(p)
    if mapped:
        metadata = table.read_bytes()
        table.unlink()
        if not metadata.startswith(b"oil.map1"):
            raise ValueError("invalid map")
        return ns, (data, metadata)
    return ns, data


def compare(host, paths, job, **options):
    before, after = [invoke(host, side, paths, job, **options)[1] for side in SIDES]
    if before != after:
        raise ValueError(f"output mismatch {host} {paths[0]} {job} {options}")
    return before


def audit():
    cases, refs, inputs = {}, {}, {}
    programs = [(name, files[:1], files, None) for name, files in APPS.items()]
    for name, paths, files, output in [*programs, *generated()]:
        cases[name] = paths
        contents = [Path(path).read_bytes() for path in files]
        edges = sum(line.startswith(b"use ") for s in contents for line in s.splitlines())
        row = dict(files=len(files), roots=len(paths), edges=edges,
                   sources_sha256=sha(b"\0".join(path.encode() + b"\0" + s
                                               for path, s in zip(files, contents, strict=True))),
                   roots_sha256=sha(b"\0".join(map(str.encode, paths))))
        inputs[name] = row
        maps = {}
        for host in SEEDS:
            report = compare(host, paths, "check")
            for mode in ("detail", "all"):
                if report != compare(host, paths, mode):
                    raise ValueError(f"success report differs for {name} {host} {mode}")
            stats = json.loads(report)
            if stats["sourceBytes"] != sum(map(len, contents)) + len(files) - 1:
                raise ValueError(f"missing or repeated source for {name}")
            row[host] = dict(report=stats, report_sha256=sha(report))
            if host == X64:
                refs[name, "check"] = report
            for target in SEEDS:
                data, table = compare(host, paths, target, mapped=True)
                if host == target and stats["imageBytes"] != len(data):
                    raise ValueError(f"wrong image size for {name} {host}")
                if refs.setdefault((name, target), data) != data:
                    raise ValueError(f"host disagreement for {name} {target}")
                if maps.setdefault(target, table) != table:
                    raise ValueError(f"map differs across hosts for {name} {target}")
                if host == X64:
                    if data != compare(host, paths, target):
                        raise ValueError(f"map changed image for {name} {target}")
                    if name in ("nested", "explicit", "flat") and data != refs["wide", target]:
                        raise ValueError("layout changed code")
                    if output is not None:
                        exe = Path("app")
                        exe.write_bytes(data)
                        exe.chmod(0o700)
                        _, result = execute(target, ["./app"])
                        if result.stderr or result.stdout != output:
                            raise ValueError(f"wrong stdout for {name} {target}")
                        row["stdout_sha256"] = sha(output)
                row[target + "_map_sha256"] = sha(table)
                row[target + "_sha256"] = sha(data)
    return cases, refs, inputs


def boundaries():
    """Test exact diagnostic bytes and absence of outputs on rejected builds."""
    facts = {}

    def reject(name, paths, message, file, offset):
        records = []
        for host in SEEDS:
            for mode in ("check", "all", "detail"):
                report = compare(host, paths, mode, valid=False)
                issue, = json.loads(report)["diagnostics"]
                if (issue["message"], issue["file"], issue["byte"]) != (message, file, offset):
                    raise ValueError(name, issue)
                records.append(report)
            records.append(compare(host, paths, host, mapped=True, valid=False))
        if records[:4] != records[4:]:
            raise ValueError(f"diagnostics differ across hosts for {name}")
        facts[name] = dict(message=message, byte=offset, sha256=sha(b"\0".join(records)))

    main = Path("entry.oil")
    leaf = Path("piece.oil")
    main.write_text("use piece;\n{print(7)}")
    prefix = '// λ\r\nconst N:u64=4; fn f()->bytes{"[]"}\n  '.encode()
    leaf.write_bytes(prefix + b"fn main()->unit needs{stdout}")
    for i, roots in enumerate(([main], [main, leaf], [leaf, main])):
        reject(f"incomplete-{i}", roots, "incomplete function declaration", str(leaf), len(prefix))
    # Removing the import restores the same split as an explicit function.
    main.write_text("{print(7)}")
    for host in SEEDS:
        compare(host, [leaf, main], "check")
        compare(host, [leaf, main], host, mapped=True)

    # Both leaf.oil paths hash to bucket 1089. A repeated root in the
    # first directory must reuse its leaf even after the second was added.
    roots = []
    for i, folder in enumerate((Path("pkg0009"), Path("pkg0100"))):
        folder.mkdir()
        (folder / "leaf.oil").write_text(f"fn v{i}()->u64{{{i}}}")
        roots.append(folder / "wrapper.oil")
        roots[-1].write_text("use leaf;")
    main.write_text("fn main()->unit needs{stdout}{print(v0());print(v1())}")
    for host in SEEDS:
        paths = [*roots, roots[0], main]
        compare(host, paths, "check")
        compare(host, paths, host, mapped=True)

    main.write_text("use piece; fn main()->unit{}")
    for name, text, message in [
        ("mixed", "{]", "mismatched delimiter"),
        ("extra", "}", "unexpected closing delimiter"),
        ("at-depth", "(" * 70000, "unclosed ("),
        ("over-depth", "[" * 70001, "nesting limit"),
    ]:
        leaf.write_text(text)
        reject(name, [main], message, str(leaf), len(text) - 1)

    extra = Path("wide/extra.oil")
    extra.write_text("use main;")
    index = Path("wide/main.oil").read_bytes().index(b"leaf2046;")
    reject("over-files", [extra], "too many import files", "wide/main.oil", index)
    extra.unlink()

    # Relative paths keep the system's PATH_MAX independent of the temp root.
    directory = Path(("d" * 200 + "/") * 20 + "d" * 69)
    directory.mkdir(parents=True)
    root = directory / "m.oil"
    dep = directory / "t.oil"
    if len(os.fsencode(dep)) != 4095:
        raise ValueError(dep)
    dep.write_text("fn value()->u64{42}")
    root.write_text("use t; fn main()->unit{let n=value();}")
    for host in SEEDS:
        compare(host, [root], "check")
    root.write_text("use tt;")
    reject("over-path", [root], "import path too long", str(root), 4)
    return facts


def summarize(samples):
    if set(samples) != set(SIDES) or any(
        len(series) != RUNS or any(type(t) is not int or t <= 0 for t in series)
        for series in samples.values()
    ):
        raise ValueError("invalid paired times")
    medians = {side: statistics.median(samples[side]) / 1e6 for side in SIDES}
    ms = {side: [[t / 1e6] for t in samples[side]] for side in SIDES}
    return dict(median_ms=medians, samples_ns=samples,
                paired=gaps.paired_wall(ms["after"], ms["before"]))


def measure(cases, refs):
    rng = random.Random(SHUFFLE)
    jobs = [(name, job) for name in cases for job in JOBS]
    samples = {key: {side: [] for side in SIDES} for key in jobs}
    for i in range(-WARMUPS, RUNS):
        for key in rng.sample(jobs, len(jobs)):
            name, job = key
            for side in rng.sample(SIDES, len(SIDES)):
                ns, output = invoke(X64, side, cases[name], job, timed=True)
                if output != refs[key]:
                    raise ValueError(f"changed output {name} {job} {side} round {i}")
                if i >= 0:
                    samples[key][side].append(ns)
    return {f"{name}/{job}": summarize(data) for (name, job), data in samples.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, default=12)
    parser.add_argument("--verify", type=Path, help="verify parity and replay saved statistics")
    args = parser.parse_args()
    if platform.system() != "Linux" or platform.machine() != "x86_64" or not os.environ.get("QEMU_AARCH64"):
        parser.error("requires Linux x64 and QEMU_AARCH64 set to a local emulator")
    if not args.verify:
        os.sched_setaffinity(0, {args.core})
    saved = json.loads(args.verify.read_text()) if args.verify else None
    with tempfile.TemporaryDirectory(prefix="oil-import-") as tmp:
        with contextlib.chdir(tmp):
            compilers = prepare()
            cases, refs, inputs = audit()
            facts = boundaries()
            report = dict(schema="oil.import-cost.v1", baseline=BASE, candidate_blob=CANDIDATE_BLOB,
                          compilers=compilers, inputs=inputs, failures=facts,
                          runs=RUNS, warmups=WARMUPS, shuffle=SHUFFLE)
            if args.verify:
                results = saved["results"]
                if any(saved[k] != v for k, v in report.items()) or set(results) != {
                    f"{case}/{job}" for case in cases for job in JOBS
                }:
                    raise ValueError("changed compiler, inputs, jobs or outputs")
                for key, row in results.items():
                    if summarize(row["samples_ns"]) != row:
                        raise ValueError(f"bad summary for {key}")
                print(f"Verified both Linux hosts, {len(results)} jobs and {len(facts)} rejections")
            else:
                env = selfhost.host(args.core)
                env["filesystem"] = subprocess.check_output(["stat", "-fc", "%T", "."], text=True).strip()
                env["loadavg_start"] = os.getloadavg()
                report["environment"] = env
                report["results"] = measure(cases, refs)
                env["loadavg_end"] = os.getloadavg()
                print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
