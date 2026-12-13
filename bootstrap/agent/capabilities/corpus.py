"""Source and independent output oracles for the Oil host matrix."""

import hashlib
from pathlib import Path
import runpy


HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
ROOT = BOOT.parent


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source(fixture):
    if "path" in fixture:
        data = (ROOT / fixture["path"]).read_bytes()
        if digest(data) != fixture["sha256"]:
            raise ValueError(f"Changed fixture {fixture['path']}")
        return data
    return fixture["source"].encode()


def file_case(path, output=None):
    case = {"path": path.relative_to(ROOT).as_posix(), "sha256": digest(path.read_bytes())}
    if output is not None:
        case["stdout"] = output.decode()
    return case


def portable():
    # Reuse the portable suite's byte oracles. Never learn stdout from a compiler.
    directory = BOOT / "tests/portable"
    tests = runpy.run_path(str(directory / "verify.py"))
    outputs = {name: output for group in ("GOOD", "NARROW_GOOD", "SEED_GOOD", "RECORD_OPTION_GOOD")
               for name, output in tests[group].items()}
    names = {
        "constants": "constants", "unsigned": "numbers", "signed": "signed",
        "narrow-unsigned": "narrow", "narrow-signed": "signed-widths",
        "record-fold": "records", "record-update": "updates", "record-labeled": "labeled",
        "enum-record-guards": "guards", "loop-control": "guard-loop", "option": "options",
        "result": "wide", "try": "flow", "typed-result": "band", "slice-result": "typed",
        "array-get": "indexed", "array-set": "checked-update", "callback": "callbacks",
        "borrow": "packet", "generic-option-field": "generic-option",
        "record-option-layout": "record-option-limits",
    }
    for name, stem in names.items():
        yield "lang." + name, file_case(directory / f"{stem}.oil", outputs[stem])
    yield "lang.typed-recovery", file_case(BOOT / "tests/typed-effects/lookup.oil",
                                          b"live\n42\ncache\n41\nprivate\ndenied\nmissing 41\n")


def signature(row, omit=None):
    # Check and emit a real call, even for host operations we must not run.
    args = {"bytes": '"x"', "u64": "1", "i64": "-1", "bool": "false", "slice": "packed_slice(0, 1)"}
    needs = [name for name in row["needs"] if name != omit]
    clause = " needs { " + ", ".join(needs) + " }" if needs else ""
    call = row["name"] + "(" + ", ".join(args[t] for t in row["args"]) + ")"
    return {"source": f'fn probe() -> {row["returns"]}{clause} {{\n    {call}\n}}\nfn main() -> unit {{}}\n',
            "needs": needs}


