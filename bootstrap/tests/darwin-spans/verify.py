"""Compare rebuilt Linux and Apple silicon compilers, or replay on a Mac."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile


TYPES = b"""record Pair<T>(first: option<T>, last: option<T>);

fn value(r: result) -> u64 needs { native } {
    match r { ok(n) { n } err(e) { let failed = fault("unexpected error", e); 0 } }
}
"""

OPTIONS = """    let a = Pair(none, some(18446744073709551615));
    let b = Pair(last: none, ..a);
    let c: Pair<bytes> = Pair(none, none);
    let d = Pair(last: some("ok"), ..c);
    let e = Pair(if true { none } else { some(true) }, none);
    let f = Pair(last: some(false), ..e);
    match a.last { some(n) { print(n) } none { print("-") } };
    match b.last { some(n) { print(n) } none { print("-") } };
    match d.last { some(text) { print(text) } none { print("-") } };
    match e.first { some(flag) { print("present") } none { print("absent") } };
    match f.last { some(flag) { if flag { print("true") } else { print("false") } } none { print("-") } }
"""

# A nested loan covers [16, 18). The independent writer covers [14, 20).
# The marker follows a multibyte character on the same line as the call.
LOAN = """    let a = packed_set(16, 65);
    let b = packed_set(17, 66);
    let writer = subslice(packed_slice(12, 8), 2, 6);
    borrow view = subslice(packed_slice(13, 7), 3, 2);
    let tag = Pair(none, some("λ")); let written = ACTION;
    match tag.last { some(text) { write(text) } none { write("-") } };
    print(written);
    print(value(slice_get(view, 0)));
    print(value(slice_get(view, 1)))
