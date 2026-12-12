"""Prepare the Apple tools suite on Linux or verify a returned report offline."""

import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from bench import freestanding, streams
from bench.agent.regression import compare
from bootstrap.targets.macos.verify import verify_image

measure = import_module("bench.agent.apple-tools.measure")
BOOT = ROOT / "bootstrap"
MAC = BOOT / "targets/macos"
SOURCES = {name: streams.SOURCES[name] for name in
           ("ohead", "otail", "ocut", "ouniq", "opaste", "otr", "owc")}
SOURCES.update({name: freestanding.SOURCES[name] for name in ("oawk", "ojq")})


def fixtures():
    """Build independent reference bytes, without running either participant."""
    stream, outputs = streams.fixtures()
    inputs = {"stream": stream}
    cases = {}

    def add(name, tool, flags, source, expected):
        cases[name] = {"oil": ["o" + tool, *flags], "native": ["/usr/bin/" + tool, *flags],
                       "stdin": "data/" + source, "stdout": measure.identity(expected)}

    for name, (tool, flags) in streams.CASES.items():
        if name == "unique_count":
            continue
        if name == "paste_serial":
            flags = ["-s", "-d", ",", "-"]  # BSD paste needs an explicit operand.
        add(name, tool, flags, "stream", outputs[name])
        if tool == "wc":
            # BSD wc pads a single count with leading ASCII spaces. Enumerate
            # the exact raw outputs through an eight-column field, excluding LF.
            digits = outputs[name].removesuffix(b"\n")
            cases[name]["wc_stdout"] = [
                measure.identity(digits.rjust(width, b" ") + b"\n")
                for width in range(len(digits), 9)
            ]
    # The stream ends with exactly one singleton. Avoid GNU/BSD -c padding.
    add("singletons", "uniq", ["-u"], "stream", stream.splitlines(keepends=True)[-1])

    csv, selected = bytearray(), bytearray()
    total = 0
    for i in range(65536):
        value = i * 37 % 100
        total += value
        csv.extend(f"item-{i},region-{i % 31},{value},ok\n".encode())
        if value >= 95:
            selected.extend(f"region-{i % 31} item-{i}\n".encode())
    inputs["csv"] = bytes(csv)
    add("sum", "awk", ["-F,", "{ s += $3 } END { print s }"], "csv", f"{total}\n".encode())
    add("filter", "awk", ["-F,", "$3 >= 95 { print $2, $1 }"], "csv", selected)

    events, paths, names, accepted = bytearray(), bytearray(), bytearray(), bytearray()
    for i in range(16384):
        name = f"reader-{i % 4721:04}" if i % 97 else 'Café "West"'
        path = f"/api/region/{i % 13}/records/{i}"
        event = {"id": i, "user": {"name": name}, "path": path, "ok": i % 3 != 2}
        events.extend((json.dumps(event, separators=(",", ":")) + "\n").encode())
        paths.extend((path + "\n").encode())
        names.extend((name + "\n").encode())
        if event["ok"]:
            accepted.extend((name + "\n").encode())
    inputs["events"] = bytes(events)
    add("paths", "jq", ["-r", ".path"], "events", paths)
    add("names", "jq", ["-r", ".user.name"], "events", names)
    add("accepted", "jq", ["-r", "select(.ok) | .user.name"], "events", accepted)
    return inputs, cases


def checked_seed(target):
    name = "seeds/oil-" + target
    seed = BOOT / name
    hashes = [line.split() for line in (BOOT / "SHA256SUMS").read_text().splitlines()]
    if [sha for sha, path in hashes if path == name] != [measure.identity(seed.read_bytes())["sha256"]]:
        raise ValueError(f"bootstrap checksum mismatch: {target}")
    return seed


def prepare(root, *, self_test=False):
    host = {("Linux", "x86_64"): "linux-x64", ("Linux", "aarch64"): "linux-arm64"}.get(
        (platform.system(), platform.machine()))
    if not host:
        raise ValueError("prepare on Linux x64 or ARM64")
    seed = checked_seed(host)
    mac_seed = checked_seed("macos-arm64")
    inputs, cases = fixtures()
    root.mkdir()
    plan = {"files": {}, "tools": {}, "cases": cases, "environment": measure.ENV,
            "io": "regular files", "expected_exit": 0, "expected_stderr": ""}

    def stage(name, data):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        plan["files"][name] = measure.identity(data)

    stage("measure.py", (HERE / "measure.py").read_bytes())
    stage("oil-macos", mac_seed.read_bytes())
    (root / "oil-macos").chmod(0o755)
    for path in sorted(set().union(*SOURCES.values())):
        stage("src/" + path, (BOOT / path).read_bytes())
    for name, data in inputs.items():
        stage("data/" + name, data)

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        compiler = work / "compiler"
        subprocess.run([MAC / "rebuild.sh", compiler], check=True, timeout=120,
                       env={"PATH": "/usr/bin:/bin", "OIL_SEED": str(seed)})
        if (compiler / "oil-macos").read_bytes() != (root / "oil-macos").read_bytes():
            raise ValueError("cross-compiler did not reproduce the Mac seed")
        verify_image((root / "oil-macos").read_bytes())
        for tool, sources in SOURCES.items():
            measure.build(seed, root, sources, work / tool)
            image = work / (tool + "-mac")
            measure.build(compiler / "oil-cross", root, sources, image)
            data = image.read_bytes()
            verify_image(data)
            plan["tools"][tool] = {"sources": sources, "image": measure.identity(data)}
        for spec in cases.values():
            measure.invoke(root, work, spec, "oil")
        if self_test:
            smoke_test(root, work, cases)
    measure.verify_files(root, plan)
    (root / "plan.json").write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n")
    return plan


