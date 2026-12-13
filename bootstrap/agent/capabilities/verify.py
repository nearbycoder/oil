"""Build the Oil HOST-1 fixtures and compare the pinned support and diagnostic matrix."""

import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from corpus import BOOT, HERE, ROOT, digest, fixtures, source


MATRIX = HERE / "matrix.json"
LINUX = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}
INTEL = "macos-x64"
TARGETS = (*LINUX.values(), "macos-arm64", "windows-x64", "wasm", "wasm-runtime", "rust", INTEL)
# --locations emits text, without a code. Only these exact messages have an ID.
WASM_CODES = {
    ":": "expected-colon",
    "array index out of bounds": "array-bounds",
    "array_set result supports at most 3 option elements": "wide-update",
    "binding type mismatch": "binding-type",
    "cannot infer option payload": "unbound-option",
    "expected identifier": "identifier",
    "expected scalar field": "field-type",
    "generic functions are unsupported": "generic-functions",
    "in": "expected-in",
    "invalid result payload type": "result-payload",
    "missing effect": "missing-effect",
    "possible division by zero": "division",
    "range": "expected-range",
    "recursive record layout": "recursive-record",
    "requires --runtime": "runtime",
    "unknown binding": "unknown-binding",
    "unknown function": "unknown-function",
    "unknown type": "unknown-type",
    "unproved workspace index": "workspace-index",
    "unsupported effect": "unsupported-effect",
    "while requires --runtime": "runtime-while",
}


def run(command, cwd, *, env=None, data=b"", statuses=(0,), timeout=30):
    options = dict(cwd=cwd, input=data, env=env, timeout=timeout)
    if env and env.get("WINEPREFIX") and command[0] == env.get("WINE"):
        # The private Wine server can keep a pipe open after the child exits.
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            proc = subprocess.run(command, stdout=out, stderr=err, **options)
            out.seek(0)
            err.seek(0)
            proc.stdout, proc.stderr = out.read(), err.read()
        proc.stderr = proc.stderr.removeprefix(b"ntsync: up and running.\n")
    else:
        proc = subprocess.run(command, capture_output=True, **options)
    if proc.returncode not in statuses:
        raise AssertionError((command, proc.returncode, proc.stdout[:500], proc.stderr[:500]))
    return proc


def start_wine_server(work, env):
    """Keep this fresh prefix alive between PE probes. The caller drains it with -w."""
    wine = env["WINE"]
    server = Path(shutil.which(wine) or wine).with_name("wineserver")
    if server.is_file():
        Path(env["WINEPREFIX"]).mkdir(mode=0o700)
        subprocess.run([server, "-p10"], env=env, cwd=work, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=30)


def prepare(work, seed):
    profile = work / "profile"
    run([seed, "build", "--must-use", "--strict-borrows", BOOT / "agent/profile/profile.oil",
         "-o", profile], work)
    language = json.loads(run([profile, "language"], work).stdout)
    inventory = json.loads(run([profile, "list"], work).stdout)
    if language != json.loads((BOOT / "agent/profile/language.json").read_bytes()):
        raise AssertionError("Stale embedded language profile")
    builtins = json.loads((BOOT / "agent/builtins.json").read_bytes())
    if any(inventory[k] != builtins[k] for k in ("targets", "capabilities", "builtins")):
        raise AssertionError("Stale embedded builtin inventory")
    if language["schema"] != "oil.profile.language.v1" or not language["ok"]:
        raise AssertionError("Expected oil.profile.language.v1")
    if (language["drivers"]["linux"]["targets"] != inventory["targets"]
            or set(inventory["targets"]) != set(LINUX.values())):
        raise AssertionError("The Linux targets differ from the profile")
    drivers = {}
    for name, driver in language["drivers"].items():
        drivers[name] = {"checkArgs": driver["checkArgs"], "buildArgs": driver["buildArgs"],
                         "errorExit": driver.get("checkErrorExit", 2),
                         "codeSource": "matrix" if name.startswith("wasm") else "compiler",
                         "columnUnit": "unicode-scalar" if name == "rust" else "utf8-byte"}
    # Intel shares the Darwin CLI, but has its own compiler and capability results.
    drivers[INTEL] = drivers["macos-arm64"]
    cases = {}
    for key, case in fixtures(language, inventory):
        if key in cases:
            raise AssertionError(f"Duplicate fixture {key}")
        cases[key] = case
    plan = json.loads((ROOT / "docs/oil-0.3.json").read_bytes())
    matrix = {"schema": "oil.capabilities.v1", "baseline": plan["baseline"],
              "baselineCommit": plan["baselineCommit"], "profile": language["schema"],
              "drivers": drivers, "fixtures": cases, "targets": {}}
    return matrix, language


