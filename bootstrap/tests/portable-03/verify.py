#!/usr/bin/env python3
"""Replay the portable 0.2 sources and the typed map on all six shipping paths."""
import argparse
from contextlib import closing
from functools import lru_cache
import json
import os
from pathlib import Path
import platform
import re
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from drivers import BOOT, HERE, HOST, LINUX, ROOT, TARGETS, compilers, digest, release_tree, run

LIB = BOOT / "lib/portable"
LEGACY = ("lang.generic-option-field", "lang.slice-result", "lang.array-get",
          "lang.record-option-layout", "lang.typed-result")
PROBES = ("reject.missing-native", "reject.missing-stdout", "reject.wide-update",
          "os.clock", "os.stdin-byte", "lang.option-array-field")
MODULES = ("text", "binary", "collection", "stream", "time")
EXAMPLES = {**{name: (name,) for name in MODULES}, "map": ("map", "collection"),
            "migrate": ("map", *MODULES)}


@lru_cache(maxsize=None)
def snapshot(path):
    return path.read_bytes()


def inputs(name, *libraries):
    files = {"lib-" + key + ".oil": snapshot(LIB / (key + ".oil"))
             for key in ("types", *libraries)}
    files[name + ".oil"] = snapshot(HERE / (name + ".oil"))
    return files


def example(name):
    files = inputs(name, *EXAMPLES[name])
    return name, files, snapshot(HERE / (name + ".out")), None, b""


def guide():
    """Extract the public declarations and runnable examples from the tested bytes."""
    api, examples = {}, {}
    for name in EXAMPLES:
        _, files, output, _, _ = example(name)
        source = files.pop(name + ".oil")
        examples[name] = dict(libraries=list(files), source=source.decode(), stdout=output.decode())
        for file, data in files.items():
            if file not in api:
                declarations = re.findall(r"^(?:record .+|enum .+|fn [^{]+(?:\{[^}]*\})?(?= \{))",
                                          data.decode(), re.MULTILINE)
                api[file] = [" ".join(line.split()) for line in declarations]
                assert len(api[file]) == len(re.findall(rb"^(?:record|enum|fn) ", data, re.MULTILINE)), file
    return dict(api=api, examples=examples)


def point(sources, name, byte, code, message):
    """The drivers report a point, with file-local and combined byte offsets."""
    prefix = sources[name][:byte]
    index = list(sources).index(name)
    combined = byte + sum(len(data) + 1 for data in list(sources.values())[:index])
    return dict(code=code, message=message, file=name, byte=byte, combinedByte=combined,
                line=prefix.count(b"\n") + 1, column=byte - prefix.rfind(b"\n"))


def legacy_field_error(target):
    # Pin v0.2's diagnostics independently of the active capability matrix.
    if target.startswith("wasm"):
        return "wasm.field-type", "expected scalar field"
    if target == "windows-x64":
        return "check", "expected integer, bool or option field"
    return "check", "expected integer, bool, option or type parameter field"


def cases(matrix, release, target, old):
    row = matrix["targets"][target]
    wasm, pe = target.startswith("wasm"), target == "windows-x64"
    for key in LEGACY + PROBES:
        case = matrix["fixtures"][key]
        if key in LEGACY:
            # Both compiler generations receive exactly the archived source.
            assert key in row["supported"], (target, key)
            data = snapshot(release.parent / case["path"])
            assert digest(data) == case["sha256"], case["path"]
        else:
            data = case["source"].encode()
        name = key + ".oil"
        sources = {name: data}
        pinned = row["rejected"].get(key)
        assert (pinned is None) == (key in row["supported"]), (target, key)
        if key == "lang.option-array-field":
            assert pinned is None and data == b"record Row(data: [option<u64>; 2]);\nfn main() -> unit {}\n"
            if old:
                byte = data.index(b"[" if wasm else b"data:")
                yield key, sources, None, point(sources, name, byte, *legacy_field_error(target)), b""
            else:
                yield key, sources, b"", None, b""
        elif pinned:
            issue = point(sources, name, pinned["byte"], pinned["code"], pinned["message"])
            assert all(issue[k] == v for k, v in pinned.items()), (key, issue, pinned)
            yield key, sources, None, issue, b""
        else:
            expected = case["stdout"].encode()
            yield key, sources, expected, None, case.get("stdin", "").encode()

    for name in MODULES:
        yield example(name)

    files = inputs("missing-native", "binary")
    byte = files["missing-native.oil"].index(b"packed_slice" if pe else b"portable_read_u16be")
    issue = point(files, "missing-native.oil", byte,
                  "wasm.missing-effect" if wasm else "check" if pe else "effect",
                  "missing effect for helper call" if pe else "missing effect")
    yield "missing-native", files, None, issue, b""

    if old:
        # Same grammar boundary as the frozen HOST-1 array-field probe.
        files = inputs("map", *EXAMPLES["map"])
        byte = files["lib-map.oil"].index(b"[u64;" if wasm else b"keys:")
        issue = point(files, "lib-map.oil", byte, *legacy_field_error(target))
        yield "map", files, None, issue, b""
    else:
        yield example("map")
        yield example("migrate")
        # omac's native UI lives in a second target. All starters must
        # keep the same Oil.pack model and tests portable.
        starter = BOOT / "tools/omac/mac-app/src"
        model = snapshot(starter / "timer.oil")
        yield "mac-app-core", {"timer.oil": model, "main.oil": snapshot(starter / "main.oil")}, b"1498\n", None, b""
        tests = (b"fn main() -> unit needs { stdout } {\n"
                 b"    if test_pause_resume() && test_late_tick() && test_injected_clock() { print(3) }\n"
                 b"}\n")
        yield "mac-app-tests", {"timer.oil": model, "tests.oil": tests}, b"3\n", None, b""
        files = inputs("bad-layout", "map", "collection")
        byte = files["bad-layout.oil"].index(b"portable_empty();") + len(b"portable_empty()")
        issue = point(files, "bad-layout.oil", byte, "wasm.binding-type" if wasm else "check",
                      "binding type mismatch")
        yield "bad-layout", files, None, issue, b""


