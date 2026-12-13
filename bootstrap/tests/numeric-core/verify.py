#!/usr/bin/env python3
"""Check exact numeric results, the native lowering and its software fallback."""
import argparse
from hashlib import sha256
from itertools import islice
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
LIB = BOOT / "lib/float32"
SOFT, NATIVE, EXACT = (LIB / name for name in ("float32.oil", "native.oil", "exact.oil"))
sys.path.insert(0, str(LIB / "tests"))
import oracle

FLAGS = ["--strict-borrows", "--must-use"]
TARGETS = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}
OPS = ("add", "sub", "mul", "div")
# Inputs and results here are independent of both implementations and the
# differential oracle. Hex makes signed zero and distinct NaNs easy to audit.
FIXED = {
    "vectors": ([SOFT, NATIVE], [
        0x3f800000, 0x3f800002, 0x00800000, 0x80000000, 0, 1, 0, 0x80000000,
        0x80000000, 0x00400003, 0xff800000, 0x3eaaaaab, 2, 2, 0xff800000, 0x80000000,
        0x7fc00000, 0x7fc00000, 0x7fc00000, 0x7fc00000, 0x7fc00000,
        0xffc12345, 0xffc12345, 0x7fc00007, 0xffc12345,
    ]),
    "conversions": ([SOFT, EXACT], [
        0, 0, "e2", -1, -2, 2, 0x4b800000, 0xcb800002, 0x5f000000, 0x5f800000,
        0x4b800000, "e3", "e3", 0xdf000000, "e3", 0, 0, "e3", "e3", "e2",
        "e1", "e1", "e1", -(1 << 63), "e2", (1 << 63) - (1 << 39), "e2",
        (1 << 64) - (1 << 40), "e2",
    ]),
    "signed": ([], [
        (1 << 63) - 1, (1 << 63) - 1, 1 - (1 << 63), -1, 128, 32895,
        1 << 62, -(1 << 63), "e2", "e1", "-9223372036854775808 0",
        "4611686018427387904 0", "9223372036854775807 0", "-3 -2", "-3 2", "3 -2",
    ]),
}


def run(command, status=0):
    result = subprocess.run(command, capture_output=True, timeout=60)
    if result.returncode != status or (not status and result.stderr):
        raise AssertionError((command[:12], result.returncode, result.stderr, result.stdout[:200]))
    return result


def lines(values):
    return "".join(f"{n}\n" for n in values).encode()


def check_output(label, got, expected):
    if got != expected:
        raise AssertionError((label, got[:400], expected[:400]))


def instructions(image, target, expected):
    # Match both input loads, scalar operation and result move. A passing
    # software-only build must never count as evidence of native arithmetic.
    if target.endswith("-x64"):
        shapes = [f"f30f104518f30f{op}4510660f7ec0" for op in ("58", "5c", "59", "5e")]
    else:
        shapes = [f"a02340bda11340bd00{op}211e0000261e" for op in ("28", "38", "08", "18")]
    data = image.read_bytes()
    for name, pattern in zip(OPS, shapes):
        count = data.count(bytes.fromhex(pattern))
        if count != int(name in expected):
            raise AssertionError((image, name, count, expected))


def build(compiler, sources, image, target, mapped=False, reachable=False):
    report = json.loads(run([*compiler, "check", "--json", "--all", *FLAGS, *sources]).stdout)
    if not report["ok"] or report["diagnostics"]:
        raise AssertionError(report)
    mapping = image.with_suffix(".map")
    options = ["--map", mapping] if mapped else []
    if reachable:
        options.append("--reachable")
    run([*compiler, "build", *FLAGS, *options, *sources, "-o", image, "--target", target])
    if mapped and not mapping.read_bytes().startswith(b"oil.map1"):
        raise AssertionError(mapping)


def invalid():
    for expr in ("9223372036854775807@+1", "-9223372036854775808@-1",
                 "3037000500@*3037000500", "@--9223372036854775808",
                 "-9223372036854775808@/-1", "-9223372036854775808@%-1"):
        yield f"fn bad()->i64{{{expr}}}", "possible i64 overflow"
    for op in "/%":
        yield f"fn bad(x:i64)->i64{{x@{op}0}}", "possible division by zero"
    for width in (8, 16, 32):
        for n in (-(1 << (width - 1)) - 1, 1 << (width - 1)):
            yield f"fn @bad()->i{width}{{{n}}}", "return outside declared range"
    for op in OPS:
        yield f"fn bad()->u32{{f32_native_{op}(@4294967296,0)}}", "argument outside declared range"