def compiler(target, work, args):
    """Return compiler command, program runner, execution kind, Wine environment."""
    seed, host = args.seed, LINUX[platform.machine()]
    if target in LINUX.values():
        if target == host:
            return [seed], [], "native", None
        qemu = os.getenv("QEMU_AARCH64" if target == "linux-arm64" else "QEMU_X86_64")
        if qemu:
            guest = args.guest_seed or BOOT / "seeds" / f"oil-{target}"
            return [qemu, guest], [qemu], "qemu", None
        if args.guest_seed:
            raise ValueError("--guest-seed requires the matching QEMU environment variable")
        return [seed], None, "cross-build", None
    if target == "rust":
        binary = args.rust or work / "cargo/release/oil"
        if not args.rust:
            run(["cargo", "build", "--locked", "--offline", "--release", "--bin", "oil",
                 "--target-dir", work / "cargo"], ROOT, timeout=300)
        return [binary], [], "native", None
    targets = BOOT / "targets"
    if target.startswith("macos"):
        folder = "macos-x64" if target == INTEL else "macos"
        directory = work / folder
        run([targets / folder / "rebuild.sh", directory], work, env=dict(os.environ, OIL_SEED=str(seed)))
        if target == INTEL and host == "linux-x64":
            return [directory / "oil-macos-x64"], [], "linux-adapter", None
        return [directory / ("oil-macos-x64" if target == INTEL else "oil-cross")], None, "cross-build", None

    wasm = target.startswith("wasm")
    folder, parts = (("wasm", "source binary compile") if wasm else
                     ("windows", "source expressions statements pe x64 main"))
    sources = [targets / folder / f"{part}.oil" for part in parts.split()]
    tool = work / f"oil-{folder}"
    if not tool.exists():
        run([seed, "build", *sources, "-o", tool], work)
    if wasm:
        return [tool], ["node", BOOT / "tests/portable/run.mjs"], "node", None
    wine = os.getenv("WINE")
    if not wine:
        return [tool], None, "cross-build", None
    env = dict(os.environ, WINEPREFIX=str(work / "prefix"), WINEDEBUG="-all",
               WINEDLLOVERRIDES="winemenubuilder.exe=d")
    pe = work / "oil.exe"
    run([tool, "build", *sources, "-o", pe], work)
    start_wine_server(work, env)
    # Isolate Wine's initial setup messages from diagnostic and runtime bytes.
    (work / "warmup.oil").write_text("fn main() -> unit {}\n")
    run([wine, pe, "check", "--json", "warmup.oil"], work, env=env, timeout=90)
    return [wine, pe], [wine], "wine", env


