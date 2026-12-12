"""Verify native option fields and independent controls on both Linux CPUs."""
import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cases
import layouts

TARGETS = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}
FLAGS = (cases.MUST, cases.STRICT)


def run(command, status=0):
    p = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    assert p.returncode == status, p
    return p


def check(compiler, path, flags, error=False):
    p = run([*compiler, "check", "--json", *flags, path], 2 if error else 0)
    assert not p.stderr, p
    report = json.loads(p.stdout)
    assert report["schema"] == "oil.check.v1" and report["ok"] is (not error), report
    if error:
        issue, = report["diagnostics"]
        assert issue["file"] == str(path), issue
        return issue
    assert report["diagnostics"] == [], report
    return report


def valid(compiler, runner, host, folder, path, expected, images):
    plain = check(compiler, path, ())
    assert check(compiler, path, FLAGS) == plain, path
    for target in TARGETS:
        exe = folder / "app"
        for flags in ((), FLAGS):
            p = run([*compiler, "build", *flags, path, "-o", exe, "--target", target])
            assert not p.stdout and not p.stderr, p
            data = exe.read_bytes()
            assert images.setdefault((path, target), data) == data, (path, host, target, flags)
            if target == host and not flags:
                assert len(data) == plain["imageBytes"], plain
                p = run([*runner, exe])
                assert not p.stderr and p.stdout == expected, (path, p.stderr, p.stdout[:300], expected[:300])
            exe.unlink()


def invalid(compiler, folder, path, message, flags=(), at=None):
    if flags:
        # This rejection is specific to one optional check.
        check(compiler, path, ())
    issue = check(compiler, path, flags, error=True)
    assert message in issue["message"], (path, issue, message)
    if cases.MUST in flags:
        assert issue["code"] == "discarded-result", issue
    if at is not None:
        prefix = path.read_bytes()[:at]
        assert issue["byte"] == issue["combinedByte"] == at, issue
        assert issue["line"] == 1 + prefix.count(b"\n") and issue["column"] == at - prefix.rfind(b"\n"), issue
    exe, mapping = folder / "bad", folder / "bad.map"
    for target in TARGETS:
        p = run([*compiler, "build", *flags, "--map", mapping, path, "-o", exe, "--target", target], 2)
        assert not p.stdout and message.encode() in p.stderr, (path, p)
        assert not exe.exists() and not mapping.exists(), (path, target)


def fixtures(folder, options, baseline=False):
    good, bad = {}, {}
    if options:
        programs = HERE / "pass"
        for path in sorted(programs.glob("*.oil")):
            good[path] = path.with_suffix(".out").read_bytes()
        assert good and {p.with_suffix(".out") for p in good} == set(programs.glob("*.out"))
    prefix = "fields" if options else "control"
    for name, (source, expected) in [("layouts", layouts.matrix(options)), ("slots", (cases.slots(options), b"7\n"))]:
        path = folder / f"{prefix}-{name}.oil"
        path.write_text(source)
        good[path] = expected
    failures = [*cases.type_errors(options), *cases.invalid_payloads(options)]
    if options:
        failures.extend(cases.field_errors())
        rejected = HERE / "fail"
        for line in (rejected / "expected.tsv").read_text().splitlines():
            name, message = line.split("\t")
            bad[rejected / name] = (message, (), None)
        assert set(bad) == set(rejected.glob("*.oil"))
    # The original field is borrowed, but only the replacement is written.
    for offset in (0, 8):
        path = folder / f"{prefix}-replacement-{offset}.oil"
        source = cases.replaced_field(options, offset)
        path.write_text(source.replace("@", ""))
        if offset and not baseline:
            good[path] = b"7\n1\n"
        else:
            reason = "cannot write to slice while borrowed" if baseline else "write overlaps borrowed slice"
            bad[path] = (reason, (cases.STRICT,), source.encode().index(b"@"))
    for name, source, message in failures:
        path = folder / f"{prefix}-bad-{name}.oil"
        assert path not in bad, path
        path.write_text(source)
        bad[path] = (message, (), None)
    for name, source, flag, message in cases.flag_errors(options):
        path = folder / f"{prefix}-{name}.oil"
        assert source.count("@") == 1
        path.write_text(source.replace("@", ""))
        bad[path] = (message, (flag,), source.encode().index(b"@"))
    return good, bad


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stages", nargs="?", type=Path, default=HERE.parents[1] / "seeds")
    parser.add_argument("--baseline", action="store_true", help="require the pre-feature field diagnostic")
    args = parser.parse_args()
    native = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(platform.machine())
    if platform.system() != "Linux" or not native:
        raise SystemExit("Requires Linux x64 or ARM64")
    runners = {native: []}
    for cpu, key in TARGETS.items():
        if cpu != native and os.environ.get(key):
            runners[cpu] = [os.environ[key]]
    images = {}
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        controls, fields = (fixtures(folder, options, args.baseline) for options in (False, True))
        for host, runner in runners.items():
            compiler = [*runner, args.stages.resolve() / f"oil-{host}"]
            for options, (good, bad) in [(False, controls), (True, fields)]:
                if options and args.baseline:
                    for path in [*good, *bad]:
                        invalid(compiler, folder, path, "expected integer or bool field")
                    print(f"{host} confirmed {len(good) + len(bad)} cases require option fields")
                    continue
                for path, expected in good.items():
                    valid(compiler, runner, host, folder, path, expected, images)
                for path, error in bad.items():
                    invalid(compiler, folder, path, *error)
                name = "option fields" if options else "controls"
                print(f"{host} {name} passed {len(good)} programs and {len(bad)} rejections")
        if len(runners) == 2:
            print("Both Linux compilers produced identical images per target")
        else:
            print("Skipped second-host execution without a configured emulator")


if __name__ == "__main__":
    main()