def check_case(target, driver, compile_source, execute, key, sources, expected, issue, data):
    for name, content in sources.items():
        Path(name).write_bytes(content)
    output = Path(key + (".exe" if target == "windows-x64" else ".bin"))
    evidence = {"inputs": [{"file": k, "sha256": digest(v)} for k, v in sources.items()]}

    def invoke(arguments):
        args = []
        for arg in arguments:
            if arg == "{source}":
                args.extend(sources)
            else:
                args.append(arg.format(target=target, output=output.name))
        return compile_source(args)

    status = driver["errorExit"] if issue else 0
    if driver["checkArgs"]:
        check = invoke(driver["checkArgs"])
        assert check.returncode == status and not check.stderr, (target, key, check)
        report = json.loads(check.stdout)
        assert report["schema"] == "oil.check.v1" and report["ok"] is (issue is None), report
        assert report.get("status", status) == status, report
        assert report["diagnostics"] == ([issue] if issue else []), (target, key, issue, report)
    stderr = b""
    if issue:
        name, byte = issue["file"], issue["byte"]
        pos = f'{issue["line"]}:{issue["column"]}'
        message, combined = issue["message"], issue["combinedByte"]
        if target.startswith("wasm"):
            number = list(sources).index(name) + 1
            assert issue["code"] == "wasm." + HOST["WASM_CODES"][message]
            stderr = f"input {number}:{pos}: {message} {combined}\n".encode()
        elif target == "windows-x64":
            stderr = f"{name}:{pos}: {message} at byte {byte}\n".encode()
        else:
            stderr = f"{message} {combined}\n".encode()
    built = invoke(driver["buildArgs"])
    assert (built.returncode, built.stdout, built.stderr) == (status, b"", stderr), (target, key, stderr, built)
    if issue:
        assert not output.exists(), (target, key, output)
        return dict(evidence, diagnostic=issue)
    image = output.read_bytes()
    HOST["verify_image"](target, image)
    evidence["imageSha256"] = digest(image)
    if execute:
        result = execute(output.resolve(), data)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), (target, key, expected, result)
        evidence["stdoutSha256"] = digest(result.stdout)
    return evidence


def exercise(work, boot, release, matrix):
    old = boot == release
    results = {}
    work.mkdir()
    with closing(compilers(boot, work)) as paths:
        for target, tool, mode, compile_source, execute in paths:
            driver = matrix["targets"][target]["driver"]
            checks = {}
            folder = work / target
            folder.mkdir()
            previous = Path.cwd()
            try:
                os.chdir(folder)
                for case in cases(matrix, release, target, old):
                    checks[case[0]] = check_case(target, matrix["drivers"][driver], compile_source, execute, *case)
            finally:
                os.chdir(previous)
            ran = sum("stdoutSha256" in c for c in checks.values())
            rejected = sum("diagnostic" in c for c in checks.values())
            print(f"{work.name} {target} ({mode})  {len(checks) - rejected} built, "
                  f"{ran} ran, {rejected} rejected", flush=True)
            results[target] = dict(driver=driver, compilerSha256=digest(tool.read_bytes()),
                                   execution=mode, cases=checks)
    assert set(results) == set(TARGETS)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-all", action="store_true", help="fail if any execution was skipped")
    parser.add_argument("--report", type=Path, help="write evidence to a new JSON file")
    args = parser.parse_args()
    if not __debug__ or platform.system() != "Linux" or platform.machine() not in LINUX:
        parser.error("use Python with assertions on Linux x64 or ARM64")
    raw = HOST["MATRIX"].read_bytes()
    matrix = json.loads(raw)
    assert matrix["schema"] == "oil.capabilities.v1"
    assert {k for k, v in matrix["targets"].items() if v["tier"] == "shipping"} == set(TARGETS)
    revision = run(["git", "rev-parse", "HEAD"], ROOT).stdout.decode().strip()
    report = dict(schema="oil.portable.run.v1", revision=revision, baseline=matrix["baseline"],
                  baselineCommit=matrix["baselineCommit"], matrixSha256=digest(raw),
                  host=LINUX[platform.machine()], drivers=matrix["drivers"], guide=guide())
    with tempfile.TemporaryDirectory(prefix="oil-portable-") as directory:
        work = Path(directory).resolve()
        release = release_tree(work, matrix)
        for label, boot in (("baselineRuns", release), ("candidateRuns", BOOT)):
            report[label] = exercise(work / label, boot, release, matrix)
    report["complete"] = all("stdoutSha256" in case or "diagnostic" in case
                             for label in ("baselineRuns", "candidateRuns")
                             for row in report[label].values() for case in row["cases"].values())
    if args.report:
        with args.report.open("x") as output:
            json.dump(report, output, indent=2)
            output.write("\n")
    if args.require_all and not report["complete"]:
        raise SystemExit("Missing execution with --require-all. Check QEMU, Wine and Node.")


if __name__ == "__main__":
    main()