def diagnostic(proc, path, driver):
    """Keep the first real diagnostic. Reject unrelated failures or invalid locations."""
    if driver["checkArgs"] is None:
        if not proc.returncode:
            if proc.stderr or proc.stdout:
                raise AssertionError(proc)
            return None
        match = re.fullmatch(rb"input 1:(\d+):(\d+): (.+) (\d+)\n", proc.stderr)
        if proc.stdout or not match:
            raise AssertionError(proc)
        line, column, message, offset = match.groups()
        message = message.decode()
        result = {"code": "wasm." + WASM_CODES[message], "message": message,
                  "byte": int(offset), "line": int(line), "column": int(column)}
    else:
        report = json.loads(proc.stdout)
        if (proc.stderr or report["schema"] != "oil.check.v1" or report["ok"] is not (proc.returncode == 0)
                or len(report["diagnostics"]) != int(proc.returncode != 0)
                or report.get("status", proc.returncode) != proc.returncode):
            raise AssertionError(proc)
        if not proc.returncode:
            return None
        issue, = report["diagnostics"]
        if (issue["file"] != path.name or issue["code"] in ("", "io")
                or issue.get("combinedByte", issue["byte"]) != issue["byte"]):
            raise AssertionError(issue)
        result = {key: issue[key] for key in ("code", "message", "byte", "line", "column")}
    data = path.read_bytes()
    start = result["byte"]
    prefix = data[:start]
    tail = prefix.rsplit(b"\n", 1)[-1]
    if driver["columnUnit"] == "unicode-scalar":
        tail = tail.decode()
    if not (0 <= start <= len(data) and result["line"] == prefix.count(b"\n") + 1
            and result["column"] == len(tail) + 1):
        raise AssertionError((path.name, "invalid diagnostic location", result))
    return result


def verify_image(target, image):
    if target == "rust":
        target = LINUX[platform.machine()]
    if target in LINUX.values():
        machine = 62 if target == "linux-x64" else 183
        valid = image.startswith(b"\x7fELF\x02\x01") and int.from_bytes(image[18:20], "little") == machine
    elif target.startswith("macos"):
        cpu = b"\x07" if target == INTEL else b"\x0c"
        valid = image.startswith(b"\xcf\xfa\xed\xfe" + cpu + b"\0\0\x01")
    elif target == "windows-x64":
        offset = int.from_bytes(image[60:64], "little")
        valid = image.startswith(b"MZ") and image[offset:offset+6] == b"PE\0\0\x64\x86"
    else:
        valid = image.startswith(b"\0asm\x01\0\0\0")
    if not valid:
        raise AssertionError(f"Wrong image format or CPU for {target}")


def execute(path, case, runner, mode, env):
    for name, content in case.get("files", {}).items():
        (path.parent / name).write_bytes(content.encode())
    if mode == "linux-adapter":
        from linux_harness import executable
        path = executable(path.with_suffix(".elf"), path.read_bytes())
    if "env" in case:
        env = {**(env or os.environ), **case["env"]}
    args, data = case.get("args", []), case.get("stdin", "").encode()
    if mode.startswith("darwin-adapter"):
        from verify_shared import execute as adapted
        # The adapter runs in the current directory. Keep relative file
        # probes in the same private directory as the native runners.
        previous = Path.cwd()
        try:
            os.chdir(path.parent)
            proc = adapted(path.parent, runner, path.read_bytes(), args=args, data=data,
                           env=env, pixels=path.stem == "os.pixels")
        finally:
            os.chdir(previous)
    else:
        proc = run([*runner, path, *args], path.parent, env=env, data=data)
    if proc.returncode or proc.stdout != case["stdout"].encode() or proc.stderr != case.get("stderr", "").encode():
        raise AssertionError((path.name, case, proc.stdout, proc.stderr))


