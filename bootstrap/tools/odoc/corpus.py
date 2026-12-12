"""Verify the checked-in examples and compare complete outputs across CPUs."""
from pathlib import Path
import json
import os
import subprocess
import sys

compiler, program, emulator, other, temp, other_compiler, *project = sys.argv[1:]
versions = [Path("tools/odoc/examples") / f"v{i}.oil" for i in [1, 2]]


def output(*args, status=0):
    def run(prefix):
        r = subprocess.run([*prefix, *args], capture_output=True, timeout=15)
        assert r.returncode == status and not r.stderr, (args, r.returncode, r.stdout[:150])
        return r.stdout
    result = run([program])
    if emulator:
        assert run([emulator, other]) == result, args
    return result


for path in versions:
    exe = Path(temp) / path.stem
    subprocess.run([compiler, "build", path, "-o", exe], check=True, timeout=15)
    assert subprocess.check_output([exe], timeout=15) == b"0\n"
    assert json.loads(output("--require-docs", path))["coverage"]["documented"] == 2

args = ["--diff", "--rename", "admit", "allow", *versions]
changes = json.loads(output(*args, status=1))
assert [c["kind"] for c in changes["changes"]] == ["renamed", "removed", "added"]
assert changes["breakingCount"] == 2
assert b"2 breaking, 1 advisory." in output("--markdown", *args, status=1)
internal = json.loads(output("--all", *args, status=1))
assert [c["before"]["name"] for c in internal["changes"] if c.get("addedEffects")] == ["report", "main"]
assert b"4 breaking, 1 advisory." in output("--markdown", "--all", *args, status=1)
# Compare full reports for a version where main still has the same
# signature but the old implementation called a now-removed API.
edited = Path(temp) / "without_reset.oil"
edited.write_text(versions[0].read_text().replace(
    "// Reset a per-client counter.\nexport fn reset() -> u64 { 0 }", "").replace("report(reset())", "report(0)"))
subprocess.run([compiler, "check", "--json", edited], check=True, capture_output=True, timeout=15)
args = ["--diff", "--impact", "--all", "--no-doc-regressions", versions[0], edited]
analysis = json.loads(output(*args, status=1))
caller, = analysis["impact"]["callers"]
assert caller["name"] == "main" and caller["site"]["name"] == "reset" and caller["distance"] == 1
assert analysis["documentationCheck"]["passed"]
assert b"`main` via `reset`" in output("--markdown", *args, status=1)

# Two local helpers have distinct documentation and only one reaches gone.
# The old graph can traverse them, but neither is a cross-file API name.
left, right, revised = (Path(temp, name + ".oil") for name in ("left", "right", "revised"))
left.write_text("export fn gone()->u64{1}\n// Left only.\nprivate fn help()->u64{gone()}\n"
                "export fn first()->u64{help()}")
right.write_text("private fn help<T>(x:T)->T{x}\nexport fn second()->u64{help(2)}\nfn private()->unit{}")
revised.write_text("private fn help()->u64{1}\nexport fn first()->u64{help()}")
public = json.loads(output(left, right))
assert [f["name"] for f in public["functions"]] == ["gone", "first", "second"]
assert public["coverage"]["total"] == 3 and not json.loads(output("--search", "Left only", left, right))["matched"]
local = json.loads(output("--all", "--name", "help", "--by-file", left, right))
assert [f["doc"] for f in local["functions"]] == ["Left only.", None]
assert [row["documented"] for row in local["coverage"]["byFile"]] == [1, 0]
combined = left.read_bytes() + b"\n" + right.read_bytes()
for i, f in enumerate(local["functions"]):
    assert f["location"]["file"] == i and f["private"] and not f["exported"]
    assert f["spans"]["export"] is None and f["spans"]["private"] == [f["start"], f["start"] + 7]
    assert combined[slice(*f["spans"]["private"])] == b"private"
assert b"private fn help<T>(x: T) -> T" in output("--all", "--markdown", left, right)
for scope in [(), ("--all",)]:
    contract = output("--contract", *scope, left, right)
    assert contract == output("--contract", *scope, right, left)
    names = [f["name"] for f in json.loads(contract)["functions"]]
    assert names == (["first", "gone", "private", "second"] if scope else ["first", "gone", "second"])
    args = ("--diff", *scope, "--impact", "--before-files", "2", left, right)
    assert not json.loads(output(*args, right, left))["changes"]
    report = json.loads(output(*args, revised, right, status=1))
    change, = report["changes"]
    assert change["kind"] == "removed" and change["before"]["name"] == "gone"
    caller, = report["impact"]["callers"]
    assert (caller["name"], caller["site"]["name"], caller["distance"]) == ("first", "help", 2)

# Compare exact reports on both targets for a bound change and its caller.
old, new = Path(temp) / "old-range.oil", Path(temp) / "new-range.oil"
old.write_text("export fn pick(n:u64 [1 ..= 6], flag:bool)->u64[0..=255]{n}\n"
               "export fn first()->u64{pick(1,true)}")
