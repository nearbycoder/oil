"""Check --compact on Linux Oil sources, images and diagnostics. Never run fixture images."""

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from fixtures import INVALID, OFMT, accepted, fragments, rejected
from oracle import SCHEMA, code, coordinates, report, require, translate, verify
from targets.check_elf import check_elf

TARGETS = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}


def call(directory, command, *args, source=b"", status=0, error=b""):
    p = subprocess.run([*command, *args], cwd=directory, input=source, capture_output=True, timeout=30)
    require((p.returncode, p.stderr) == (status, error),
            (directory, args, p.returncode, p.stdout[:160], p.stderr[:160]))
    return p.stdout


def hosts(both):
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(platform.machine())
    require(platform.system() == "Linux" and host, "requires Linux x64 or ARM64")
    other = next(t for t in TARGETS if t != host)
    key = TARGETS[other]
    qemu = shutil.which(os.environ.get(key, key.lower().replace("_", "-", 1)))
    require(qemu or not both, f"set {key} to the other architecture's user-mode emulator")
    runners = {host: []}
    if qemu:
        runners[other] = [str(Path(qemu).resolve())]
    manifest = (BOOT / "SHA256SUMS").read_text().splitlines()
    compilers = {}
    for target, prefix in runners.items():
        seed = BOOT / f"seeds/oil-{target}"
        digest = hashlib.sha256(seed.read_bytes()).hexdigest()
        require(manifest.count(f"{digest}  seeds/oil-{target}") == 1, f"{target}: seed checksum mismatch")
        compilers[target] = [*prefix, seed]
    return compilers


def build(tmp, compilers):
    formatters = {}
    for target, command in compilers.items():
        exe = tmp / f"ofmt-{target}"
        for host, compiler in compilers.items():
            path = tmp / f"ofmt-{host}-{target}"
            require(not call(BOOT, compiler, "build", *OFMT, "-o", path, "--target", target), "build stdout")
            check_elf(path.read_bytes(), target)
            if exe.exists():
                require(exe.read_bytes() == path.read_bytes(), f"{target}: compiler hosts disagree on ofmt")
            else:
                path.rename(exe)
        formatters[target] = [*command[:-1], exe]
    return formatters


def compact(fmts, data):
    reference = None
    for i, fmt in enumerate(fmts.values()):
        text = call(BOOT, fmt, "--compact", source=data)
        args = ["--compact", "--json"] if i == 0 else ["--json", "--compact"]
        raw = call(BOOT, fmt, *args, source=data)
        if reference is None:
            rows = verify(data, text, raw)
            reference = text, raw
        else:
            require((text, raw) == reference, "compact text or map differs between architectures")
        require(call(BOOT, fmt, "--compact", source=text) == text, "non-idempotent compact output")
    return text, rows


def boundaries(fmts):
    probes = list(fragments())
    for i, data in enumerate(probes):
        try:
            text, _ = compact(fmts, data)
        except ValueError as exc:
            raise ValueError(f"fragment {i}: {exc}") from exc
        if not code(data):
            require(text == b"\n", "empty output must be a single LF")
    # The final LF consumes one byte of the output budget.
    compact(fmts, b"x" * 2097151)
    invalid = [
        *INVALID,
        (b" " * 2097153, "input", "ofmt source exceeds byte limit", 2097152),
        (b"x" * 2097152, "output", "ofmt output exceeds byte limit", 2097152),
        (b"+" * 1048577, "lex", "ofmt too many tokens at byte", 1048576),
    ]
    for fmt in fmts.values():
        for data, kind, message, byte in invalid:
            pos = coordinates({"input": data}, "input", byte)
            location = dict(limit=byte) if kind == "output" else dict(byte=byte, line=pos["line"], column=pos["column"])
            expected = dict(schema=SCHEMA, ok=False, code=kind, message=message, **location)
            result = call(BOOT, fmt, "--compact", source=data, status=2, error=f"{message} {byte}\n".encode())
            require(result == b"", "partial output from rejected source")
            for args in (("--compact", "--json"), ("--json", "--compact")):
                actual = report(call(BOOT, fmt, *args, source=data, status=2))
                require(actual == expected, (actual, expected))
        for flags in [("--width", "80"), ("--check",), ("--edits",), ("--crlf",),
                      ("--compact",), ("--json", "--json")]:
            p = subprocess.run([*fmt, "--compact", *flags], input=b"(", capture_output=True, timeout=10)
            require(p.returncode == 2 and not p.stdout and p.stderr.startswith(b"Usage: ofmt "), flags)
    print(f"Verified {len(probes)} boundary cases and {len(invalid)} formatter rejections")


def layouts(tmp, fmts, files):
    packed, maps = {}, {}
    for name, data in files.items():
        packed[name], maps[name] = compact(fmts, data)
    for layout, bundle in (("original", files), ("compact", packed)):
        for name, data in bundle.items():
            path = tmp / layout / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    return packed, maps


