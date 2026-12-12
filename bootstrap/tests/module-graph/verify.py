"""Check import ordering, source coordinates and explicit input fragments."""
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
TARGETS = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}

# The compiler checks dependencies before importers, but reports offsets
# in explicit input order followed by first discovery of each dependency.
LOWER_FIRST = "limits reading window sample inspect lower upper main"
UPPER_FIRST = "limits window reading inspect sample upper lower main"
DISCOVERY = "main lower sample reading limits window inspect upper"
ORDERS = {
    "main": DISCOVERY,
    "upper main": "upper main inspect window limits reading sample lower",
    "sample main upper": "sample main upper reading limits window lower inspect",
    "entry entry": "entry entry " + DISCOVERY,
}


def run(command, status=0):
    p = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    assert p.returncode == status, p
    return p


def check(compiler, paths, *flags, error=False):
    p = run([*compiler, "check", "--json", *flags, *paths], 2 if error else 0)
    assert not p.stderr, p
    report = json.loads(p.stdout)
    assert report["schema"] == "oil.check.v1" and report["ok"] is (not error), report
    if error:
        issue, = report["diagnostics"]
        return issue
    assert report["diagnostics"] == [] and report["reused"] == 0, report
    return report


def files(folder, names):
    return [folder / f"{name}.oil" for name in names.split()]


def source_size(paths):
    return sum(p.stat().st_size for p in paths) + len(paths) - 1


def accepted(compiler, runner, host, paths, expected, images, key):
    report = check(compiler, paths)
    for target in TARGETS:
        exe = paths[0].parent / "app"
        p = run([*compiler, "build", *paths, "-o", exe, "--target", target])
        assert not p.stdout and not p.stderr, p
        data = exe.read_bytes()
        assert images.setdefault((key, target), data) == data, (host, target, paths)
        if target == host:
            assert len(data) == report["imageBytes"], report
            p = run([*runner, exe])
            assert p.stdout == expected and not p.stderr, p
        exe.unlink()
    return report


def diamond(compiler, runner, host, folder, images):
    # Repeated command-line fragments retain their bytes and tokens. This
    # fragment declares nothing, so the repeated roots can share one main.
    (folder / "entry.oil").write_bytes(b"use main; use upper;")
    for order, roots in [
        (LOWER_FIRST, ["main", "main sample", "sample main", "sample main upper", "lower upper main",
                       "main upper lower inspect sample window reading limits", "entry entry", "entry main entry"]),
        (UPPER_FIRST, ["upper main"]),
    ]:
        modules = files(folder, order)
        lines = [line for path in modules for line in path.read_bytes().splitlines() if not line.startswith(b"use ")]
        flat = folder / "flat.oil"
        flat.write_bytes(b"\n".join(lines))
        baseline = accepted(compiler, runner, host, [flat], b"2\n42\n40\n", images, order)
        assert baseline["count"] == 5, baseline
        for names in roots:
            paths = files(folder, names)
            actual = accepted(compiler, runner, host, paths, b"2\n42\n40\n", images, order)
            inputs = modules + [path for path in paths if path.stem == "entry"]
            # Fourteen directives in the diamond, plus two per extra root.
            extra = 3 * (14 + 2 * names.split().count("entry"))
            assert actual == dict(baseline, sourceBytes=source_size(inputs), tokens=baseline["tokens"] + extra,
                                  tokenSlots=baseline["tokenSlots"] + extra), (names, actual)
    # Change only the common leaf. Both branches must see the new bounds.
    limits = folder / "limits.oil"
    original = limits.read_bytes()
    limits.write_bytes(original.replace(b"= 2;", b"= 3;"))
    accepted(compiler, runner, host, [folder / "main.oil"], b"3\n63\n60\n", images, "updated")
    limits.write_bytes(original)


def location(order, name, marker, length=None):
    path, = [p for p in order if p.stem == name]
    data = path.read_bytes()
    assert data.count(marker) == 1, (path, marker)
    start = data.index(marker)
    base = sum(p.stat().st_size + 1 for p in order[:order.index(path)])
    result = dict(file=str(path), byte=start, combinedByte=base + start,
                  line=1 + data.count(b"\n", 0, start), column=start - data.rfind(b"\n", 0, start))
    if length is not None:
        result["endByte"] = start + length
    return result


def rejected(compiler, roots, legacy, detailed):
    for flags, expected in [([], legacy), (["--all"], legacy), (["--detail"], detailed)]:
        actual = check(compiler, roots, *flags, error=True)
        assert actual == expected, (roots, flags, actual, expected)
    exe = roots[0].parent / "invalid"
    mapping = exe.with_suffix(".map")
    p = run([*compiler, "build", "--map", mapping, *roots, "-o", exe], 2)
    assert not p.stdout and p.stderr == f"{legacy['message']} {legacy['combinedByte']}\n".encode(), p
    assert not exe.exists() and not mapping.exists()