new.write_text(old.read_text().replace("1 ..= 6", "1..=5").replace("255", "127"))
row, = json.loads(output("--contract", "--signature", "u64[1..=6],bool->*", old))["functions"]
assert row["returns"] == "u64[0..=255]"
args = ["--diff", "--impact", old, new]
report = json.loads(output(*args, status=1))
assert report["changes"][0]["reasons"] == ["parameter_type", "return_type"]
assert report["impact"]["callers"][0]["name"] == "first"
md = output("--markdown", *args, status=1)
assert b"pick(n: u64[1..=6], flag: bool) -> u64[0..=255]" in md
assert b"pick(n: u64[1..=5], flag: bool) -> u64[0..=127]" in md
# Query a compiler-checked example, then compare its spelling with an
# equivalent explicit range on both targets.
widths = Path("tests/narrow/widths.oil")
row, = json.loads(output("--all", "--contract", "--signature", "u32,u8[1..=255]->u32", widths))["functions"]
assert row["name"] == "quotient" and row["parameterTypes"] == ["u32", "u8[1..=255]"]
expanded = Path(temp) / "expanded.oil"
expanded.write_text(widths.read_text().replace("u8[1..=255]", "u64[1..=255]"))
assert json.loads(output("--all", "--diff", widths, expanded))["changes"] == []
# Check the signed record, function and caller on both hosts. Widening an
# interval changes its contract even though both versions still compile.
temperature = Path("tests/signed-native/temperature.oil")
query = "i64[-500..=500], i64[-20..=20] -> i64[-500..=500]"
row, = json.loads(output("--all", "--contract", "--signature", query, temperature))["functions"]
assert row["name"] == "correct" and row["parameterTypes"] == ["i64[-500..=500]", "i64[-20..=20]"]
assert b"record Reading(value: i64[-500..=500], channel: u8);" in output("--all", "--markdown", temperature)
revised = Path(temp) / "temperature.oil"
revised.write_text(temperature.read_text().replace("i64[-20..=20]", "i64[-21..=20]"))
subprocess.run([compiler, "check", revised], check=True, capture_output=True, timeout=15)
report = json.loads(output("--all", "--diff", "--impact", temperature, revised, status=1))
change, = report["changes"]
assert change["reasons"] == ["parameter_type"] and change["before"]["name"] == "correct"
caller, = report["impact"]["callers"]
assert caller["name"] == "main" and caller["site"]["name"] == "correct"
# Signed widths survive signature lookup and rendering. Widen just the
# return type of correct and check the report for its existing caller.
samples = Path("tests/signed-narrow/samples.oil")
query = "i8 [ - 128 ..= - 1 ] -> i8[-128..=-1]"
row, = json.loads(output("--all", "--signature", query, samples))["functions"]
assert row["name"] == "negative" and row["returns"] == "i8[-128..=-1]"
assert b"record Sample(channel: u8, raw: i16, offset: i8, index: i32);" in output("--all", "--markdown", samples)
revised = Path(temp) / "samples.oil"
revised.write_text(samples.read_text().replace("-> i16", "-> i32"))
subprocess.run([compiler, "check", revised], check=True, capture_output=True, timeout=15)
report = json.loads(output("--all", "--diff", "--impact", samples, revised, status=1))
change, = report["changes"]
assert change["reasons"] == ["return_type"] and change["before"]["name"] == "correct"
caller, = report["impact"]["callers"]
assert caller["name"] == "main" and caller["site"]["name"] == "correct"
# Compare full record reports across CPUs, then optionally check the
# library's layout and run its exported function in the reference evaluator.
sample = Path("tools/odoc/examples/records.oil")
contract = json.loads(output("--all", "--contract", sample))
assert [r["name"] for r in contract["records"]] == ["Lamp", "Point"]
assert b"record Point(x: u64, y: u64[0..=10], on: bool);" in output("--all", "--markdown", sample)
edited = Path(temp) / "narrower.oil"
edited.write_bytes(sample.read_bytes().replace(b"0..=10", b"0..=9"))
args = ["--all", "--diff", "--impact", sample, edited]
report = json.loads(output(*args, status=1))
change, = report["changes"]
assert change["reasons"] == ["field_type"] and change["before"]["name"] == "Point"
assert [c["name"] for c in report["impact"]["callers"]] == ["shift", "advance"]
assert b"record Point(x: u64, y: u64[0..=9], on: bool);" in output("--markdown", *args, status=1)
if reference := os.environ.get("OIL_REFERENCE"):
    checked = json.loads(subprocess.check_output([reference, "check", sample, "--json"], timeout=15))
    assert sorted(checked["records"], key=lambda r: r["name"]) == contract["records"]
    assert subprocess.check_output([reference, "eval", sample, "advance", "4"], timeout=15) == b"4\n"
    print("Checked record fields and evaluated the fold with the reference compiler")