def exercise(target, work, args, matrix, language, expected):
    name = "linux" if target in LINUX.values() else target
    driver = matrix["drivers"][name]
    command, runner, mode, env = compiler(target, work, args)
    if mode == "linux-adapter":
        sys.path.insert(0, str(BOOT / "targets/macos-x64"))
    if target == "macos-arm64":
        if platform.machine() == "aarch64":
            runner, mode = [], "darwin-adapter"
        elif os.environ.get("QEMU_AARCH64"):
            runner, mode = [os.environ["QEMU_AARCH64"]], "darwin-adapter+qemu"
        if runner is not None:
            sys.path.insert(0, str(BOOT / "targets/macos"))
    if args.require_runs and runner is None:
        raise AssertionError(f"Missing runner for {target}")
    folder = work / ("test-" + target)
    folder.mkdir()
    supported, rejected, images, ran = [], {}, {}, []
    print(f"{target} ({mode})", flush=True)
    for key, case in matrix["fixtures"].items():
        path = folder / f"{key}.oil"
        path.write_bytes(source(case))
        suffix = ".exe" if target == "windows-x64" else ".app"
        output = folder / (key + suffix)
        params = dict(source=path.name, output=output.name, target=target)
        build = [*command, *(arg.format(**params) for arg in driver["buildArgs"])]
        check = driver["checkArgs"]
        first = [*command, *(arg.format(**params) for arg in check)] if check else build
        proc = run(first, folder, env=env, statuses=(0, driver["errorExit"]))
        issue = diagnostic(proc, path, driver)
        if expected is not None:
            pinned = expected["rejected"].get(key)
            if issue != pinned:
                raise AssertionError((target, key, "expected", pinned, "observed", issue))
        if issue:
            # Exercise the independent build refusal path for a known rejection.
            # Wasm already used build as its sole check above.
            if check:
                refusal = run(build, folder, env=env, statuses=(driver["errorExit"],))
                if refusal.stdout or issue["message"].encode() not in refusal.stderr:
                    raise AssertionError((target, key, issue, refusal))
            if output.exists():
                raise AssertionError(f"Rejected {key} left an output")
            rejected[key] = issue
            continue
        if key.startswith("reject."):
            raise AssertionError(f"{target} accepted {key}")
        if check:
            proc = run(build, folder, env=env)
            if proc.stdout or proc.stderr:
                raise AssertionError(proc)
        image = output.read_bytes()
        verify_image(target, image)
        images[key] = digest(image)
        supported.append(key)
        if runner is not None and "stdout" in case:
            execute(output, case, runner, mode, env)
            ran.append(key)

    profile = language["drivers"]["macos-arm64" if target == INTEL else name]
    dialect = language["dialects"][profile["dialect"]]
    for key, enabled in {
        "lang.signed-cells": bool(dialect["signedCells"]),
        "lang.collection-loop": bool(profile["collectionLoops"]),
        "lang.generic-enum": bool(dialect["genericEnums"]),
        "lang.interpolation": bool(dialect["interpolation"]),
        "lang.format": bool(profile["formatInterpolation"]),
        "lang.cleanup": bool(profile["blockCleanup"]),
        "lang.generic-function": profile["genericFunctions"],
        "lang.generic-record": bool(dialect["genericRecords"]),
        "lang.option-array-field": bool(dialect["genericRecords"] and dialect["genericRecords"]["arrayFields"]),
        "lang.record-result": bool(dialect["result"].get("maxArrayRecordPayloadWords")),
        "lang.array-with": bool(dialect["fixedArrays"]),
        "lang.option-array": bool(dialect["fixedArrays"] and dialect["fixedArrays"]["optionElements"]),
        "lang.typed-result": dialect["result"]["typed"],
        "lang.option-result": bool(dialect["result"]["optionSuccess"]),
    }.items():
        if (key in supported) != enabled:
            raise AssertionError(f"{target} differs from profile for {key}")
    if name == "linux" and any(k.startswith(("builtin.", "declares.")) for k in rejected):
        raise AssertionError(f"{target} differs from Linux inventory")
    tier = "experimental" if target == INTEL else "reference" if target == "rust" else "shipping"
    # Darwin accepts effect names for which it has no host operations.
    effects = sorted({effect for k in supported if k.startswith(("builtin.", "os."))
                      for effect in matrix["fixtures"][k]["needs"]})
    entry = {"tier": tier, "driver": name, "operationEffects": effects,
             "supported": supported, "rejected": rejected}
    if expected is not None and entry != expected:
        raise AssertionError(f"Stale target entry for {target}")
    matrix["targets"][target] = entry
    print(f"  {len(images)} built, {len(rejected)} rejected, {len(ran)} ran", flush=True)
    binary = Path(command[-1])
    return {"driver": name, "compiler": binary.name, "compilerSha256": digest(binary.read_bytes()),
            "execution": mode, "built": images, "ran": ran, "rejected": rejected}