def success(tmp, compilers, fmts):
    count = 0
    for name, files, args in accepted(BOOT):
        folder = tmp / "accepted" / name
        packed, maps = layouts(folder, fmts, files)
        tokens = sum(map(len, maps.values()))
        images = {}
        common = None
        for layout, bundle in (("original", files), ("compact", packed)):
            directory = folder / layout
            size = sum(map(len, bundle.values())) + len(bundle) - 1
            for host, compiler in compilers.items():
                for target in TARGETS:
                    result = call(directory, compiler, "build", *args, "-o", "image", "--target", target)
                    require(not result, (name, "unexpected build stdout"))
                    image = (directory / "image").read_bytes()
                    (directory / "image").unlink()
                    check_elf(image, target)
                    require(images.setdefault(target, image) == image, (name, host, target, layout, "ELF drift"))
                doc = report(call(directory, compiler, "check", "--json", *args))
                require(doc["schema"] == "oil.check.v1" and doc["ok"] is True and not doc["diagnostics"]
                        and doc["tokens"] == tokens and doc["sourceBytes"] == size
                        and doc["imageBytes"] == len(images[host]), (name, host, layout, doc))
                fields = {k: v for k, v in doc.items() if k not in ("sourceBytes", "imageBytes")}
                common = common or fields
                require(fields == common, (name, host, layout, "check drift"))
        if name == "interleave":
            # The compiler accepts a fused generic closer and assignment.
            # A plain image comparison would miss this loss of two tokens.
            path, = args
            broken = packed[path].replace(b"> =", b">=")
            require(len(code(broken)) == tokens - 2, "generic boundary control changed")
            dest = folder / "compact"
            (dest / path).write_bytes(broken)
            compiler = next(iter(compilers.values()))
            control = report(call(dest, compiler, "check", "--json", path))
            require(control["tokens"] == tokens - 2, "expected compiler to accept the fused control")
            for target in TARGETS:
                call(dest, compiler, "build", path, "-o", target, "--target", target)
                require((dest / target).read_bytes() == images[target], "fused control changed the image")
        count += 1
    print(f"Matched checks and {count * len(TARGETS)} target images for {count} valid programs")


def failures(tmp, compilers, fmts):
    count = 0
    for name, files, entry, kind, message in rejected(BOOT):
        folder = tmp / "rejected" / name
        packed, maps = layouts(folder, fmts, files)
        flags = ["--strict-borrows"] if name == "strict" else []
        issues = {}
        for layout, bundle in (("original", files), ("compact", packed)):
            directory = folder / layout
            for compiler in compilers.values():
                raw = call(directory, compiler, "check", "--json", *flags, entry, status=2)
                doc = report(raw)
                issue, = doc["diagnostics"]
                path = list(bundle)[-1]
                expected = dict(code=kind, message=message, **coordinates(bundle, path, issue["byte"]))
                require(doc == dict(schema="oil.check.v1", ok=False, diagnostics=[expected]), (name, doc))
                require(issues.setdefault(layout, issue) == issue, (name, "compiler hosts disagree"))
                for target in TARGETS:
                    output = call(directory, compiler, "build", *flags, "--map", "table", entry, "-o", "image",
                                  "--target", target, status=2, error=f"{message} {issue['combinedByte']}\n".encode())
                    require(not output and not any((directory / p).exists() for p in ("image", "table")),
                            (name, target, "unexpected failed build output"))
        mapped = translate(files, packed, maps, issues["compact"])
        require(mapped == issues["original"], (name, mapped, issues["original"]))
        require(mapped["byte"] != issues["compact"]["byte"], (name, "diagnostic should move"))
        count += 1
    print(f"Mapped {count} compiler failures back to the original bytes, including imported diagnostics")


def corpus(fmts):
    paths = sorted(BOOT.rglob("*.oil"))
    require(BOOT / "oil.oil" in paths, "bootstrap corpus missing")
    count = 0
    for path in paths:
        try:
            _, rows = compact(fmts, path.read_bytes())
        except ValueError as exc:
            raise ValueError(f"{path.relative_to(BOOT)}: {exc}") from exc
        count += len(rows)
    print(f"Matched {count:,} mapped tokens and compact fixed points across {len(paths):,} bootstrap files")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="require both Linux hosts including QEMU")
    parser.add_argument("--corpus", action="store_true", help="also check every bootstrap .oil file")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ofmt-compact-") as directory:
        tmp = Path(directory).resolve()
        compilers = hosts(args.both)
        fmts = build(tmp, compilers)
        print("Checking formatters on " + " and ".join(fmts))
        boundaries(fmts)
        success(tmp, compilers, fmts)
        failures(tmp, compilers, fmts)
        if args.corpus:
            corpus(fmts)


if __name__ == "__main__":
    main()