# Both versions compile and run, but adding a variant means every existing
# exhaustive match needs an extra arm. Check direct and transitive impact.
sample = Path("tools/odoc/examples/enums.oil")
edited = Path(temp) / "more-pulses.oil"
edited.write_text(sample.read_text().replace("Count(u64),", "Count(u64), Paused(bool),")
                  .replace("Pulse.Count(n) { n }", "Pulse.Count(n) { n } Pulse.Paused(idle) { 0 }"))
for path in [sample, edited]:
    exe = Path(temp) / path.stem
    subprocess.run([compiler, "build", path, "-o", exe], check=True, timeout=15)
    assert subprocess.check_output([exe], timeout=15) == b"42\n"
    assert json.loads(output("--all", "--require-docs", path))["coverage"]["documented"] == 4
contract = json.loads(output("--all", "--contract", sample))
assert contract["enums"] == [{"name": "Pulse", "variants": [
    {"name": "Count", "type": "u64"}, {"name": "Toggle", "type": "bool"}]}]
if reference:
    checked = json.loads(subprocess.check_output([reference, "check", sample, "--json"], timeout=15))
    assert checked["enums"] == contract["enums"]
    assert subprocess.check_output([reference, "eval", sample, "total", "41", "1"], timeout=15) == b"42\n"
    print("Checked enum variants and evaluated the sample with the reference compiler")
args = ["--all", "--diff", "--impact", sample, edited]
report = json.loads(output(*args, status=1))
change, = report["changes"]
assert change["reasons"] == ["variant_count"] and change["before"]["name"] == "Pulse"
assert [(c["name"], c["site"]["name"], c["distance"]) for c in report["impact"]["callers"]] == [
    ("events", "Pulse", 1), ("total", "Pulse", 1), ("main", "total", 2)]
markdown = output("--markdown", *args, status=1)
assert b"enum Pulse { Count(u64), Toggle(bool) }" in markdown
assert b"enum Pulse { Count(u64), Paused(bool), Toggle(bool) }" in markdown
# Declaration parameter order is independent of the order of fields.
entries = Path("tests/generic-records/pass/updates.oil")
query = ["--all", "--contract", "--signature", "Entry<B,A>,B->Entry<B,A>"]
change, = json.loads(output(*query, entries))["functions"]
assert change["name"] == "change" and change["typeParameters"] == ["A", "B"]
entry, = json.loads(output("--all", "--contract", entries))["records"]
assert entry["typeParameters"] == ["Value", "Key"]
assert [field["type"] for field in entry["fields"]] == ["Key", "Value", "u64[1..=4]", "bool"]
renamed = Path(temp) / "renamed-parameter.oil"
renamed.write_text(entries.read_text().replace("Value", "Item"))
change, = json.loads(output("--all", "--diff", entries, renamed))["changes"]
assert change["reasons"] == ["type_parameter_name"] and not change["breaking"]
# Exercise declarations interleaved across multiple compiler-checked modules.
protocol = [Path("tests/const/protocol") / f"{name}.oil" for name in ("units", "frame", "checksum", "main")]
values = json.loads(output("--all", "--contract", *protocol))["constants"]
assert [c["name"] for c in values] == ["CAPACITY", "HEADER", "LIMIT", "MASK", "MAX_BODY", "WORD"]
assert values[4] == {"name": "MAX_BODY", "type": "u64[WORD..=CAPACITY-HEADER]", "value": "CAPACITY-(HEADER+WORD)"}
assert b"const MAX_BODY: u64[WORD..=CAPACITY-HEADER] = CAPACITY-(HEADER+WORD);" in output("--all", "--markdown", *protocol)
units = Path(temp) / "units.oil"
units.write_text(protocol[0].read_text().replace("2 * WORD", "WORD + WORD"))
args = ["--all", "--diff", "--impact", "--before-files", "4", *protocol, units, *protocol[1:]]
report = json.loads(output(*args, status=1))
change, = report["changes"]
assert change["reasons"] == ["constant_value"] and change["before"]["name"] == "HEADER"
assert {"Frame", "MAX_BODY", "payload", "checksum"} <= {r["name"] for r in report["impact"]["callers"]}

# A snapshot preserves the declared expressions in the array signatures
# and the constants themselves. Only the constant changes in this diff.
arrays = [Path("tools/oindex/examples/arrays", name + ".oil") for name in ("width", "main")]
assert not json.loads(output(*arrays))["matched"]
query = ["--all", "--signature", "[u64; WIDTH], fn(u64) -> u64 -> [u64; (LAST + 1)]"]
row, = json.loads(output("--contract", *query, *arrays))["functions"]
assert row["name"] == "rotate" and row["parameterTypes"] == ["[u64;WIDTH]", "fn(u64)->u64"]
assert row["returns"] == "[u64;(LAST+1)]"
assert b"fn rotate(pair: [u64;WIDTH], f: fn(u64)->u64) -> [u64;(LAST+1)]" in output("--markdown", *query, *arrays)
assert json.loads(output("--all", "--contract", *arrays))["constants"] == [
    {"name": "LAST", "type": "u64", "value": "1"}, {"name": "WIDTH", "type": "u64", "value": "LAST+1"}]
