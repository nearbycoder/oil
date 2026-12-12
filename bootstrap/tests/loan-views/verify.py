"""Regression suite for documented --strict-borrows slice view rules."""
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
LINUX = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}
STRICT = "--strict-borrows"


def detect_hosts():
    if platform.system() != "Linux":
        raise SystemExit("Need Linux x64 or Linux ARM64")
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(platform.machine())
    if not host:
        raise SystemExit(f"Unsupported architecture: {platform.machine()}")
    runners = {host: []}
    for cpu, env_key in LINUX.items():
        if cpu != host and os.environ.get(env_key):
            runners[cpu] = [os.environ[env_key]]
    return runners, list(LINUX)


def load_pass_cases():
    folder = HERE / "pass"
    sources = sorted(folder.glob("*.oil"))
    assert sources, f"No valid programs found in {folder}"
    expected_files = {path.with_suffix(".out") for path in sources}
    assert set(folder.glob("*.out")) == expected_files, "Mismatch between pass/*.oil and pass/*.out"
    return [(src, src.with_suffix(".out").read_bytes()) for src in sources]


def load_fail_cases():
    folder = HERE / "fail"
    rows = []
    seen = set()
    for line in (folder / "expected.tsv").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        name, mode, message, snippet = line.split("\t")
        assert mode in ("strict-only", "both"), f"Invalid mode in expected.tsv: {line}"
        src = folder / name
        assert src.is_file() and src not in seen, f"Duplicate or missing fail case: {name}"
        seen.add(src)
        raw = src.read_bytes()
        needle = snippet.encode()
        assert raw.count(needle) == 1, f"Snippet {snippet!r} must occur exactly once in {name}"
        rows.append((src, mode, message, raw.index(needle)))
    assert seen == set(folder.glob("*.oil")), "fail/expected.tsv must list every fail/*.oil file"
    return rows


def run_check(compiler, *args, ok=True):
    proc = subprocess.run([*compiler, "check", *args], capture_output=True, timeout=15)
    assert proc.returncode == (0 if ok else 2) and not proc.stderr, (args, proc)
    report = json.loads(proc.stdout)
    assert report["schema"] == "oil.check.v1" and report["ok"] is ok, (args, report)
    assert bool(report["diagnostics"]) != ok, (args, report)
    return report


def run_build(compiler, src, out, target, strict=False, expected_error=None):
    flags = [STRICT] if strict else []
    proc = subprocess.run(
        [*compiler, "build", *flags, src, "-o", out, "--target", target],
        capture_output=True,
        timeout=30,
    )
    if expected_error is not None:
        assert proc.returncode == 2 and not proc.stdout, (src, flags, target, proc)
        assert proc.stderr == expected_error and not out.exists(), (src, flags, target, proc)
    else:
        assert proc.returncode == 0 and not proc.stdout and not proc.stderr and out.is_file(), (
            src,
            flags,
            target,
            proc,
        )


def run_program(runner, image, expected, *args):
    proc = subprocess.run([*runner, image, *args], capture_output=True, timeout=15)
    assert proc.returncode == 0 and not proc.stderr and proc.stdout == expected, (proc, expected)


def verify_pass(compiler, runner, host, targets, cases, tmp, images):
    for idx, (src, expected_out) in enumerate(cases):
        ordinary = run_check(compiler, "--json", src, ok=True)
        strict = run_check(compiler, STRICT, "--json", src, ok=True)
        assert strict == ordinary, (src, ordinary, strict)

        for target in targets:
            plain_bin = tmp / f"pass-{idx}-plain-{host}-{target}"
            strict_bin = tmp / f"pass-{idx}-strict-{host}-{target}"
            run_build(compiler, src, plain_bin, target, strict=False)
            run_build(compiler, src, strict_bin, target, strict=True)
            data = strict_bin.read_bytes()
            assert data == plain_bin.read_bytes(), (src, host, target)
            assert images.setdefault((src, target), data) == data, (src, host, target)
            if target == host:
                for image in (plain_bin, strict_bin):
                    run_program(runner, image, expected_out)
                    if src.name == "documented_limits.oil":
                        run_program(runner, image, b"10\n" * 5, "disjoint")
            plain_bin.unlink()
            strict_bin.unlink()


def verify_fail(compiler, runner, host, targets, cases, tmp):
    for idx, (src, mode, message, offset) in enumerate(cases):
        error = f"{message} {offset}\n".encode()
        ordinary = run_check(compiler, "--json", src, ok=mode == "strict-only")
        if mode == "strict-only":
            plain_bin = tmp / f"strict-only-{idx}-{host}"
            run_build(compiler, src, plain_bin, host, strict=False)
            output = src.with_suffix(".out")
            run_program(runner, plain_bin, output.read_bytes() if output.exists() else b"")
            plain_bin.unlink()

        report = run_check(compiler, STRICT, "--json", src, ok=False)
        issue, = report["diagnostics"]
        assert issue["code"] == "check" and issue["message"] == message, (src, issue)
        assert issue["file"] == str(src) and issue["byte"] == issue["combinedByte"] == offset, (src, offset, issue)
        if mode == "both":
            assert report == ordinary, (src, ordinary, report)
        else:
            detail = run_check(compiler, "--json", "--detail", STRICT, src, ok=False)
            assert detail == report, (src, detail, report)

            plain_err = subprocess.run([*compiler, "check", STRICT, src], capture_output=True, timeout=15)
            assert plain_err.returncode == 2 and not plain_err.stdout, (src, plain_err)
            assert plain_err.stderr == error, (src, plain_err)

        for target in targets:
            invalid = tmp / f"invalid-{idx}-{host}-{target}"
            if mode == "both":
                run_build(compiler, src, invalid.with_suffix(".plain"), target, expected_error=error)
            run_build(compiler, src, invalid, target, strict=True, expected_error=error)


def verify(compiler_dir):
    runners, targets = detect_hosts()
    pass_cases = load_pass_cases()
    fail_cases = load_fail_cases()
    strict_only_count = sum(1 for _, mode, _, _ in fail_cases if mode == "strict-only")
    both_count = len(fail_cases) - strict_only_count

    images = {}
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        native = next(cpu for cpu, runner in runners.items() if not runner)
        for host, runner in runners.items():
            stage = (compiler_dir or tmp) / f"oil-{host}"
            if compiler_dir is None:
                run_build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            verify_pass(compiler, runner, host, targets, pass_cases, tmp, images)
            verify_fail(compiler, runner, host, targets, fail_cases, tmp)
            print(
                f"{host} verified {len(pass_cases)} programs in both modes, "
                f"{strict_only_count} ordinary runs with strict-only rejections, and "
                f"{both_count} ordinary+strict rejections across {', '.join(targets)}"
            )
    if len(runners) > 1:
        print("Both Linux compilers produced identical target images")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [COMPILER_DIRECTORY]")
    verify(Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else None)