def diagnostics(compiler, folder):
    upper = folder / "upper.oil"
    # The multibyte tag precedes the error on the same line. Count bytes
    # across a CRLF line break and the synthetic newline between inputs.
    clean = upper.read_bytes().replace(b"\n", b"\r\n")
    for names, discovered in ORDERS.items():
        roots, order = files(folder, names), files(folder, discovered)
        for bound in (b"LOW - 1", b"LIMIT + 1"):
            upper.write_bytes(clean.replace(b"LIMIT", bound))
            issue = dict(location(order, "upper", bound), code="range", message="argument outside declared range")
            rejected(compiler, roots, issue, issue)

        for original, expr, callee, parameter, index, expected, actual, message in [
            (b"LIMIT", b"if true { false } else { true }", "sample", "value", 1, "u64", "bool", "invalid arguments"),
            (b"row", b"WIDTH", "inspect", "item", 0, "Reading", "u64", "record argument mismatch"),
        ]:
            upper.write_bytes(clean.replace(original + b")", expr + b")"))
            legacy = dict(location(order, "upper", callee.encode() + b"("), code="check", message=message)
            declaration = location(order, callee, parameter.encode() + b":", len(parameter))
            detail = dict(location(order, "upper", expr, len(expr)), code="call.type",
                          message="argument type mismatch", callee=callee, argumentIndex=index,
                          expectedType=expected, actualType=actual, parameter=parameter, declaration=declaration)
            rejected(compiler, roots, legacy, detail)

        upper.write_bytes(clean)
        for name, old, new, marker, subject in [
            ("sample", b"Reading(value,", b"Reading(HIGH + 1,", b"HIGH + 1", "field"),
            ("window", b"HIGH - LOW", b"HIGH + 1", b"WIDTH:", "constant"),
        ]:
            path = folder / f"{name}.oil"
            original = path.read_bytes()
            path.write_bytes(original.replace(old, new))
            issue = dict(location(order, name, marker), code="range", message=f"{subject} outside declared range")
            rejected(compiler, roots, issue, issue)
            path.write_bytes(original)

    assert check(compiler, [folder / "main.oil"])["count"] == 5


def fragments(compiler, runner, host, folder, images):
    # These explicit inputs have no imports. A boundary can occur in an
    # initializer, record field, enum, parameter list, return or call.
    parts = [
        "const LOW: u64 =",
        "2; const HIGH: u64 = LOW *",
        "21;",
        "record Reading(value: u8[LOW..=",
        "HIGH]);",
        "enum Event { Seen(Reading),",
        "Missing(bool) }",
        "fn read(item:",
        "Event) -> u64[LOW..=HIGH]",
        "{ match item { Event.Seen(row) { row.value } Event.Missing(flag) { LOW } } }",
        "fn main() -> unit needs { stdout } { print(read(",
        "Event.Seen(Reading(HIGH)))) }",
    ]
    paths = []
    for index, text in enumerate(parts):
        path = folder / f"part{index}.oil"
        path.write_bytes(text.encode())
        paths.append(path)
    flat = folder / "bundle.oil"
    flat.write_bytes(b"\n".join(p.read_bytes() for p in paths))
    single = accepted(compiler, runner, host, [flat], b"42\n", images, "fragments")
    assert single["count"] == 2 and single["sourceBytes"] == source_size(paths), single
    split = accepted(compiler, runner, host, paths, b"42\n", images, "fragments")
    assert split == single, split


def main():
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [STAGED_COMPILERS_DIRECTORY]")
    native = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(platform.machine())
    if platform.system() != "Linux" or not native:
        raise SystemExit("Requires Linux x64 or ARM64")
    runners = {native: []}
    for host, variable in TARGETS.items():
        if host != native and os.environ.get(variable):
            runners[host] = [os.environ[variable]]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        stages = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else tmp
        images = {}
        for host, runner in runners.items():
            stage = stages / f"oil-{host}"
            if len(sys.argv) == 1:
                run([BOOT / "seeds" / f"oil-{native}", "build", BOOT / "oil.oil", "-o", stage, "--target", host])
            compiler = [*runner, stage]
            folder = shutil.copytree(HERE / "diamond", tmp / f'graph "µ" {host}')
            diamond(compiler, runner, host, folder, images)
            diagnostics(compiler, folder)
            fragments(compiler, runner, host, folder, images)
            print(f"{host} verified import diamonds, call diagnostics and explicit fragments")
        if len(runners) == 2:
            print("Both Linux compilers emitted identical images for each target and declaration order")
        else:
            print("Skipped second-host execution and comparison without a configured emulator")


if __name__ == "__main__":
    main()