new = Path(temp) / "width.oil"
new.write_text(arrays[0].read_text().replace("= 1;", "= 2;"))
report = json.loads(output("--all", "--diff", "--impact", "--before-files", "2",
                           *arrays, new, arrays[1], status=1))
change, = report["changes"]
assert change["reasons"] == ["constant_value"] and change["before"]["name"] == "LAST"
assert [(c["name"], c["site"]["name"], c["distance"]) for c in report["impact"]["callers"]] == [
    ("WIDTH", "LAST", 1), ("rotate", "LAST", 1), ("main", "WIDTH", 2)]

# A result's internal comma does not change arity. Track constants inside
# its payload and effects inside each eager argument of a checked update.
checked = [arrays[0], arrays[1].with_name("checked.oil")]
query = ["--all", "--signature", "result<[u64; WIDTH], u64> -> result<[u64; (LAST + 1)], u64>"]
assert not json.loads(output(*checked))["matched"]
row, = json.loads(output("--contract", *query, *checked))["functions"]
assert row == {"name": "relay", "parameterTypes": ["result<[u64;WIDTH],u64>"],
               "returns": "result<[u64;(LAST+1)],u64>", "exported": False, "effects": []}
assert b"fn relay(r: result<[u64;WIDTH],u64>) -> result<[u64;(LAST+1)],u64>" in output("--markdown", *query, *checked)
report = json.loads(output("--all", "--diff", "--impact", "--before-files", "2",
                           *checked, new, checked[1], status=1))
assert ("relay", "LAST", 1) in [(c["name"], c["site"]["name"], c["distance"]) for c in report["impact"]["callers"]]
revised = Path(temp) / "checked.oil"
for operand in ("receive", "offset", "replacement"):
    before, rest = checked[1].read_text().split("fn " + operand + "(")
    revised.write_text(before + "fn " + operand + "(" + rest.replace("needs { stdout }", "needs { stdout, args }", 1))
    report = json.loads(output("--all", "--diff", "--impact", "--before-files", "2",
                               *checked, checked[0], revised, status=1))
    change, = report["changes"]
    assert change["before"]["name"] == operand and change["addedEffects"] == ["args"]
    assert [(c["name"], c["site"]["name"], c["distance"]) for c in report["impact"]["callers"]] == [
        ("show", operand, 1), ("main", "show", 2)]

# Use the same selectors on both CPUs, including a callback next to a
# typed result and two arrows separated only by a scalar return type.
options = Path("tests/option/pass/find.oil")
callbacks = Path("tests/callbacks/mixed.oil")
row, = json.loads(output("--all", "--signature", "option<bool>->option<bytes>", options))["functions"]
assert row["name"] == "describe"
attempt = Path("tools/odoc/examples/attempt.oil")
exe = Path(temp) / "attempt"
subprocess.run([compiler, "build", attempt, "-o", exe], check=True, timeout=15)
assert subprocess.check_output([exe], timeout=15) == b"(none)\n1\npending\nack\n1\nsent\n"
selector = ["--all", "--require-docs", "--search", "note:option<bytes>"]
row, = json.loads(output(*selector, attempt))["records"]
assert [f["type"] for f in row["fields"]] == ["option<bytes>", "u8[1..=MAX_ATTEMPTS]", "option<bool>"]
assert b"record Attempt(note: option<bytes>, count: u8[1..=MAX_ATTEMPTS], success: option<bool>);" in output(
    "--markdown", *selector, attempt)
query = "T,fn(u64)->bytes,result<Pair,bytes>,fn(u64,u64)->u64,u8,fn()->unit->T"
row, = json.loads(output("--all", "--contract", "--signature", query, callbacks))["functions"]
assert row["name"] == "dispatch" and row["typeParameters"] == ["T"] and row["effects"] == ["stdout"]
assert b"combine: fn(u64,u64)->u64" in output("--markdown", "--all", "--signature", query, callbacks)
apply = Path("tests/callbacks/apply.oil")
changed = Path(temp) / "callback-return.oil"
changed.write_text(apply.read_text().replace("increment(x: u64) -> u64 { wrap_add(x, 1) }",
                                            "increment(x: u64) -> u8 { wrap_add(x, 1) & 255 }"))
