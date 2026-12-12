"""Check decoded bytes_to_cells spans with the Linux and Apple silicon compilers."""
import argparse
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

TESTS = Path(__file__).resolve().parents[1]
BOOT = TESTS.parent
sys.path.insert(0, str(TESTS))
from generics.verify import build, hosts

# Share the two-file check/build/run assertions and Mach-O adapter.
DARWIN = runpy.run_path(str(TESTS / "darwin-spans/verify.py"))

HEADER = b"""fn show(borrow v: slice, i: u64) -> unit needs { native, stdout } {
    match slice_get(v, i) { ok(n) { print(n) } err(e) { print("empty") } }
}
fn pick(a: bytes, b: bytes, c: bytes) -> bytes { c }
"""


def cases():
    # @ marks the strict error. Check the transfer result and the byte read
    # through the live loan even when the compiler cannot prove an overlap.
    yield "bare", '@bytes_to_cells("B", 2, 1)', 1, 66
    yield "grouped", '@bytes_to_cells(("B"), 2, 1)', 1, 66, (14, 4, 2)
    yield "last-byte", '@bytes_to_cells(("B"), 2, 1)', 1, 0, (23, 1, 0)
    yield "nested", '@bytes_to_cells(((("B"))), (2), (1),)', 1, 66
    yield "deep", '@bytes_to_cells(' + '(' * 128 + '"B"' + ')' * 128 + ', 2, 1)', 1, 66
    yield "comment", '@bytes_to_cells(( // "unrelated" )\n ("B")), 2, 1)', 1, 66
    yield "utf8", r'@bytes_to_cells((("λ\n")), 0, 3)', 3, 10
    yield "escapes", r'@bytes_to_cells(("\"\\\t"), 0, 3)', 3, 9
    yield "in-branch", 'if flag { @bytes_to_cells(("B"), 2, 1) } else { ok(0) }', 1, 66
    inner = 'if flag { let _discard_n = @bytes_to_cells(("B"), 2, 1); text } else { "" }'
    yield "inner-call", f'bytes_to_cells(({inner}), 2, 1)', 0, 66
    yield "later-literal", '@bytes_to_cells(("B"), 2, if flag { let x = ""; 1 } else { 1 })', 1, 66

    yield "adjacent-left", r'bytes_to_cells((("A\n")), 0, 4)', 2, 65
    yield "adjacent-right", 'bytes_to_cells(("B"), 3, 1)', 1, 65
    yield "empty", 'bytes_to_cells((("")), 2, 1)', 0, 65
    yield "empty-loan", 'bytes_to_cells(("B"), 2, 1)', 1, "empty", (16, 0, 0)
    yield "too-short", 'bytes_to_cells((("AB")), 2, 1)', "err", 65
    yield "invalid-range", 'bytes_to_cells(("B"), 2, 4194304)', "err", 65

    # A stale or embedded literal must never stand in for the argument.
    # The trailing comma puts "B" at the exact midpoint of the pick call.
    yield "parameter", 'bytes_to_cells(((text)), 2, 1)', 0, 65
    yield "call", 'bytes_to_cells(((pick(text, "B", text,))), 2, 1)', 0, 65
    yield "branch", 'bytes_to_cells((if flag { text } else { "B" }), 2, 1)', 0, 65
    yield "match", 'bytes_to_cells((match some(text) { some(s) { s } none { "B" } }), 2, 1)', 0, 65
    yield "local", '@bytes_to_cells((saved), 2, 1)', 1, 66
    # Preserve the decoded byte length before the loan starts and across
    # unrelated literals. The third cell of the UTF-8 value holds a newline.
    yield "early", '@bytes_to_cells(early, 0, 3)', 3, 10
    yield "alias", '@bytes_to_cells(((copy)), 0, 3)', 3, 10
    yield "alias-short", 'bytes_to_cells(copy, 0, 2)', "err", 65
    yield "alias-adjacent", 'bytes_to_cells(copy, 0, 4)', 3, 65, (24, 1, 0)
    yield "empty-copy", 'bytes_to_cells(blank, 2, 1)', 0, 65
    yield "local-after", 'bytes_to_cells(saved, 2, 4)', 1, 65, (24, 1, 0)
    # A retired slot's previous length must not leak into a parameter copy,
    # match payload or loop local.
    yield "retired", 'bytes_to_cells(later, 2, 1)', 0, 65
    yield "payload", 'match some(text) { some(b) { bytes_to_cells(b,2,1) } none { ok(0) } }', 0, 65
    yield "loop-copy", ('ok(fold i in range(2) with n=0 { let b=text; '
                        'match bytes_to_cells(b,2,1) { ok(k) { wrap_add(n,k) } err(e) { e } } })'), 0, 65
    yield "equal-arms", '@bytes_to_cells((if flag { "B" } else { "C" }), 2, 1)', 1, 66
    yield "equal-utf8", '@bytes_to_cells((if flag { "λ" } else { "AB" }), 1, 2)', 2, 187
    yield "equal-adjacent", 'bytes_to_cells((if flag { "B" } else { "C" }), 1, 2)', 1, 65
    yield "unequal-arms", 'bytes_to_cells((if flag { "" } else { "B" }), 2, 1)', 0, 65
    yield "dynamic-start", 'bytes_to_cells(("B"), dest, 1)', 1, 66
    yield "dynamic-capacity", 'bytes_to_cells(("B"), 2, cap)', 1, 66