def fixtures(language, inventory):
    yield from portable()
    dialect = language["dialects"]["bootstrap"]
    for key, examples, example in [
        ("lang.signed-cells", dialect["signedCells"], "offset"),
        ("lang.generic-option-binding", dialect["genericRecords"]["optionFields"], "binding"),
        ("reject.unbound-record", dialect["genericRecords"]["optionFields"], "unbound"),
        ("lang.option-result", dialect["result"]["optionSuccess"], "states"),
        ("reject.option-result-range", dialect["result"]["optionSuccess"], "rangedError"),
        ("lang.option-array", dialect["fixedArrays"]["optionElements"], "states"),
        ("reject.unbound-array", dialect["fixedArrays"]["optionElements"], "unbound"),
        ("reject.wide-update", dialect["fixedArrays"]["optionElements"], "wideUpdate"),
    ]:
        case = examples["examples"][example]
        yield key, {k: case[k] for k in ("source", "stdout") if k in case}

    yield "lang.generic-record", {
        "source": "record Box<T>(item: T);\nfn main() -> unit needs { stdout } { print(Box(42).item) }\n",
        "stdout": "42\n"}
    yield "lang.generic-function", {
        "source": "fn id<T>(x: T) -> T { x }\nfn main() -> unit needs { stdout } { print(id(42)) }\n",
        "stdout": "42\n"}
    yield "lang.record-option", {
        "source": """record Item(value: option<bool>);
fn main() -> unit needs { stdout } {
    match Item(some(false)).value { some(v) { if !v { print(42) } } none {} }
}
""", "stdout": "42\n"}
    yield "lang.while", {
        "source": "fn main() -> unit needs { stdout } { while false { print(0) }; print(42) }\n",
        "stdout": "42\n"}
    yield "lang.collection-loop", {
        "source": "fn main() -> unit needs { stdout } { for i, item in [10, 31] { print(wrap_add(i, item)) } }\n",
        "stdout": "10\n32\n"}
    yield "lang.generic-enum", {
        "source": """enum Seat<T> { Taken(T), Free }
fn main() -> unit needs { stdout } {
    let s: Seat<u64> = Seat.Taken(42);
    match s { Seat.Taken(n) { print(n) } Seat.Free { print(0) } }
}
""", "stdout": "42\n"}
    yield "lang.interpolation", {
        "source": 'fn main() -> unit needs { stdout } { let n = 42; print(f"count {n}") }\n',
        "stdout": "count 42\n"}
    yield "lang.format", {
        "source": """fn main() -> unit needs { native, stdout } {
    match format(100, 8, f"count {42}") { ok(s) { print(s) } err(code) { print(code) } }
}
""", "stdout": "count 42\n"}
    yield "lang.cleanup", {
        "source": """fn done(n: u64) -> unit needs { stdout } { print(n) }
fn main() -> unit needs { stdout } { on_exit done(42); print(10) }
""", "stdout": "10\n42\n"}
    yield "lang.stop-readings", file_case(BOOT / "examples/readings/src/main.oil",
        b"Stop 0: 42 waiting\nStop 1: closed\nStop 2: 0 waiting\n")
    yield "lang.array-with", {
        "source": """fn main() -> unit needs { stdout } {
    let a: [u64; 2] = [10, 32];
    let b = array_with(a, 1, 42);
    print(a[1]);
    print(b[1])
}
""", "stdout": "32\n42\n"}
    yield "lang.option-array-set", {
        "source": """fn main() -> unit needs { stdout } {
    let a: [option<u64>; 2] = [none, some(0)];
    match array_set(a, 0, some(42)) {
        ok(b) { match b[0] { some(n) { print(n) } none {} } }
        err(i) { print(i) }
    }
}
""", "stdout": "42\n"}
    yield "lang.checked-add", {
        "source": """fn main() -> unit needs { stdout } {
    match checked_add(18446744073709551615, 1) { ok(n) { print(n) } err(e) { print(e) } }
}
""", "stdout": "1\n"}
    yield "lang.dynamic-cell", {
        "source": """fn read(i: u64) -> u64 needs { native } { cell(i) }
fn main() -> unit needs { native, stdout } {
    let stored = put_cell(1, 42);
    print(read(1))
}
""", "stdout": "42\n"}

    for name, body in {
        "missing-stdout": 'let s = "café"; print(42)',
        "division": "let n = 42 / 0;",
        "array-bounds": "let n = [42][1];",
        "unknown-call": "unknown_operation()",
        "type": "let n: u64 = false;",
    }.items():
        yield "reject." + name, {"source": f"fn main() -> unit {{\n    {body}\n}}\n"}
    yield "lang.option-array-field", {
        "source": "record Row(data: [option<u64>; 2]);\nfn main() -> unit {}\n"}
    yield "lang.record-result", {
        "source": """record Row<T>(data: [option<T>; 2]);
fn read() -> result<Row<u64>, u64> { ok(Row([none, some(42)])) }
fn main() -> unit needs { stdout } {
    match read() {
        ok(row) { match row.data[1] { some(n) { print(n) } none { print(0) } } }
        err(e) { print(e) }
    }
}
""", "stdout": "42\n"}
    yield "reject.recursive-record", {
        "source": "record Chain(next: Chain);\nfn main() -> unit {}\n"}
    yield "reject.option-error", {
        "source": "fn f() -> result<u64, option<u64>> { err(none) }\nfn main() -> unit {}\n"}
    yield "reject.overlap", file_case(BOOT / "tests/strict-spans/overlap.oil")
    yield "policy.unused-result", {
        "source": "fn f() -> result { ok(42) }\nfn main() -> unit { let unused = f(); }\n",
        "stdout": ""}

    for effect in inventory["capabilities"]:
        yield "declares." + effect, {
            "source": f"fn main() -> unit needs {{ {effect} }} {{}}\n", "needs": [effect]}
    for row in inventory["builtins"]:
        suffix = "." + row["args"][0] if "aliasOf" in row else ""
        yield "builtin." + row["name"] + suffix, signature(row)
    # Omit each required effect in isolation. Keep other effects on the call.
    for name, effect in [
        ("cell", "native"), ("read_byte", "stdin"), ("argc", "args"), ("file_read", "fs"),
        ("local_close", "local"), ("monotonic_ms", "clock"), ("write_error", "stderr"),
        ("env", "env"), ("loopback_port", "network"),
    ]:
        row = next(row for row in inventory["builtins"] if row["name"] == name)
        yield "reject.missing-" + effect, signature(row, omit=effect)

    # Distinguish alternative source interfaces for the same host service.
    for name, effects, body, output in [
        ("args", "args", "print(argc()); print(arg(0))", "1\n42\n"),
        ("env", "env", 'print(env("OIL_HOST_VALUE"))', "42\n"),
        ("workspace", "native", "let x = packed_set(1, 42); print(cell(0))", "10752\n"),
        ("stdin-byte", "native, stdin", "print(read_byte()); print(read_byte())", "42\n256\n"),
        ("stdin-lines", "stdin", "for line in lines() { print(len(line)) }", "1\n"),
        ("stderr", "stderr", 'match write_error("42") { ok(n) { print(n) } err(e) {} }', "2\n"),
        ("clock", "clock", "match monotonic_ms() { ok(n) { print(42) } err(e) {} }", "42\n"),
        ("file-read", "native, fs",
         'match file_read("data", 0, 1) { ok(n) { print(cell(0)) } err(e) {} }', "42\n"),
        ("scoped-read", "fs",
         'match load() { ok(n) { print(n) } err(e) {} }', "1\n"),
        ("snapshot", "native", "let x = put_cell(0, 65); print(bytes_from_cells(0, 1))", "A\n"),
        ("pixels", "native", "let x = pixel_store(0, 42); print(pixel_load(0))", "42\n"),
        ("packed-write", "native",
         "let x = packed_set(1, 42); match packed_write(0, 2) { ok(n) {} err(e) {} }", "\0*"),
    ]:
        helper = ('fn load() -> result needs { fs } { with data = read("data", 2) { ok(len(data)) } }\n'
                  if name == "scoped-read" else "")
        case = {"source": helper + f"fn main() -> unit needs {{ {effects}, stdout }} {{\n    {body}\n}}\n",
                "needs": [*effects.split(", "), "stdout"], "stdout": output}
        case.update({
            "args": {"args": ["42"]}, "env": {"env": {"OIL_HOST_VALUE": "42"}},
            "stderr": {"stderr": "42"}, "stdin-byte": {"stdin": "*"}, "stdin-lines": {"stdin": "*\n"},
            "file-read": {"files": {"data": "*"}}, "scoped-read": {"files": {"data": "*"}},
        }.get(name, {}))
        yield "os." + name, case
        if name in ("stdin-lines", "scoped-read"):
            yield "reject.missing-" + name, {
                "source": case["source"].replace("needs { fs } ", "").replace(effects + ", ", "")}
    http = """fn handle(req: request) -> response { http_text(200, "ok") }
fn main() -> unit needs { network } {
    match http_serve(0, handle) { ok(n) {} err(e) {} }
}
"""
    yield "os.http-serve", {"source": http, "needs": ["network"]}
    yield "reject.missing-http", {"source": http.replace("needs { network } ", "")}