subprocess.run([compiler, "check", changed], check=True, capture_output=True, timeout=15)
report = json.loads(output("--all", "--diff", "--impact", apply, changed, status=1))
assert report["changes"][0]["reasons"] == ["return_type"]
caller, = report["impact"]["callers"]
assert caller["name"] == "main" and caller["site"]["name"] == "increment"
assert caller["distance"] == 1 and caller["site"]["location"]["byte"] == apply.read_bytes().index(b"increment")


def check_client(label, files, *, stdout=None, error=None, strict=True, detail=False):
    """Check the same sources with each host seed. Build and run only after success."""
    hosts = [([], compiler)]
    if emulator:
        hosts.append(([emulator], other_compiler))
    flags = ["--must-use"] + (["--strict-borrows"] if strict else [])
    diagnostics = []
    for prefix, seed in hosts:
        command = [*prefix, seed]
        checked = subprocess.run([*command, "check", "--json", "--detail" if detail else "--all", *flags, *files],
                                 capture_output=True, timeout=15)
        assert checked.returncode == (2 if error else 0) and not checked.stderr, (label, seed, checked.stdout)
        report = json.loads(checked.stdout)
        if error:
            diagnostic, = report["diagnostics"]
            assert not report["ok"] and (diagnostic["file"], diagnostic["message"]) == error, diagnostic
            diagnostics.append(diagnostic)
        else:
            assert report["ok"] and not report["diagnostics"]
            exe = Path(temp, f"{label}-{Path(seed).name}")
            subprocess.run([*command, "build", *flags, *files, "-o", exe], check=True, timeout=15)
            assert subprocess.check_output([*prefix, exe], timeout=15) == stdout, (label, seed)
    if error:
        assert diagnostics[0] == diagnostics[-1]
        return diagnostics[0]


# Read through all three optional successes. The inner name belongs to
# the return type, and a change to it reaches both callers of the old API.
optional = [arrays[0], arrays[1].with_name("optional.oil")]
query = ["--all", "--signature", "result<option<u64>, u64>, u64 -> result<option<bool>, u64>"]
assert not json.loads(output(*optional))["matched"]
row, = json.loads(output("--contract", *query, *optional))["functions"]
assert row == {"name": "above", "parameterTypes": ["result<option<u64>,u64>", "u64"],
               "returns": "result<option<bool>,u64>", "exported": False, "effects": []}
assert b"fn above(input: result<option<u64>,u64>, limit: u64) -> result<option<bool>,u64>" in output(
    "--markdown", *query, *optional)
check_client("array-optional", optional, stdout=b"missing\nhigh\nnormal\n18446744073709551615\n")
# Supply width explicitly since the edited source lives outside the
# original module directory. Change the implementation along with its type.
revised = Path(temp) / "optional.oil"
revised.write_text(optional[1].read_text().replace("use width;", "").replace(
    "-> result<option<bool>", "-> result<option<bytes>").replace(
    "some(value > limit)", 'some(if value > limit { "high" } else { "normal" })'))
issue = check_client("array-text", [optional[0], revised], error=(str(revised), "binding type mismatch"))
call = b"above(sample, 40)"
assert issue["byte"] == revised.read_bytes().index(call) + len(call)
report = json.loads(output("--all", "--diff", "--impact", "--before-files", "2",
                           *optional, optional[0], revised, status=1))
change, = report["changes"]
assert change["breaking"] and change["reasons"] == ["return_type"]
assert change["before"]["name"] == "above" and change["after"]["returns"] == "result<option<bytes>,u64>"
assert [(c["name"], c["site"]["name"], c["distance"]) for c in report["impact"]["callers"]] == [
    ("show", "above", 1), ("main", "show", 2)]