def rejections(tmp, compiler):
    for i, (marked, reason) in enumerate(invalid()):
        path = tmp / f"bad{i}.oil"
        path.write_text(marked.replace("@", "") + " fn main()->unit{}")
        args = [*FLAGS, SOFT, NATIVE, path]
        report = json.loads(run([*compiler, "check", "--json", "--all", *args], 2).stdout)
        issue, = report["diagnostics"]
        if (issue["code"], issue["message"], issue["file"], issue["byte"]) != (
                "range", reason, str(path), marked.index("@")):
            raise AssertionError((marked, issue))
        for target in TARGETS:
            image = tmp / f"bad{i}-{target}"
            mapping = image.with_suffix(".map")
            p = run([*compiler, "build", "--map", mapping, *args, "-o", image, "--target", target], 2)
            if p.stdout or reason.encode() not in p.stderr or image.exists() or mapping.exists():
                raise AssertionError((marked, p))


def controls(tmp):
    # Caller first. Whitespace and comments must preserve the lowering.
    # Edits to the call, callee, transitive helper or constant must disable
    # it for the affected operation.
    main = tmp / "main.oil"
    main.write_text("""fn input(label:bytes, x:u32)->u32 needs{stdout}{write(label);x}
fn main()->unit needs{stdout}{
    print(f32_native_add(input("a", F32_ONE), input("b", 864026624)));
    print(f32_native_div(0,0))
}""")
    for index, (source, old, new, ops, value, nan) in enumerate([
        (NATIVE, "f32_add(a, b)", "f32_add( a, // first\n b )", ("add", "div"), 0x3f800000, 0x7fc00000),
        (NATIVE, "f32_add(a, b)", "f32_add(b, a)", ("div",), 0x3f800000, 0x7fc00000),
        (SOFT, "_f32_ordered_add(a, b)", "123", ("div",), 123, 0x7fc00000),
        (SOFT, "twice % 4 == 3", "twice % 4 == 1", (), 0x3f800001, 0x7fc00000),
        (SOFT, "2143289344", "2143289345", (), 0x3f800000, 0x7fc00001),
    ]):
        original = source.read_text()
        if original.count(old) != 1:
            raise AssertionError((source, old))
        edited = tmp / f"edit{index}.oil"
        edited.write_text(original.replace(old, new))
        files = [main, *(edited if f == source else f for f in (NATIVE, SOFT))]
        yield f"edit{index}", files, b"ab" + lines([value, nan]), ops


def integers(tmp):
    code = ["fn main()->unit needs{stdout}{"]
    expected = []
    for op, n in oracle.integers():
        code.append(f'match f32_exact_{op}({n}){{ok(x){{print(x)}} err(e){{write("e");print(e)}}}};')
        bits = oracle.nearest(n * oracle.ONE)
        expected.append(bits if oracle.units(bits & ~oracle.SIGN) == abs(n) * oracle.ONE else "e3")
    source = tmp / "integers.oil"
    source.write_text("\n".join([*code, "}"]))
    return source, expected


def exact_to(x):
    unsigned, signed = oracle.single(x)[-4:-2]
    fractional = oracle.units(x & ~oracle.SIGN) % oracle.ONE
    return tuple("e3" if fractional and isinstance(n, int) else n for n in (unsigned, signed))


def differential(probes, mode, cases, names, reference):
    count = 0
    while batch := list(islice(cases, 1024)):
        args = [str(n) for row in batch for n in row]
        wanted = [str(n).encode() for row in batch for n in reference(*row)]
        for target, command in probes.items():
            got = run([*command, mode, *args]).stdout.splitlines()
            if len(got) != len(wanted):
                raise AssertionError((target, mode, len(got), len(wanted)))
            for i, (actual, expected) in enumerate(zip(got, wanted)):
                if actual != expected:
                    row, op = divmod(i, len(names))
                    raise AssertionError((target, names[op], batch[row], actual, expected))
        count += len(wanted)
    return count


def linux(tmp, runners, stages):
    host = next(iter(runners))
    if stages is None:
        stages = tmp
        seed = BOOT / "seeds" / f"oil-{host}"
        for target in TARGETS:
            build([seed], [BOOT / "oil.oil"], tmp / f"oil-{target}", target)
    source, expected = integers(tmp)
    cases = [(name, [*deps, HERE / f"{name}.oil"], lines(values), OPS if name == "vectors" else ())
             for name, (deps, values) in FIXED.items()]
    cases.extend(controls(tmp))
    cases.append(("integers", [SOFT, EXACT, source], lines(expected), ()))
    cases.append(("probe", [SOFT, NATIVE, EXACT, HERE / "probe.oil"], None, OPS))
    images = {}
    for cpu, runner in runners.items():
        compiler = [*runner, stages / f"oil-{cpu}"]
        print(f"{cpu} compiler {sha256(compiler[-1].read_bytes()).hexdigest()} {' '.join(FLAGS)}", flush=True)
        folder = tmp / cpu
        folder.mkdir()
        rejections(folder, compiler)
        for name, sources, output, ops in cases:
            for target in TARGETS:
                image = folder / f"{name}-{target}"
                build(compiler, sources, image, target, mapped=name == "vectors",
                      reachable=name.startswith("edit"))
                instructions(image, target, ops)
                original = images.setdefault((target, name), image)
                if original != image and original.read_bytes() != image.read_bytes():
                    raise AssertionError((original, image))
                if cpu == target and output is not None:
                    check_output(image, run([*runner, image]).stdout, output)
    probes = {cpu: [*runner, images[cpu, "probe"]] for cpu, runner in runners.items()}
    pairs = differential(probes, "pair", oracle.pairs(), OPS, lambda a, b: oracle.pair(a, b)[:4])
    singles = differential(probes, "single", oracle.singles(), ("to_u64", "to_i64"), exact_to)
    print(f"Ran {', '.join(runners)}. Per target {pairs:,} binary32 results, "
          f"{singles:,} conversions to integers, {len(expected):,} from integers, "
          f"{len(list(invalid()))} rejections and {len(cases) - 2} fixed programs.", flush=True)
    for target in TARGETS.keys() - runners.keys():
        print(f"Built {target} only. Set {TARGETS[target]} to run it.")
    return stages / f"oil-{host}"


