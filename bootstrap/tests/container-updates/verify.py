"""Exercise inline option updates with the checked-in Linux seeds."""
import argparse
import subprocess
import sys
import tempfile
from itertools import zip_longest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import cases
import errors
import probes
from compact import verify as compact
from compact.oracle import coordinates, report, require, translate

FLAGS = (errors.MUST, errors.STRICT)


def check(directory, compiler, files, flags, ok=True):
    raw = compact.call(directory, compiler, "check", "--json", "--all", *flags, *files,
                       status=0 if ok else 2)
    doc = report(raw)
    require(doc["schema"] == "oil.check.v1" and doc["ok"] is ok, (directory, flags, doc))
    if ok:
        require(not doc["diagnostics"], doc)
    return doc


def execute(directory, command, expected):
    data = directory / "input"
    data.write_bytes(cases.INPUT)
    for mode, args, source in (("pipe", [], cases.INPUT), ("file", [data], b"")):
        output = compact.call(directory, command, *args, source=source)
        if output != expected:
            for line, (got, want) in enumerate(zip_longest(output.splitlines(True), expected.splitlines(True))):
                if got != want:
                    pair, mask = divmod(line, 1 << len(cases.FIELDS))
                    raise ValueError((directory, command, mode, pair, mask, got, want))
    # The same file fit exactly. A failed read must not process a partial row.
    data.write_bytes(cases.INPUT + b"\0")
    require(compact.call(directory, command, data, status=2) == b"27\n", "expected EFBIG")
    require(compact.call(directory, command, "missing", status=2) == b"2\n", "expected ENOENT")


def valid(folder, compilers, fmts, kind):
    files, expected = cases.matrix(kind)
    packed, maps = compact.layouts(folder, fmts, files)
    images = {}
    for layout, bundle in (("original", files), ("compact", packed)):
        directory = folder / layout
        source = b"\n".join(bundle.values())
        for host, compiler in compilers.items():
            doc = check(directory, compiler, bundle, FLAGS)
            require(doc["sourceBytes"] == len(source) and doc["tokens"] == sum(map(len, maps.values())), doc)
            for flags in ((), (errors.MUST,), (errors.STRICT,)):
                require(check(directory, compiler, bundle, flags) == doc, (directory, host, flags))
            for target in compact.TARGETS:
                exe = directory / f"app-{host}-{target}"
                out = compact.call(directory, compiler, "build", *FLAGS, *bundle, "-o", exe, "--target", target)
                image = exe.read_bytes()
                require(not out and images.setdefault(target, image) == image, (directory, host, target))
                if target == host and layout == "original":
                    execute(directory, [*compiler[:-1], exe], expected)
            # No arguments selects plain stdin compilation for the host.
            stream = compact.call(directory, compiler, source=source)
            require(stream == images[host] and len(stream) == doc["imageBytes"], (directory, host))
    print(f"{kind} matched {len(expected.splitlines())} updates on {', '.join(compilers)}", flush=True)


def invalid(folder, compilers, fmts, case):
    files, byte = case.files()
    packed, maps = compact.layouts(folder, fmts, files)
    code = "discarded-result" if case.flag == errors.MUST else "check"
    expected = dict(code=code, message=case.message, **coordinates(files, "bad.oil", byte))
    for layout, bundle in (("original", files), ("compact", packed)):
        directory = folder / layout
        source = b"\n".join(bundle.values())
        for host, compiler in compilers.items():
            issue, = check(directory, compiler, bundle, FLAGS, False)["diagnostics"]
            original = translate(files, packed, maps, issue) if layout == "compact" else issue
            require(original == expected, (directory, host, original, expected))
            error = f"{case.message} {issue['combinedByte']}\n".encode()
            plain = compact.call(directory, compiler, "check", *FLAGS, *bundle, status=2, error=error)
            require(not plain, (directory, host, plain))
            if case.flag:
                # The other check in isolation and unflagged stream mode must still accept.
                other = [flag for flag in FLAGS if flag != case.flag]
                doc = check(directory, compiler, bundle, other)
                require(len(compact.call(directory, compiler, source=source)) == doc["imageBytes"], doc)
                require(check(directory, compiler, bundle, [case.flag], False)["diagnostics"] == [issue], issue)
            else:
                require(not compact.call(directory, compiler, source=source, status=2, error=error), directory)
            for target in compact.TARGETS:
                exe = directory / f"bad-{host}-{target}"
                table = exe.with_suffix(".map")
                out = compact.call(directory, compiler, "build", *FLAGS, "--map", table, *bundle,
                                   "-o", exe, "--target", target, status=2, error=error)
                require(not out and not exe.exists() and not table.exists(), (directory, host, target))


def survey(folder, compilers):
    for name, text in probes.EXAMPLES.items():
        path = folder / f"{name}.oil"
        path.write_text(text + "\nfn main() -> unit {}\n")
        for host, compiler in compilers.items():
            p = subprocess.run([*compiler, "check", "--json", "--all", *FLAGS, path],
                               input=b"", capture_output=True, timeout=30)
            doc = report(p.stdout)
            require(p.returncode == (0 if doc["ok"] else 2) and not p.stderr, (host, name, p))
            print(host, name, "accepted" if doc["ok"] else doc["diagnostics"][0]["message"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="require the second host and its emulator")
    parser.add_argument("--probe", action="store_true", help="only report support for reduced examples")
    args = parser.parse_args()
    compilers = compact.hosts(args.both)
    if len(compilers) < 2:
        print("No emulator found. Cross-building both targets, running only the native host.")
    with tempfile.TemporaryDirectory(prefix="oil-container-updates-") as tmp:
        folder = Path(tmp).resolve()
        if args.probe:
            survey(folder, compilers)
            return
        fmts = compact.build(folder, compilers)
        for kind in cases.VALUES:
            valid(folder / kind, compilers, fmts, kind)
        failures = list(errors.failures())
        for case in failures:
            invalid(folder / case.name, compilers, fmts, case)
        print(f"Verified {len(failures)} rejections before and after compaction on {', '.join(compilers)}")


if __name__ == "__main__":
    main()