def check_lookup_clients():
    api, client, status = [Path("tools/odoc/examples/lookup", name + ".oil")
                           for name in ("api", "client", "status")]
    source = api.read_text()
    previous = [api, client]
    expected = b"42\n0\n18446744073709551615\n"
    check_client("lookup", previous, stdout=expected)
    check_client("lookup-status", [api, status], stdout=b"valid\n")
    public = output("--contract", *previous)
    assert [f["name"] for f in json.loads(public)["functions"]] == ["display"]
    shared = json.loads(output("--all", "--contract", *previous))
    assert [f["name"] for f in shared["functions"]] == ["display", "lookup", "main", "value_or"]
    optional = "result<option<u64>,u64>"
    assert shared["functions"][1]["returns"] == optional
    assert shared["functions"][3]["parameterTypes"] == [optional, "u64"]

    def position(loc, path, marker, start=0):
        data = path.read_bytes()
        byte = data.index(marker)
        assert (loc["byte"], loc["combinedByte"]) == (byte, start + byte), loc
        assert loc["line"] == 1 + data.count(b"\n", 0, byte)
        assert loc["column"] == byte - data.rfind(b"\n", 0, byte)

    def edit(label, text, changes, *, mismatch=None, error=None):
        assert text != source, label
        revised = Path(temp, f"lookup-{label}.oil")
        revised.write_text(text)
        current = [revised, client]
        # This second client only tests the outer result. It runs even
        # when the nested call in read can no longer pass the success type.
        check_client(f"status-{label}", [revised, status], stdout=b"valid\n")
        start = len(revised.read_bytes()) + 1
        if mismatch:
            error = ("check", "result argument mismatch", b"value_or(")
            detail = check_client(label, current, detail=True, error=(str(client), "argument type mismatch"))
            assert (detail["code"], detail["callee"], detail["parameter"], detail["argumentIndex"]) == (
                "call.type", "value_or", "input", 0)
            assert (detail["expectedType"], detail["actualType"]) == mismatch, detail
            position(detail, client, b"lookup(key)", start)
            assert detail["endByte"] == detail["byte"] + len(b"lookup(key)")
            assert detail["declaration"]["file"] == str(revised)
            position(detail["declaration"], revised, b"input:")
        if error:
            code, message, marker = error
            issue = check_client(label, current, error=(str(client), message))
            assert issue["code"] == code, issue
            position(issue, client, marker, start)
        else:
            check_client(f"lookup-{label}", current, stdout=expected)

        args = ["--diff", "--impact", "--before-files", "2", *previous, *current]
        assert output("--contract", *current) == public
        exports = json.loads(output(*args))
        assert not exports["changes"] and not exports["impact"]["callers"]
        report = json.loads(output("--all", *args, status=int(bool(changes))))
        assert report["compatible"] == (not changes) and report["breakingCount"] == len(changes)
        assert [(c["before"]["name"], c["reasons"]) for c in report["changes"]] == changes
        if label == "stdout":
            assert report["changes"][0]["addedEffects"] == ["stdout"]
        callers = report["impact"]["callers"]
        if changes:
            # read is private. When both nested calls change, the earlier
            # declaration (lookup) wins the tie despite appearing second.
            assert [(c["name"], c["site"]["name"], c["distance"], c["exported"]) for c in callers] == [
                ("display", "read", 2, True), ("main", "display", 3, False)]
            root = changes[0][0]
            for caller in callers:
                site = caller["changeSite"]
                assert caller["changeIndex"] == 0 and site["name"] == root
                assert site["location"]["file"] == 1
                position(site["location"], client, root.encode() + b"(", len(api.read_bytes()) + 1)
                assert site["location"]["endByte"] == site["location"]["byte"] + len(root)
            assert f"final reference `{root}` at source 2".encode() in output("--all", "--markdown", *args, status=1)
        else:
            assert not callers
        direct = json.loads(output("--all", "--diff", "--impact", "--before-files", "2",
                                   api, status, revised, status, status=int(bool(changes))))
        assert [(c["name"], c["site"]["name"], c["distance"]) for c in direct["impact"]["callers"]] == (
            [("main", "lookup", 1)] if changes and changes[0][0] == "lookup" else [])

    returns = ("lookup", ["return_type"])
    accepts = ("value_or", ["parameter_type"])
    edit("trivia", source.replace("option<u64>", "option< // payload\n u64 >"), [])
    edit("short", source.replace("-> result<u64, u64>", "-> result"), [])
    edit("flag", source.replace("option<u64>", "option<bool>", 1).replace("some(0)", "some(false)"),
         [returns], mismatch=(optional, "result<option<bool>,u64>"))
    edit("required", source.replace("option<u64>", "u64", 1).replace("ok(none)", "ok(42)")
         .replace("ok(some(0))", "ok(0)"), [returns], mismatch=(optional, "result"))
    text = source.replace("input: result<option<u64>", "input: result<option<bytes>").replace(
        "some(n) { n }", "some(n) { len(n) }")
    edit("text", text, [accepts], mismatch=("result<option<bytes>,u64>", optional))
    edit("both", text.replace("option<u64>", "option<bytes>").replace("some(0)", 'some("")'), [returns, accepts])
    edit("scalar", source.replace("input: result<option<u64>", "input: result<u64").replace(
        "match item { some(n) { n } none { fallback } }", "item"), [accepts], mismatch=("result", optional))
    boolean_error = source.replace("-> result<u64, u64>", "-> result<u64, bool>").replace(
        "{ err(code) }", "{ err(true) }")
    edit("error", boolean_error, [("value_or", ["return_type"])],
         error=("check", "try error type mismatch", b"try value_or"))
    edit("private", source.replace("fn value_or", "private fn value_or"), [("value_or", ["removed"])],
         error=("name", "unknown function", b"value_or("))
    edit("stdout", source.replace("option<u64>, u64> {", "option<u64>, u64> needs { stdout } {"),
         [("lookup", ["effect_added"])], error=("effect", "missing effect", b"lookup(key)"))

    # These declarations fail before a compatibility report. The two
    # tools point to different tokens for an invalid export.
    bad_pair = ("unsupported_option_payload", "invalid result payload type")
    for label, old, new, errors, doc_at, check_at in [
        ("bad-error", "option<u64>, u64", "option<u64>, bool", bad_pair, b"option<u64>, bool", b"option<u64>, bool"),
        ("reversed", "option<u64>, u64", "u64, option<u64>", bad_pair, b"option<u64>>", b"option<u64>>"),
        ("export", "fn lookup", "export fn lookup", ("unsupported_result_export", "export requires scalar return"),
         b"result<option", b"{"),
        ("export-input", "fn value_or", "export fn value_or",
         ("unsupported_result_export", "export requires scalar parameters"), b"result<option<u64>, u64>,", b", fallback:"),
    ]:
        revised = Path(temp, f"lookup-{label}.oil")
        revised.write_text(source.replace(old, new, 1))
        issue = check_client(label, [revised, client], error=(str(revised), errors[1]))
        assert issue["code"] == "check", issue
        position(issue, revised, check_at)
        report = json.loads(output("--all", "--diff", "--impact", "--before-files", "2",
                                   *previous, revised, client, status=2))
        assert report["schema"] == "oil.index.v1" and not report["ok"] and "changes" not in report
        assert (report["error"]["code"], report["error"]["file"]) == (errors[0], str(revised))
        position(report["error"], revised, doc_at, sum(len(p.read_bytes()) + 1 for p in previous))
    print("Compared ten optional result API edits with two unchanged clients and rejected four invalid declarations")


