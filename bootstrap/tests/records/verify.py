"""Compare checked record programs on the Rust reference and Linux backends."""
import argparse
import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
EXAMPLE = BOOT / "examples/records/main.oil"
TARGETS = {"linux-x64": 62, "linux-arm64": 183}  # ELF e_machine


def fixtures(group):
    paths = sorted((HERE / group).glob("*/*/main.oil"))
    assert paths, f"no {group} record fixtures"
    return paths


def programs():
    cases = {src: {(): src.with_name("stdout").read_bytes()}
             for src in [*fixtures("positive"), EXAMPLE]}
    cases[EXAMPLE].update({
        ("",): b"Booked passengers  0\nWaiting passengers 0\nSeats available    24\n",
        ("999",): b"Booked passengers  18\nWaiting passengers 9\nSeats available    6\n",
        ("305",): b"Use one digit from 1 to 9 per party.\n",
        ("9", "6"): b"Pass all party sizes in one argument.\n",
    })
    return cases


def capacity(folder, cases, limits):
    # Exercise the last nominal type ID, then add one otherwise unused record.
    records = "".join(f"record Tag{i}(value: u64);\n" for i in range(256))
    entry = ("fn last(t: Tag255) -> Tag255 { t }\n"
             "fn main() -> unit needs { stdout } { print(last(Tag255(255)).value) }\n")
    full = folder / "records-256.oil"
    full.write_text(records + entry)
    cases[full] = {(): b"255\n"}
    extra = folder / "records-257.oil"
    extra.write_text(records + "record Extra(flag: bool);\n" + entry)
    limits.append(extra)

    # 512 signatures of 16 one-slot records fill the parameter table exactly.
    params = ", ".join(f"p{i}: Tag" for i in range(16))
    args = ", ".join(f"Tag({i})" for i in range(16))
    rows = "".join(f"fn pick{i}({params}) -> u64 {{ p15.value }}\n" for i in range(512))
    full = folder / "params-8192.oil"
    source = ("record Tag(value: u64);\n" + rows +
              f"fn main() -> unit needs {{ stdout }} {{ print(pick511({args})) }}\n")
    full.write_text(source)
    cases[full] = {(): b"15\n"}
    extra = folder / "params-8193.oil"
    extra.write_text(source + "fn extra(t: Tag) -> u64 { t.value }\n")
    limits.append(extra)


def run(argv, status=0):
    result = subprocess.run(argv, input=b"", capture_output=True, timeout=30)
    assert result.returncode == status, (f"expected exit {status}", result)
    return result


def check(compiler, src, status=0):
    result = run([*compiler, "check", src, "--json"], status)
    assert not result.stderr, result
    report = json.loads(result.stdout)
    assert report["schema"] == "oil.check.v1" and report["ok"] is (status == 0), report
    if status:
        diagnostic, = report["diagnostics"]
        assert diagnostic["message"] and diagnostic["code"] not in ("io", "E060"), report
        origins = {"collision": "size.oil", "range": "level.oil"}
        path = src.with_name(origins.get(src.parent.name, src.name))
        assert diagnostic["file"] == str(path), report
        assert 0 <= diagnostic["byte"] <= path.stat().st_size, report
    else:
        assert not report["diagnostics"], report
    return report


def reject(compiler, src, dest, status, targets):
    issue, = check(compiler, src, status)["diagnostics"]
    if status == 2:
        if src.parent.name in {"range", "above-range", "below-range", "projection-range",
                               "reversed-range", "unproved-range"}:
            assert issue["code"] == "range", issue
        if src.parent.name == "undeclared-effect":
            assert issue["code"] == "effect", issue
    for target in targets:
        flags = ["--target", target] if target else []
        result = run([*compiler, "build", src, "-o", dest, *flags], status)
        assert not os.path.lexists(dest), f"{src} left an image after rejection: {result.args}"
        assert not result.stdout and result.stderr, result
        if target:
            assert result.stderr == f"{issue['message']} {issue['combinedByte']}\n".encode(), result


def execute(src, command, expected):
    observed = {}
    for args, stdout in expected.items():
        result = run([*command, *args])
        assert result.stdout == stdout and not result.stderr, (src, result, stdout)
        observed[args] = result.stdout
    return observed


def reference(ref, folder, cases, negative, limits):
    oracle = {}
    for i, (src, expected) in enumerate(cases.items()):
        check([ref], src)
        exe = folder / f"ref-{i}-{src.parent.name}"
        run([ref, "build", src, "-o", exe])
        oracle[src] = execute(src, [exe], expected)
    for src in negative:
        reject([ref], src, folder / "invalid", 1, [None])
    # These exceed Linux bootstrap limits but must be valid Oil.
    for src in limits:
        check([ref], src)
    print(f"Rust reference verified {len(cases)} programs, {len(negative)} rejections "
          f"and {len(limits)} valid programs beyond bootstrap limits", flush=True)
    return oracle


def native(folder, cases, invalid):
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]
    runners = {host: []}
    for target, key in (("linux-x64", "QEMU_X86_64"), ("linux-arm64", "QEMU_AARCH64")):
        if target != host:
            if os.environ.get(key):
                runners[target] = [os.environ[key]]
            else:
                print(f"Skipping {target} execution (set {key} to enable)", flush=True)
    seed = Path(os.environ.get("OIL_SEED") or BOOT / "seeds").resolve()
    if seed.is_dir():
        compilers = {cpu: [*runner, seed / f"oil-{cpu}"]
                     for cpu, runner in runners.items()}
    else:
        compilers = {host: [seed]}

    for i, (src, expected) in enumerate(cases.items()):
        images = {}
        for cpu, compiler in compilers.items():
            report = check(compiler, src)
            for target, machine in TARGETS.items():
                exe = folder / f"{i}-{src.parent.name}-{cpu}-{target}"
                result = run([*compiler, "build", src, "-o", exe, "--target", target])
                assert not result.stdout and not result.stderr, result
                image = exe.read_bytes()
                assert image[:4] == b"\x7fELF", result
                assert int.from_bytes(image[18:20], "little") == machine, result
                if cpu == target:
                    assert len(image) == report["imageBytes"], (src, report)
                if target in images:
                    assert image == images[target], f"{src}: seeds disagree on {target}"
                elif target in runners:
                    execute(src, [*runners[target], exe], expected)
                images[target] = image
    for compiler in compilers.values():
        for src in invalid:
            reject(compiler, src, folder / "invalid", 2, TARGETS)
    print(f"Verified {len(cases)} programs and {len(invalid)} rejections on both Linux targets. "
          f"Executed {', '.join(runners)}. Compilers on {', '.join(compilers)}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference-only", action="store_true", help="skip Linux seeds")
    args = parser.parse_args()
    ref = Path(os.environ.get("OIL_REF", BOOT.parent / "target/release/oil")).resolve()
    cases = programs()
    negative = fixtures("negative")
    limits = fixtures("limits")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        capacity(folder, cases, limits)
        if ref.is_file():
            cases = reference(ref, folder, cases, negative, limits)
        elif args.reference_only or "OIL_REF" in os.environ:
            parser.error(f"missing Rust reference {ref} (set OIL_REF or run cargo build --release --locked)")
        else:
            print("Using checked-in stdout only. Set OIL_REF to compare the Rust reference.", flush=True)
        if not args.reference_only:
            native(folder, cases, negative + limits)


if __name__ == "__main__":
    main()