def portable(tmp, host, compiler, runners):
    """Use the same inputs for both Wasm modes, Windows and Apple silicon."""
    def generator(backend, names):
        sources = [BOOT / "targets" / backend / f"{name}.oil" for name in names.split()]
        program = tmp / backend
        build([compiler], sources, program, host)
        return program

    wasm = generator("wasm", "source binary compile")
    windows = generator("windows", "source expressions statements pe x64 main")
    mac = BOOT / "targets/macos"
    bundle = tmp / "darwin"
    subprocess.run([mac / "rebuild.sh", bundle], check=True, timeout=90,
                   env=dict(os.environ, OIL_SEED=str(compiler.resolve())))
    if "linux-arm64" in runners:
        sys.path.insert(0, str(mac))
        from verify_shared import execute

    node = shutil.which("node")
    wine = os.getenv("WINE") or shutil.which("wine")
    for label, command in [
        ("wasm", [wasm]), ("wasm-runtime", [wasm, "--runtime"]),
        ("windows-x64", [windows, "build"]), ("macos-arm64", [bundle / "oil-cross", "build", *FLAGS]),
    ]:
        mode = "built only"
        for name, (deps, values) in FIXED.items():
            inputs = [*deps, HERE / f"{name}.oil"]
            image = tmp / (f"{name}-{label}" + (".exe" if label == "windows-x64" else ""))
            if label == "windows-x64":
                run([windows, "check", "--json", *inputs])
            run([*command, *inputs, "-o", image])
            if not image.stat().st_size:
                raise AssertionError(image)
            if label == "macos-arm64":
                instructions(image, label, OPS if name == "vectors" else ())
            if label == "windows-x64":
                instructions(image, label, ())
            if label.startswith("wasm") and node:
                mode = "Node"
                result = run([node, HERE.parent / "portable/run.mjs", image])
            elif label == "windows-x64" and wine:
                mode = "Wine"
                env = dict(os.environ, WINEPREFIX=str(tmp / "wine"), WINEDEBUG="-all",
                           WINEDLLOVERRIDES="winemenubuilder.exe=d")
                result = subprocess.run([wine, image], capture_output=True, timeout=90, env=env)
            elif label == "macos-arm64" and "linux-arm64" in runners:
                mode = "Linux ARM64 harness"
                folder = tmp / f"harness-{name}"
                folder.mkdir()
                result = execute(folder, runners["linux-arm64"], image.read_bytes())
            else:
                continue
            if result.returncode:
                raise AssertionError(result)
            check_output(image, result.stdout, lines(values))
        for i, (marked, reason) in enumerate(invalid()):
            path = tmp / f"{label}-bad{i}.oil"
            path.write_text(marked.replace("@", "") + " fn main()->unit{}")
            image = path.with_suffix(".out")
            result = run([*command, SOFT, NATIVE, path, "-o", image], 2)
            if reason.encode() not in result.stderr or image.exists() or result.stdout:
                raise AssertionError((path, result))
        print(f"{label} {mode}, {len(FIXED)} programs and {len(list(invalid()))} rejections.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portable", action="store_true", help="also check Wasm, PE and Mach-O")
    parser.add_argument("stages", type=Path, nargs="?", help="directory with staged oil-linux-* compilers")
    args = parser.parse_args()
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(platform.machine())
    if platform.system() != "Linux" or not host:
        parser.error("requires Linux x64 or ARM64")
    runners = {host: []}
    for target, variable in TARGETS.items():
        if target != host and os.getenv(variable):
            runners[target] = [os.environ[variable]]
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        compiler = linux(tmp, runners, args.stages)
        if args.portable:
            portable(tmp, host, compiler, runners)