check_lookup_clients()


# Hold the two clients fixed across revisions. Only one of their private
# readers passes width as a callback, inside a nested call.
api, client, independent = [Path("tools/odoc/examples/readings", name + ".oil")
                            for name in ("api", "client", "other")]
previous = [api, client, independent]
expected_stdout = b"42\n42\n1\n42\n"
check_client("previous", previous, stdout=expected_stdout)
public = json.loads(output("--contract", *previous))
assert [f["name"] for f in public["functions"]] == ["ceiling", "first", "second"]
assert public["functions"][0]["returns"] == "u64[0..=LIMIT]" and "records" not in public
assert public["constants"] == [{"name": "BASE", "type": "u64", "value": "41"},
                               {"name": "LIMIT", "type": "u64[BASE..=255]", "value": "BASE+1"}]
shared = json.loads(output("--all", "--contract", *previous))
assert "read" not in [f["name"] for f in shared["functions"]]
reading, = shared["records"]
assert reading["typeParameters"] == ["A", "B"]
assert [f["type"] for f in reading["fields"]] == ["option<A>", "u8[1..=LIMIT]", "option<B>"]

# Distinguish a proposed public record from a native export. The field
# alone must pull both constants into this draft's default contract.
draft = Path(temp, "draft.oil")
draft.write_text(api.read_text().replace("export fn ceiling", "fn ceiling") +
                 "export fn consume(row: Reading<bool, bytes>) -> u64 { row.count }\n")
contract = json.loads(output("--contract", draft))
assert contract["records"] == [reading] and contract["constants"] == public["constants"]
assert contract["functions"][0]["parameterTypes"] == ["Reading<bool,bytes>"]
check_client("draft", [draft, client, independent], error=(str(draft), "export requires scalar parameters"))
reordered = Path(temp, "draft-reordered.oil")
reordered.write_text(draft.read_text().replace("<A, B>", "<B, A>"))
report = json.loads(output("--diff", "--impact", draft, reordered, status=1))
change, = report["changes"]
assert change["reasons"] == ["type_parameter_name", "field_type"]
assert [c["name"] for c in report["impact"]["callers"]] == ["consume"]

# A second, direct caller proves that each changed API still builds.
direct = Path(temp, "direct.oil")
direct.write_text("fn main() -> unit needs { stdout } { print(width(packed_slice(0, 42))); "
                  "show_total(packed_slice(0, 21), packed_slice(21, 21)) }\n")