def validate(expected, matrix):
    if {**expected, "targets": {}} != matrix:
        raise AssertionError("Stale matrix metadata, driver arguments or fixture corpus")
    if set(expected["targets"]) != set(TARGETS):
        raise AssertionError("Incomplete matrix")
    for target, entry in expected["targets"].items():
        supported = set(entry["supported"])
        rejected = set(entry["rejected"])
        if (not supported or not rejected or supported & rejected
                or len(supported) != len(entry["supported"])
                or supported | rejected != set(matrix["fixtures"])):
            raise AssertionError(f"Invalid fixture coverage for {target}")


def render(matrix):
    # One fixture or diagnostic per line, for reviewable compiler updates.
    rows = ["{"]
    for field, value in matrix.items():
        if field not in ("drivers", "fixtures", "targets"):
            rows.append(f'  "{field}": {json.dumps(value)},')
    for field in ("drivers", "fixtures"):
        rows.append(f'  "{field}": {{')
        rows.append(",\n".join(f'    "{k}": {json.dumps(v)}' for k, v in matrix[field].items()))
        rows.append("  },")
    rows.append('  "targets": {')
    targets = []
    for target, entry in matrix["targets"].items():
        body = [f'    "{target}": {{']
        for field in ("tier", "driver", "operationEffects"):
            body.append(f'      "{field}": {json.dumps(entry[field])},')
        body.append('      "supported": [')
        body.append(",\n".join("        " + json.dumps(k) for k in entry["supported"]))
        body.append('      ],\n      "rejected": {')
        body.append(",\n".join(f'        "{k}": {json.dumps(v)}' for k, v in entry["rejected"].items()))
        body.append("      }\n    }")
        targets.append("\n".join(body))
    rows.append(",\n".join(targets))
    rows.append("  }\n}\n")
    return "\n".join(rows).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    if platform.system() != "Linux" or platform.machine() not in LINUX:
        parser.error("Run this cross-target verifier on Linux x64 or ARM64")
    host = LINUX[platform.machine()]
    parser.add_argument("seed", type=Path, nargs="?", default=BOOT / "seeds" / f"oil-{host}")
    parser.add_argument("--guest-seed", type=Path, help="Compiler for the QEMU guest")
    parser.add_argument("--rust", type=Path, help="Reference CLI (default: build with Cargo offline)")
    parser.add_argument("--target", choices=TARGETS, action="append", help="Select one or more targets")
    parser.add_argument("--require-runs", action="store_true", help="Require QEMU and Wine when applicable")
    parser.add_argument("--record", type=Path, help="Write a complete candidate matrix to a NEW file")
    parser.add_argument("--report", type=Path, help="Save per-target evidence in a NEW file")
    args = parser.parse_args()
    if args.target and args.record:
        parser.error("--record always covers the full matrix")
    for key in ("seed", "guest_seed", "rust"):
        path = getattr(args, key)
        if path:
            setattr(args, key, path.resolve(strict=True))
    targets = TARGETS if args.record else args.target or TARGETS[:-1]
    expected = None if args.record else json.loads(MATRIX.read_bytes())
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        matrix, language = prepare(work, args.seed)
        if expected is not None:
            validate(expected, matrix)
        evidence = {}
        try:
            for target in dict.fromkeys(targets):
                entry = expected["targets"][target] if expected else None
                evidence[target] = exercise(target, work, args, matrix, language, entry)
        finally:
            if (work / "prefix").is_dir():
                server = Path(shutil.which(os.environ["WINE"])).with_name("wineserver")
                if server.is_file():
                    run([server, "-w"], work, env=dict(os.environ, WINEPREFIX=str(work / "prefix")))
        if args.record:
            with args.record.open("xb") as out:
                out.write(render(matrix))
        if args.report:
            revision = run(["git", "rev-parse", "HEAD"], ROOT).stdout.decode().strip()
            report = {"schema": "oil.capabilities.run.v1", "host": host, "revision": revision,
                      "seedSha256": digest(args.seed.read_bytes()),
                      "matrixSha256": digest((args.record or MATRIX).read_bytes()),
                      "drivers": matrix["drivers"], "targets": evidence}
            with args.report.open("x") as out:
                json.dump(report, out, indent=2)
                out.write("\n")


if __name__ == "__main__":
    main()