"""


def cases():
    # An @ marks the expected diagnostic. An ordinary run of each strict
    # rejection also observes the precise bytes changed through the loan.
    yield "options", OPTIONS, b"18446744073709551615\n-\nok\nabsent\nfalse\n", None
    for name, body, message in [
        ("absent", "let x = @Pair(none, none);", "cannot infer option payload"),
        ("mixed", "let x = Pair(some(1), @some(true));", "type argument mismatch"),
        ("payload", "let x: Pair<@slice> = Pair(none, none);", "invalid option payload type"),
        ("update", 'let x = Pair(some(1), none); let y = Pair(last: some("λ"), ..@x);',
         "record update base type mismatch"),
    ]:
        yield name, "    " + body + "\n", None, message

    for name, action, result in [
        ("adjacent-word", "packed_put_word(8, 42)", 42),
        ("copy-source", "packed_copy(18, 16, 2)", 2),
        ("outside-index", "value(slice_put(writer, 4, 42))", 42),
        # Two decoded bytes occupy cells 0 and 1 even with capacity four.
        ("short-literal", r'value(bytes_to_cells("A\n", 0, 4))', 2),
    ]:
        yield name, LOAN.replace("ACTION", action), f"λ{result}\n65\n66\n".encode(), None
    for name, action, result, first, last in [
        ("byte", "@packed_set(16, 42)", 42, 42, 66),
        ("word", "@packed_put_word(9, 42)", 42, 0, 66),
        ("cell", "@put_cell(2, 42)", 42, 42, 0),
        ("copy", "@packed_copy(17, 16, 1)", 1, 65, 65),
        ("independent", "value(@slice_put(packed_slice(16, 2), 0, 7))", 7, 7, 66),
        ("inside-index", "value(@slice_put(writer, 3, 42))", 42, 65, 42),
        ("literal", r'value(@bytes_to_cells("AB\n", 0, 4))', 3, 10, 0),
    ]:
        output = f"λ{result}\n{first}\n{last}\n".encode()
        yield name, LOAN.replace("ACTION", action), output, "write overlaps borrowed slice"


def native(program, *args):
    if platform.system() == "Darwin":
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", program], check=True, timeout=30)
    return subprocess.run([program, *args], input=b"", capture_output=True, timeout=15)


def compilers(tmp, apple):
    system, machine = platform.system(), platform.machine()
    if apple is None:
        target = Path(__file__).resolve().parents[2] / "targets/macos"
        subprocess.run([target / "rebuild.sh", tmp / "mac"], check=True, timeout=60)
        apple = tmp / "mac/oil-macos"
    if (system, machine) == ("Darwin", "arm64"):
        return [("macos-arm64", apple, native)]
    if system != "Linux" or machine not in ("x86_64", "aarch64"):
        raise SystemExit("Requires Linux x64/ARM64 or Apple silicon")

    boot = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(boot / "targets/macos"))
    from verify_shared import execute
    runner = []
    if machine == "x86_64":
        qemu = os.environ.get("QEMU_AARCH64") or shutil.which("qemu-aarch64")
        if not qemu:
            raise SystemExit("Set QEMU_AARCH64 to run the Apple silicon compiler on Linux x64")
        runner = [qemu]

    def adapted(program, *args):
        return execute(tmp, runner, program.read_bytes(), args=args)

    host = "linux-x64" if runner else "linux-arm64"
    linux = tmp / host
    subprocess.run([boot / "seeds" / ("oil-" + host), "build", boot / "oil.oil", "-o", linux],
                   check=True, timeout=60)
    return [(host, linux, native), ("macos-arm64-adapted", apple, adapted)]


def exercise(targets, header, source, *, strict=True, output=None, issue=None):
    args = ["--must-use"]
    if strict:
        args.append("--strict-borrows")
    args.extend([header, source])
    status = 2 if issue else 0
    error = f"{issue['message']} {issue['combinedByte']}\n".encode() if issue else b""
    reference = None
    for label, compiler, run in targets:
        app = source.parent / f"{label}-{source.stem}-{'strict' if strict else 'ordinary'}"
        proc = run(compiler, "check", "--json", "--all", *args)
        assert (proc.returncode, proc.stderr) == (status, b""), (app, proc)
        report = json.loads(proc.stdout)
        assert report["schema"] == "oil.check.v1" and report["ok"] is (issue is None), (app, report)
        assert report["diagnostics"] == ([issue] if issue else []), (app, report)
        proc = run(compiler, "build", *args, "-o", app)
        assert (proc.returncode, proc.stdout, proc.stderr) == (status, b"", error), (app, proc)
        if issue:
            assert not app.exists(), app
        else:
            assert report.pop("imageBytes") == app.stat().st_size, app
            report.pop("tokenSlots")  # Target-specific runtime names.
            proc = run(app)
            assert (proc.returncode, proc.stdout, proc.stderr) == (0, output, b""), (app, proc)
        if reference is not None:
            assert report == reference, (app, report, reference)
        reference = report


def verify(tmp, targets):
    header = tmp / "types.oil"
    header.write_bytes(TYPES)
    runs = rejected = 0
    for name, body, output, message in cases():
        source = tmp / (name + ".oil")
        marked = ("fn main() -> unit needs { native, stdout } {\n" + body + "}\n").encode()
        source.write_bytes(marked.replace(b"@", b""))
        if output is not None:
            exercise(targets, header, source, strict=message is None, output=output)
            runs += 1
        if message:
            prefix, _ = marked.split(b"@")
            # The loader inserts a newline between ordered input files.
            offset = len(TYPES) + 1 + len(prefix)
            issue = dict(code="check", message=message, file=str(source), byte=len(prefix),
                         combinedByte=offset, line=prefix.count(b"\n") + 1,
                         column=len(prefix) - prefix.rfind(b"\n"))
            exercise(targets, header, source, issue=issue)
            rejected += 1
    print(f"Verified {runs} executions and {rejected} exact rejections per target on "
          + ", ".join(label for label, _, _ in targets))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable test assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", nargs="?", type=Path, help="existing Apple silicon compiler instead of rebuilding")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory).resolve()
        verify(folder, compilers(folder, options.compiler.resolve() if options.compiler else None))