def smoke_test(root, work, cases):
    """Additional Linux-only checks. No timings enter a report."""
    emulator = os.environ.get("QEMU_AARCH64")
    if emulator:
        sys.path.insert(0, str(MAC))
        from verify_shared import execute
    for spec in cases.values():
        if Path(spec["native"][0]).exists():
            measure.invoke(root, work, spec, "native")
        elif spec["native"][0] != "/usr/bin/jq":
            raise ValueError(f"missing Linux peer: {spec['native'][0]}")
        if emulator:
            tool, *args = spec["oil"]
            image = (work / (tool + "-mac")).read_bytes()
            result = execute(work, [emulator], image, args, (root / spec["stdin"]).read_bytes())
            if result.returncode or result.stderr or measure.identity(result.stdout) != spec["stdout"]:
                raise ValueError(f"{spec['oil']} ARM64 replay failed: exit {result.returncode}, "
                                 f"stderr {result.stderr[:200]!r}, stdout {result.stdout[:100]!r}")
    if emulator:
        print(f"Checked {len(cases)} ARM64 cases using the Linux syscall adapter")


def analyze(plan, report):
    """Recompute all quantities from the actual sequence of measured pairs."""
    if (report["schema"] != measure.SCHEMA or not identical(report["plan"], plan)
            or report["clock"] != "perf_counter_ns" or type(report["warmups"]) is not int
            or report["warmups"] != measure.WARMUPS
            or report["columns"] != ["case", "first", "oil_ns", "native_ns"]):
        raise ValueError("report does not match this suite, build, or inputs")
    host = report["host"]
    if (host["system"], host["machine"]) != ("Darwin", "arm64") or not all(
            isinstance(host[k], str) and host[k] for k in ("macos", "kernel", "cpu", "python")):
        raise ValueError("expected native Apple silicon host details")
    peers = report["peers"]
    if peers.keys() != {case["native"][0] for case in plan["cases"].values()}:
        raise ValueError("missing or extra native peers")
    counts = {spec["native"][1]: spec["wc_stdout"] for spec in plan["cases"].values()
              if "wc_stdout" in spec}
    observed = report.get("wc_stdout", {})
    if not isinstance(observed, dict) or observed.keys() != counts.keys():
        raise ValueError("missing or extra wc outputs")
    for flag, choices in counts.items():
        if not any(identical(observed[flag], expected) for expected in choices):
            raise ValueError(f"invalid wc {flag} output")
    for path, image in peers.items():
        if path == "/usr/bin/jq" and image is None:
            continue
        compare.check_hash(image["sha256"], path)
        if type(image["bytes"]) is not int or image["bytes"] <= 0:
            raise ValueError(f"{path}: invalid image size")
    jobs = measure.jobs_for(plan, peers)
    schedule = measure.schedule(jobs, report["runs"], report["seed"])
    for i, (row, order) in enumerate(zip(report["rounds"], schedule, strict=True)):
        for pair, expected in zip(row, order, strict=True):
            name, first, oil, native = pair
            if (name, first) != expected:
                raise ValueError(f"unexpected case or side order in round {i}")
            compare.check_times([oil, native], 2, name)
    results = measure.summarize(plan["cases"], report["rounds"])
    if not identical(results, report["summary"]):
        raise ValueError("statistics disagree with raw samples")
    return results


def identical(left, right):
    # JSON booleans and numbers can compare equal in Python.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
        right, sort_keys=True, allow_nan=False)


def table(report, results):
    host = report["host"]
    print(f"{host['cpu']}, macOS {host['macos']}, {report['runs']} measured pairs per case, "
          f"shuffle seed {report['seed']}. Negative changes favor Oil.\n")
    print("| Case | Oil / system | Oil ms | System ms | Paired change % [95% interval] | Oil W/T/L | Oil |")
    print("|---|---|---:|---:|---:|---:|---|")
    for name, row in results.items():
        spec = report["plan"]["cases"][name]
        tool = spec["oil"][0]
        peer = spec["native"][0]
        label = f"| {name} | `{tool}` / `{peer}` |"
        if row["status"] == "unavailable":
            print(label + " — | — | — | — | unavailable |")
            continue
        low, high = row["interval_95_pct"]
        print(f"{label} {row['oil_ms']:.4f} | {row['native_ms']:.4f} | "
              f"{row['paired_median_pct']:+.2f} [{low:+.3f}, {high:+.3f}] | "
              f"{row['wins']}/{row['ties']}/{row['losses']} | {row['status']} |")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", type=Path, metavar="NEW_DIRECTORY")
    mode.add_argument("--check", type=Path, metavar="REPORT")
    mode.add_argument("--self-test", action="store_true")
    parser.add_argument("--json", action="store_true", help="return --check statistics as JSON")
    args = parser.parse_args()
    if args.json and not args.check:
        parser.error("--json requires --check")
    signal.signal(signal.SIGALRM, measure.timeout)
    try:
        if args.self_test:
            import unittest
            tests = unittest.defaultTestLoader.loadTestsFromName("bench.agent.apple-tools.test_run")
            if not unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful():
                sys.exit(1)
        elif args.prepare:
            plan = prepare(args.prepare.absolute())
            print(f"Prepared {len(plan['tools'])} verified builds and {len(plan['cases'])} checked "
                  f"cases in {args.prepare}")
        else:
            report = json.loads(args.check.read_bytes(), object_pairs_hook=compare.unique_keys)
            with tempfile.TemporaryDirectory() as tmp:
                results = analyze(prepare(Path(tmp) / "suite"), report)
            if args.json:
                print(json.dumps(results, indent=2, allow_nan=False))
            else:
                table(report, results)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