check_client("previous-direct", [api, direct], stdout=b"42\n42\n")
for label, before, after, reasons, rejection in [
    ("rename", "<A", "<Item", ["type_parameter_name"], None),
    ("reorder", "<A, B>", "<B, A>", ["type_parameter_name", "field_type"], "binding type mismatch"),
    ("equivalent", "-> u8", "-> u64[0..=255]", [], None),
    ("lower", "= 41", "= 40", ["constant_value"], "field outside declared range"),
    ("raise", "= 41", "= 42", ["constant_value"], None),
    ("callback", "width(data:", "width(borrow data:", ["borrow_added", "callback_target_lost"],
     "callback type mismatch"),
    ("alias", "show_total(left:", "show_total(borrow left:", ["borrow_added", "borrow_alias_restricted"],
     "cannot pass borrowed source to mutable parameter"),
]:
    replacement = Path(temp, label + "-api.oil")
    replacement.write_text(api.read_text().replace(before, after))
    current = [replacement, client, independent]
    if rejection:
        check_client(label + "-direct", [replacement, direct], stdout=b"42\n42\n")
        diagnostic = check_client(label, current, error=(str(client), rejection))
    else:
        check_client(label, current, stdout=b"42\n43\n1\n42\n" if label == "raise" else expected_stdout)
    breaking = label in ("reorder", "lower", "raise", "callback", "alias")
    args = ["--diff", "--impact", "--before-files", "3", *previous, *current]
    report = json.loads(output("--all", *args, status=int(breaking)))
    assert report["compatible"] == (not breaking) and report["breakingCount"] == int(breaking)
    assert [c["reasons"] for c in report["changes"]] == ([reasons] if reasons else [])
    callers = report["impact"]["callers"]
    assert all(c["changeIndex"] == 0 and c["name"] != "second" for c in callers)
    if label in ("lower", "raise"):
        exports = json.loads(output(*args, status=1))
        assert [c["reasons"] for c in exports["changes"]] == [["constant_value"]]
        assert [(c["name"], c["distance"]) for c in exports["impact"]["callers"]] == [
            ("LIMIT", 1), ("ceiling", 2), ("first", 4)]
        assert [(c["name"], c["distance"]) for c in callers if c["name"] in ("Reading", "main")] == [
            ("Reading", 2), ("main", 3)]
    else:
        assert not json.loads(output(*args))["changes"]
    if label in ("callback", "alias"):
        # A consumer can navigate to the compiler's failing token in the
        # unedited client even when the old and new API byte counts differ.
        assert [(c["name"], c["distance"]) for c in callers] == (
            [("first", 2), ("main", 3)] if label == "callback" else [("main", 1)])
        for caller in callers:
            site = caller.get("changeSite", caller["site"])
            loc = site["location"]
            assert report["files"][loc["file"]]["path"] == diagnostic["file"]
            assert all(loc[k] == diagnostic[k] for k in ("byte", "line", "column"))
            assert loc["combinedByte"] == report["files"][loc["file"]]["start"] + loc["byte"]
            assert loc["combinedByte"] != diagnostic["combinedByte"]
            assert client.read_bytes()[loc["byte"]:loc["endByte"]].decode() == site["name"]
        if label == "callback":
            assert callers[0]["site"]["name"] == "read"
            md = output("--markdown", "--all", *args, status=1)
            assert b"final reference `width` at source 2" in md and b"`callback_target_lost`" in md
        else:
            check_client("ordinary-alias", current, stdout=expected_stdout, strict=False)
print("Compared seven API edits with unchanged clients, including callback and strict alias rejections")

total = 0
bundles = [["oil.oil"], project, [widths], [temperature], [samples], [entries], protocol, [options], [attempt], [callbacks],
           arrays, ["tests/native-arrays/window.oil"],
           ["lib/ascii.oil", "lib/parse.oil", "lib/hex.oil", "smoke.oil"],
           ["tests/typed/pass/borrow.oil"], ["tests/typed/pass/decoder.oil"]]
for bundle in bundles:
    api = json.loads(output("--all", *bundle))
    oracle = subprocess.check_output([compiler, "check", "--json", *bundle], timeout=15)
    assert json.loads(oracle)["count"] == len(api["functions"])
    # Cross-check a positional type query against independently filtered
    # signatures without using the query path to derive expected results.
    actual = json.loads(output("--all", "--signature", "u64,...->bool", *bundle))
    assert actual["functions"] == [f for f in api["functions"] if f["returns"] == "bool"
                                   and f["parameters"] and f["parameters"][0]["type"] == "u64"]
    contract = json.loads(output("--contract", "--all", *bundle))
    expected = []
    for f in sorted(api["functions"], key=lambda f: f["name"]):
        row = {"name": f["name"], "exported": f["exported"],
               "parameterTypes": [("borrow " if p.get("borrowed") else "") + p["type"]
                                  for p in f["parameters"]],
               "returns": f["returns"], "effects": sorted(f["effects"])}
        if "typeParameters" in f:
            row["typeParameters"] = [p["name"] for p in f["typeParameters"]]
        expected.append(row)
    assert contract["functions"] == expected
    raw = b"\n".join(Path(p).read_bytes() for p in bundle)
    for f in api["functions"]:
        a, b = f["spans"]["returns"]
        assert "".join(raw[a:b].decode().split()) == f["returns"]
        assert raw[f["bodyStart"]] == ord("{") and raw[f["end"] - 1] == ord("}")
        if f["doc"] is not None:
            assert raw[f["docStart"]:f["docEnd"]].startswith(b"//")
    md = output("--all", "--markdown", *bundle)
    assert md.count(b"\n```oil\n") == api["matched"]
    total += api["matched"]
print(f"Checked {total} declarations across {len(bundles)} programs, API releases, constants, records, enums, "
      "signed ranges, typed results, options, callbacks and native arrays")