def compilers(tmp, require_all):
    runners, _ = hosts()
    if require_all and len(runners) != 2:
        raise SystemExit("Set QEMU_AARCH64 on Linux x64 or QEMU_X86_64 on Linux ARM64")
    if set(runners) == {"linux-x64"}:
        compiler = tmp / "linux-x64"
        build([BOOT / "seeds/oil-linux-x64"], BOOT / "oil.oil", compiler, "linux-x64")
        return [("linux-x64", compiler, DARWIN["native"])]
    targets = DARWIN["compilers"](tmp, None)
    for host, runner in runners.items():
        if runner:
            compiler = tmp / host
            build([*runner, BOOT / "seeds" / ("oil-" + host)], BOOT / "oil.oil", compiler, host)

            def guest(program, *args, runner=runner):
                return subprocess.run([*runner, program, *args], input=b"", capture_output=True, timeout=30)

            targets.append((host, compiler, guest))
    return targets


def program(call, result, after, view=(16, 8, 0)):
    start, size, index = view
    marked = f"""fn probe(text: bytes, flag: bool, dest: u64, cap: u64) -> unit needs {{ native, stdout }} {{
    let init = packed_set({start + index}, 65);
    let early:bytes = (("λ\\n"));
    let a = early;
    let blank = "";
    borrow v = packed_slice({start}, {size});
    show(v, {index});
    let copy: bytes = (a);
    let saved = "B";
    if flag {{ let retired = saved; let retired2 = saved; let retired3 = saved; }};
    let later: bytes = text;
    let written = {call};
    match written {{ ok(n) {{ print(n) }} err(e) {{ print("err") }} }};
    show(v, {index})
}}
fn main() -> unit needs {{ native, stdout }} {{ probe("", true, 2, 1) }}
""".encode()
    before = 65 if size else "empty"
    return marked, f"{before}\n{result}\n{after}\n".encode()


def verify(tmp, targets):
    header = tmp / "helpers.oil"
    header.write_bytes(HEADER)
    runs = rejected = 0
    for name, *args in cases():
        source = tmp / (name + ".oil")
        marked, output = program(*args)
        source.write_bytes(marked.replace(b"@", b""))
        DARWIN["exercise"](targets, header, source, strict=b"@" not in marked, output=output)
        runs += 1
        if b"@" in marked:
            prefix, _ = marked.split(b"@")
            issue = dict(code="check", message="write overlaps borrowed slice", file=str(source),
                         byte=len(prefix), combinedByte=len(HEADER) + 1 + len(prefix),
                         line=prefix.count(b"\n") + 1, column=len(prefix) - prefix.rfind(b"\n"))
            DARWIN["exercise"](targets, header, source, issue=issue)
            rejected += 1
    print(f"Verified {runs} executions and {rejected} exact strict rejections per target on "
          + ", ".join(label for label, _, _ in targets))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable test assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-all", action="store_true", help="require both Linux hosts and adapted Darwin")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory).resolve()
        verify(folder, compilers(folder, args.require_all))
