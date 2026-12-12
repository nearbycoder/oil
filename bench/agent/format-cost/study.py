"""Compare the same pinned Oil programs in four layouts on a Linux x64 host."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
import tempfile
import time
from unittest.mock import patch

from bench import selfhost
from bench.selfhost import ARM, X64, sha
from bootstrap.tests.targets.check_elf import check_elf
from bootstrap.tools.ofmt.tests.corpus import TOKEN, tokens

PIN = "3f0246f0223bcce8ee809bfb0126473e4d7097ea"
TARGETS = (X64, ARM)
MODES = ("original", "formatted", "compact", "expanded")
JOBS = ("check", *TARGETS, "ofmt")
RUNS, WARMUPS, SEED = 61, 2, 7107
ENCODINGS = ("o200k_base", "cl100k_base")
TOKENIZER = "0.14.0"
SETTINGS = dict(schema="oil.format-cost.v1", revision=PIN, runs=RUNS, warmups=WARMUPS,
                random_seed=SEED, clock="perf_counter_ns", tiktoken=TOKENIZER)
OFMT = [f"tools/ofmt/{name}.oil" for name in ("io", "lex", "groups", "layout", "main")]
TELEMETRY = "examples/telemetry"
BOXES = "tests/generic-records/pass/imports"
PROTOCOL = "tests/const/protocol"
# Paths relative to bootstrap. Only pass the root of an import graph to Oil.
CASES = {
    "readings": ["tests/portable/readings.oil"],
    "telemetry": [f"{TELEMETRY}/{name}.oil" for name in ("main", "events")],
    "odu": ["lib/time/calendar.oil", "tools/odu/inodes.oil", "tools/odu/zone.oil",
            "tools/odu/walk.oil"],
    "compiler": ["oil.oil"],
    "ofmt": OFMT,
    "interleave": ["tests/option/pass/interleave.oil"],
    "nested": ["tests/portable/nested-options.oil"],
    "generic": ["tests/generics/pass/mixed.oil"],
    "imports": [f"{BOXES}/{name}.oil" for name in ("main", "boxes")],
    "protocol": [f"{PROTOCOL}/{name}.oil" for name in ("main", "frame", "checksum", "units")],
    "alias": ["tests/composed/alias.oil"],
    "callbacks": ["tests/portable/callbacks.oil"],
    "signed": ["tests/portable/signed.oil"],
    "signed-guards": ["tests/portable/signed-guards.oil"],
    "refund": [f"lib/{name}.oil" for name in (
        "checked/checked", "int/core", "decimal/decimal", "decimal/sum",
        "decimal-signed/signed", "int/decimal", "decimal/text", "decimal-signed/examples/refund")],
}
IMPORTS = {"telemetry", "imports", "protocol"}
EXPECTED = {
    "readings": b"0\naccepted\nskip 1\n2\naccepted\n2\naccepted\nend\n",
    "telemetry": f"{TELEMETRY}/requests.out",
    "odu": b"odu (freestanding Oil) 0.1\n",
    "interleave": "tests/option/pass/interleave.out",
    "nested": b"miss divide -> 42\nmiss zero -> 9\nmiss empty -> 5\nmiss 0 -> 0\nhit 17\n",
    "generic": "tests/generics/pass/mixed.out",
    "imports": f"{BOXES}/main.out",
    "protocol": b"253\n0\n65527\n",
    "alias": "tests/composed/alias.out",
    "callbacks": b"42\n41\n",
    "signed": b"-3 -2\n3 2\n-4611686018427387904 0\n-1\n-9223372036854775808\n9223372036854775807\n",
    "signed-guards": b"-6\n10\n-1\n-1\n",
    "refund": b"posted cents -1982\nunposted thousandths -5\n",
}
# Invalid fixtures and single-site changes to accepted fixtures.
BAD = {
    "option": ("option/fail/call", "check", "option argument mismatch"),
    "none": ("option/fail/ambiguous", "check", "cannot infer option payload"),
    "arm": ("option/fail/missing-none", "check", "missing match arm"),
    "record": ("generic-records/fail/argument", "check", "record argument mismatch"),
    "generic": ("generics/fail/conflict", "check", "type argument mismatch"),
    "update": ("updates/fail/range", "range", "field outside declared range"),
    "field": ("field-guards/fail/update", "range", "possible division by zero"),
    "fallback": ("match-guards/fail/fallback-proof", "range", "possible division by zero"),
    "strict": ("composed/alias", "check", "cannot write to slice while borrowed"),
}
MUTATIONS = {
    "import": ("imports", b"x.item", b"x.missing", "check", "unknown field"),
    "purity": ("callbacks", b"increment(n: u64) -> u64", b"increment(n: u64) -> u64 needs { stdout }",
               "effect", "callback must be pure"),
    "divisor": ("signed", b"i64[2..=9]", b"i64[0..=9]", "range", "possible division by zero"),
    "overflow": ("signed", b"1 - 2", b"9223372036854775807 + 1", "range", "possible i64 overflow"),
}


def require(condition, label):
    if not condition:
        raise ValueError(label)


def encoders():
    import tiktoken

    require(tiktoken.__version__ == TOKENIZER, f"requires tiktoken {TOKENIZER}")
    # Fail closed on a cache miss. Even uv --offline alone does not prevent
    # get_encoding() from downloading the vocabulary on first use.
    with patch("tiktoken.load.read_file", side_effect=ValueError("need cached tiktoken vocabularies")):
        return [tiktoken.get_encoding(name) for name in ENCODINGS]


def code(data):
    return [t for t in tokens(data) if not t.startswith(b"//")]


def compact(data):
    from bench.agent.source_cost import rewrite

    # Use ofmt's independent token oracle to retain operator boundaries.
    # In particular, a generic closer followed by '=' must not become '>='.
    pieces = []
    previous = ""
    for raw in code(data):
        word = raw.decode()
        if previous + word[0] in ("!=", "==", "<=", ">=", "->", "&&", "||"):
            pieces.append(" ")
        pieces.append(word)
        previous = word
    result = rewrite(pieces, {}).encode()
    require(code(result) == code(data), "compact token drift")
    return result


def metadata(files, enc):
    return dict(files={k: sha(v) for k, v in files.items()}, bytes=sum(map(len, files.values())),
                **{e.name: sum(len(e.encode_ordinary(s.decode())) for s in files.values()) for e in enc})


def command(cmd, cwd, *, data=None, status=0, error=b"", emulated=False):
    env = {"LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", "")} if emulated else {}
    start = time.perf_counter_ns()
    p = subprocess.run(cmd, cwd=cwd, env=env, input=data, capture_output=True,
                       stdin=subprocess.DEVNULL if data is None else None,
                       timeout=30 if emulated else None)
    ns = time.perf_counter_ns() - start
    require((p.returncode, p.stderr) == (status, error),
            (cwd.name, cmd, p.returncode, p.stderr[:300], p.stdout[:300]))
    return ns, p.stdout


def put(folder, files):
    for path, data in files.items():
        dest = folder / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


def invoke(compiler, folder, args, job, *, failure=None, mapped=False):
    image = folder / "image"
    flags = ["--strict-borrows"] if failure and failure["strict"] else []
    checking = job == "check"
    error = b""
    if checking:
        options = ["check", "--json", *flags, *args]
    else:
        if mapped:
            flags += ["--map", "table"]
        options = ["build", *flags, *args, "-o", "image", "--target", job]
        if failure:
            error = f"{failure['message']} {failure['combinedByte']}\n".encode()
    ns, stdout = command([*compiler, *options], folder, status=2 if failure else 0,
                         error=error, emulated=len(compiler) > 1)
    require(not (folder / "table").exists(), (folder, "unexpected map"))
    if checking or failure:
        require(not image.exists() and (checking or not stdout), (folder, options))
        return ns, stdout
    require(not stdout and os.access(image, os.X_OK), (folder, options))
    data = image.read_bytes()
    image.unlink()
    return ns, data


def prepare(root):
    paths = {"oil.oil", "SHA256SUMS", f"{TELEMETRY}/requests.csv",
             *(f"seeds/oil-{target}" for target in TARGETS),
             *(f"tests/{path}.oil" for path, _, _ in BAD.values()),
             *(path for path in EXPECTED.values() if isinstance(path, str))}
    paths.update(*CASES.values())
    selfhost.archive(root, PIN, {"bootstrap/" + path for path in paths})
    source = root / "bootstrap"
    manifest = (source / "SHA256SUMS").read_text().splitlines()
    emulator = shutil.which(os.environ.get("QEMU_AARCH64", "qemu-aarch64"))
    require(emulator, "set QEMU_AARCH64 to a local qemu-aarch64")
    hosts, formatters = {}, {}
    for target in TARGETS:
        prefix = [] if target == X64 else [str(Path(emulator).resolve())]
        seed = source / f"seeds/oil-{target}"
        require(f"{sha(seed.read_bytes())}  seeds/oil-{target}" in manifest, target)
        seed.chmod(0o700)
        hosts[target] = [*prefix, seed]
        fmt = root / f"ofmt-{target}"
        fmt.write_bytes(invoke(hosts[X64], source, OFMT, target)[1])
        fmt.chmod(0o700)
        formatters[target] = [*prefix, fmt]
    return source, hosts, formatters


def forms(root, fmts, files):
    variants = {"original": files, "compact": {k: compact(s) for k, s in files.items()}}
    for before, after in (("original", "formatted"), ("compact", "expanded")):
        out = variants[after] = {}
        for path, data in variants[before].items():
            text = out[path] = command(fmts[X64], root, data=data)[1]
            require(tokens(text) == tokens(data), (path, "ofmt token drift"))
            require(command(fmts[X64], root, data=text)[1] == text, (path, "not idempotent"))
            require(command(fmts[ARM], root, data=data, emulated=True)[1] == text, (path, ARM))
            require(compact(text) == variants["compact"][path], (path, "round trip"))
    return variants


def smoke(root, source, name, target, image, hosts, fmts):
    if name in ("compiler", "ofmt"):
        binary = (hosts if name == "compiler" else fmts)[target][-1]
        require(image == binary.read_bytes(), (name, target, "rebuild differs"))
        return
    path = root / "program"
    path.write_bytes(image)
    path.chmod(0o700)
    args = ["--version"] if name == "odu" else []
    data = (source / TELEMETRY / "requests.csv").read_bytes() if name == "telemetry" else b""
    expected = EXPECTED[name]
    if isinstance(expected, str):
        expected = (source / expected).read_bytes()
    output = command([*hosts[target][:-1], path, *args], root, data=data, emulated=target == ARM)[1]
    require(output == expected, (name, target, output[:100]))
    return dict(args=args, stdin_sha256=sha(data), stdout_sha256=sha(output))


def accepted(root, source, hosts, fmts, enc, refs):
    cases = {}
    for name, paths in CASES.items():
        args = paths[:1] if name in IMPORTS else paths
        files = {p: (source / p).read_bytes() for p in paths}
        variants = forms(root, fmts, files)
        row = cases[name] = dict(args=args, sources={}, images={})
        images = {}
        for mode in MODES:
            folder = root / name / mode
            bundle = variants[mode]
            put(folder, bundle)
            info = row["sources"][mode] = metadata(bundle, enc)
            for host, compiler in hosts.items():
                for target in TARGETS:
                    image = invoke(compiler, folder, args, target)[1]
                    check_elf(image, target)
                    require(images.setdefault(target, image) == image, (name, mode, host, target))
                    refs[name, target, mode] = image
                raw = invoke(compiler, folder, args, "check")[1]
                report = json.loads(raw)
                require(report["schema"] == "oil.check.v1" and report["ok"] is True
                        and not report["diagnostics"] and report["imageBytes"] == len(images[host])
                        and report["sourceBytes"] == info["bytes"] + len(paths) - 1, (name, report))
                common = {k: v for k, v in report.items() if k not in ("sourceBytes", "imageBytes")}
                require(row.setdefault("check", common) == common, (name, mode, host, report))
                if host == X64:
                    refs[name, "check", mode] = raw
        for target, image in images.items():
            output = smoke(root, source, name, target, image, hosts, fmts)
            row["images"][target] = dict(sha256=sha(image), bytes=len(image), smoke=output)
        refs[name, "ofmt"] = [(variants["compact"][p], variants["expanded"][p]) for p in paths]
    return cases


def invalid_inputs(source):
    for name, (path, code, message) in BAD.items():
        path = f"tests/{path}.oil"
        yield name, {path: (source / path).read_bytes()}, code, message
    for name, (case, old, new, code, message) in MUTATIONS.items():
        files = {p: (source / p).read_bytes() for p in CASES[case]}
        path = CASES[case][-1]
        require(files[path].count(old) == 1, name)
        files[path] = files[path].replace(old, new)
        yield name, files, code, message


def location(files, offset):
    # The only multi-file failure has one imported sibling after the root.
    *prior, path = files
    data = files[path]
    stream = [m for m in TOKEN.finditer(data) if not m[0].startswith(b"//")]
    for i, match in enumerate(stream):
        if match.start() == offset:
            combined = sum(len(files[p]) + 1 for p in prior) + offset
            coords = dict(byte=offset, combinedByte=combined, line=1 + data.count(b"\n", 0, offset),
                          column=offset - data.rfind(b"\n", 0, offset))
            return dict(file=path, index=i, token=match[0].decode()), coords
    raise ValueError(f"{path}: expected a token at {offset}")


def rejections(root, source, hosts, fmts):
    results = {}
    for name, files, kind, message in invalid_inputs(source):
        args = list(files)[:1]
        row = results[name] = dict(code=kind, message=message, strict=name == "strict", layouts={})
        for mode, bundle in forms(root, fmts, files).items():
            folder = root / "bad" / name / mode
            put(folder, bundle)
            for host, compiler in hosts.items():
                raw = invoke(compiler, folder, args, "check", failure=row)[1]
                report = json.loads(raw)
                diag, = report["diagnostics"]
                at, coords = location(bundle, diag["byte"])
                require(row.setdefault("at", at) == at, (name, mode, "moved diagnostic"))
                expected = dict(code=kind, message=message, file=at["file"], **coords)
                require(report == dict(schema="oil.check.v1", ok=False, diagnostics=[expected]),
                        (name, mode, host, report))
                saved = dict(**coords, files={k: sha(v) for k, v in bundle.items()}, check_sha256=sha(raw))
                require(row["layouts"].setdefault(mode, saved) == saved, (name, mode, host))
                for target in TARGETS:
                    for mapped in (False, True):
                        invoke(compiler, folder, args, target, failure={**row, **coords}, mapped=mapped)
    return results


def legacy_control(root, source, compiler, cases, refs):
    from bench.agent.source_cost import lex, rewrite

    path, = CASES["interleave"]
    original = (source / path).read_bytes()
    old = rewrite(lex(original.decode()), {}).encode()
    folder = root / "legacy"
    put(folder, {path: old})
    report = json.loads(invoke(compiler, folder, [path], "check")[1])
    require(report["ok"] and report["tokens"] == cases["interleave"]["check"]["tokens"] - 2
            and code(old) != code(original), "legacy closer control changed")
    for target in TARGETS:
        image = invoke(compiler, folder, [path], target)[1]
        require(image == refs["interleave", target, "original"], ("legacy control", target))
    return dict(case="interleave", sha256=sha(old), check=report, same_images=list(TARGETS))


def preflight(root):
    enc = encoders()
    source, hosts, fmts = prepare(root)
    refs = {}
    cases = accepted(root, source, hosts, fmts, enc, refs)
    bad = rejections(root, source, hosts, fmts)
    legacy = legacy_control(root, source, hosts[X64], cases, refs)
    return dict(cases=cases, rejected=bad, legacy=legacy), hosts, fmts[X64], refs


def schedule():
    rng = random.Random(SEED)
    jobs = [(name, job) for name in CASES for job in JOBS]
    for _ in range(WARMUPS + RUNS):
        yield [(name, job, rng.sample(MODES, len(MODES)) if job != "ofmt" else ["compact"])
               for name, job in rng.sample(jobs, len(jobs))]


def measure(root, cases, compiler, fmt, refs):
    rounds = []
    for jobs in schedule():
        rows = []
        for name, job, order in jobs:
            times = []
            for mode in order:
                if job == "ofmt":
                    # One stdin/stdout process per file, as required by ofmt.
                    elapsed = 0
                    for data, expanded in refs[name, job]:
                        ns, text = command(fmt, root, data=data)
                        require(text == expanded, (name, "formatter output changed"))
                        elapsed += ns
                else:
                    args = cases[name]["args"]
                    elapsed, output = invoke(compiler, root / name / mode, args, job)
                    require(output == refs[name, job, mode], (name, job, mode, "output changed"))
                times.append(elapsed)
            rows.append([f"{name}/{job}", "".join(m[0] for m in order), *times])
        rounds.append(rows)
    return rounds


def collect(root):
    env = selfhost.host(10)
    env["affinity"] = sorted(os.sched_getaffinity(0))
    env["filesystem"] = subprocess.check_output(["stat", "-fc", "%T", root], text=True).strip()
    evidence, hosts, fmt, refs = preflight(root)
    env["qemu"] = subprocess.check_output([hosts[ARM][0], "--version"], text=True).splitlines()[0]
    env["utc_start"] = datetime.now(timezone.utc).isoformat()
    env["load_start"] = os.getloadavg()
    rounds = measure(root, evidence["cases"], hosts[X64], fmt, refs)
    env["utc_end"] = datetime.now(timezone.utc).isoformat()
    env["load_end"] = os.getloadavg()
    return dict(**SETTINGS, environment=env, evidence=evidence, rounds_ns=rounds)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a new file")
    if platform.system() != "Linux" or platform.machine() != "x86_64" or 10 not in os.sched_getaffinity(0):
        parser.error("collection requires Linux x64 with CPU 10 available")
    os.sched_setaffinity(0, {10})
    with tempfile.TemporaryDirectory(prefix="oil-format-") as tmp:
        report = collect(Path(tmp))
    with args.output.open("x") as out:
        # Keep each trial group on one line, including actual execution order.
        rounds = report.pop("rounds_ns")
        out.write(json.dumps(report, indent=2)[:-2] + ',\n  "rounds_ns": [\n')
        out.write(",\n".join("    [\n" + ",\n".join("      " + json.dumps(r) for r in rows)
                            + "\n    ]" for rows in rounds))
        out.write("\n  ]\n}\n")


if __name__ == "__main__":
    main()
