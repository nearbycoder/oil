"""Check exact source selection and fail-closed behavior of the build helper."""
from pathlib import Path
import subprocess
import sys
import tempfile

native, emulator, other = sys.argv[1:]
commands = [[native]] + ([[emulator, other]] if emulator else [])

# Missing final LF on both files exercises the boundary between modules.
scan = """// keep
fn scan() -> unit needs { native, stdout, args } {
    if cell(1) == 524288 { error("token_limit") };
    // leave this comment alone;
    while more() { advance() }
}
fn inputs() -> unit needs { native, fs } {}"""
declarations = """// omitted with inputs
fn syntax(t:u64) -> unit needs { native, stdout, args } {}
fn ident() -> u64 needs { native, stdout, args } { 1 }
fn parse() -> unit needs { native, args, stdout } {
    let t = ident();
    check(t)
}"""
query = """fn ignored() -> unit {}
fn under_cursor() -> bool { true }
fn locate() -> unit {}
fn other() -> unit {}
"""
buffer = """// omit preamble
fn send() -> unit {}
fn flush() -> unit { send() }
"""
expected = (b"""// keep
fn scan() -> unit needs { native } {
    for index_pass in range(1) {
    if cell(1) == TOKEN_LIMIT { error("token_limit") }; if index_failed() { break };
    // leave this comment alone;
    while !index_failed() && (more()) { advance() }
    }
}
fn ident() -> u64 needs { native } { 1 }
fn parse() -> unit needs { native } {
    for index_pass in range(1) {
    let t = ident(); if index_failed() { break };
    check(t)
    }
}
""", b"fn under_cursor() -> bool { true }\nfn locate() -> unit {}\n",
            b"fn flush() -> unit { send() }\n")


def check(sources, error=None, occupied=False):
    reference = None
    for cmd in commands:
        with tempfile.TemporaryDirectory() as folder:
            inputs = [Path(folder, f"source {i}") for i in range(4)]
            outputs = [Path(folder, f"output {i}") for i in range(3)]
            for p, source in zip(inputs, sources):
                if source is not None:
                    p.write_bytes(source.encode())
            if occupied:
                outputs[0].write_bytes(b"existing")
            result = subprocess.run([*cmd, *inputs, *outputs], capture_output=True, timeout=10)
            assert not result.stdout
            if error:
                assert result.returncode == 2 and result.stderr.startswith(error), result
                if occupied:
                    assert outputs[0].read_bytes() == b"existing"
                continue
            assert result.returncode == 0 and not result.stderr, result
            files = tuple(p.read_bytes() for p in outputs)
            if reference is not None:
                assert reference == files, "prepared source bytes differ between targets"
            reference = files
    return reference


fixture = (scan, declarations, query, buffer)
assert check(fixture) == expected
check(fixture, b"cannot write olsp source", occupied=True)
for source, error in [
    (None, b"cannot read oindex source"),
    (" " * (1048576 + 1), b"cannot read oindex source"),
    (scan.replace("524288", "524289"), b"unexpected oindex token guard count"),
    (scan + "\n" + scan, b"unexpected oindex token guard count"),
    (scan.replace("while more() {", "while more()\n    {"), b"unexpected oindex loop"),
]:
    check((source, declarations, query, buffer), error)
check((scan, declarations[:-1], query, buffer), b"unclosed oindex function")
check((scan, declarations, query.replace("locate", "lost"), buffer), b"expected under_cursor")
check((scan, declarations, query, buffer.replace("send", "lost")), b"expected send")

files = [Path(f"tools/oindex/{name}.oil").read_text() for name in ("scan", "declarations", "query", "buffer")]
parser, cursor, output = check(files)
assert parser.count(b"cell(1) == TOKEN_LIMIT") == 1
assert b"process_exit(" not in parser and b"fn syntax(" not in parser and b"fn error(" not in parser
assert b"fn send(" not in output and b"fn flush(" in output
assert cursor.count(b"fn ") == 2
print(f"olsp prepare passed on {len(commands)} target(s)")
