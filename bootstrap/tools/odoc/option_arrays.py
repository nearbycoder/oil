"""Compare option array selectors, type spans and release reports across CPUs."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

tool, emulator, other = sys.argv[1:]


def output(*args, data=b"", status=0):
    def run(*prefix):
        p = subprocess.run([*prefix, "--all", *args], input=data, capture_output=True, timeout=15)
        assert p.returncode == status and not p.stderr, (args, p.returncode, p.stdout[:500], p.stderr)
        return p.stdout

    result = run(tool)
    if emulator:
        assert result == run(emulator, other), args
    return result


def fixture(item):
    array = f"[option<{item}>;N]"
    pair = f"result<{array},u64>"
    result = f"result<[option<{item}>;(N+0)],u64>"
    pattern = f"{pair}, {array}, fn(u64) -> u64 -> {result}"
    source = (f"fn patch(input:{pair},fallback:{array},f:fn(u64)->u64)->{result} needs{{stdout,args}}{{"
              f"let copy:{pair}=input;let row=try copy;print(0);array_set(row,f(argc()),fallback[0])}}").encode()
    expanded = f"[ option < // payload\n {item} > ; N ]".encode()
    spaced = source.replace(array.encode(), expanded).replace(b"(N+0)", b"(N // width\n + 0)")
    return source, spaced, array, pair, result, expanded, pattern


for item in ("u64", "bool", "bytes"):
    source, spaced, array, pair, result, expanded, pattern = fixture(item)
    flags = ["--signature", pattern.replace("option<", "option < ").replace(";", " ; ")]
    row, = json.loads(output(*flags, "--effect", "stdout", data=spaced))["functions"]
    assert [p["type"] for p in row["parameters"]] == [pair, array, "fn(u64)->u64"]
    assert row["returns"] == result and row["effects"] == ["stdout", "args"]
    spans = row["spans"]
    assert [spaced[slice(*s)] for s in spans["parameterTypes"]] == [
        b"result<" + expanded + b",u64>", expanded, b"fn(u64)->u64"]
    assert spaced[slice(*spans["returns"])] == result.encode().replace(b"(N+0)", b"(N // width\n + 0)")
    assert json.loads(output("--search", pair, data=spaced))["functions"] == [row]
    assert json.loads(output("--signature", f"*,{array},...->{result}", data=spaced))["matched"] == 1
    assert json.loads(output("--signature", pattern.replace(";N]", ";2]"), data=source))["matched"] == 0
    assert f"input: {pair}, fallback: {array}, f: fn(u64)->u64) -> {result}".encode() in output(
        "--markdown", *flags, data=spaced)
    contract = output("--contract", *flags, data=spaced)
    assert contract == output("--contract", data=source)
    assert json.loads(contract)["functions"] == [{
        "name": "patch", "exported": False, "parameterTypes": [pair, array, "fn(u64)->u64"],
        "returns": result, "effects": ["args", "stdout"]}]

for ty in ("[option<T>;2]", "[option<slice>;1]", "[option<option<bool>>;1]", "[option<bool>=;1]",
           "[option<*>;2]", "[option<bytes>;*]", "[option<bool>;N+]", "[option<u64>;0]",
           "[option<bool>;18446744073709551616]", "[option<bytes>;5]", "option<[option<u64>;2]>",
           "result<[option<bool>;4],u64>", "result<[option<bool>;1],bool>",
           "result<[option<bool>;1],option<u64>>", "result<u64,[option<u64>;1]>"):
    error = json.loads(output("--signature", "->" + ty, status=2))["error"]
    assert error["code"] == "invalid_signature", (ty, error)
wide = b"fn f(a:[option<bool>;04])->result<[option<bool>;8-5],u64>{err(0)}"
pattern = "[option<bool>;04]->result<[option<bool>;8-5],u64>"
assert json.loads(output("--signature", pattern, data=wide))["matched"] == 1

# The release comparison uses the old namespace and crosses private
# helpers. The same spelling in another file must stay off that path.
with tempfile.TemporaryDirectory() as tmp:
    old, new, client = [Path(tmp, n + ".oil") for n in ("old", "new", "client")]
    source, spaced = fixture("bytes")[:2]
    callers = b"""
fn identity(n:u64)->u64{n}
private fn use_row()->result<[option<bytes>;N],u64> needs{stdout,args}{
    patch(ok([none,none]),[none,none],identity)
}
fn caller()->result<[option<bytes>;N],u64> needs{stdout,args}{use_row()}"""
    old.write_bytes(source + callers)
    client.write_bytes(b"private fn use_row()->unit{}fn other()->unit{use_row()}")
    args = ("--diff", "--impact", "--before-files", "2", old, client, new, client)
    new.write_bytes(spaced + callers)
    assert not json.loads(output(*args))["changes"]
    assert b"use_row" not in output("--contract", old, client)
    for before, after, reason in [(b"option<bytes>", b"option<bool>", "parameter_type"),
                                  (b";N]", b";2]", "parameter_type"),
                                  (b"option<bytes>;(N", b"option<u64>;(N", "return_type"),
                                  (b"(N+0)", b"N", "return_type"),
                                  (b"stdout,args", b"stdout,args,fs", "effect_added")]:
        new.write_bytes(old.read_bytes().replace(before, after, 1))
        report = json.loads(output(*args, status=1))
        change, = report["changes"]
        assert change["breaking"] and change["reasons"] == [reason]
        caller, = report["impact"]["callers"]
        assert (caller["name"], caller["distance"], caller["changeSite"]["name"]) == ("caller", 2, "patch")

    width, slots = [Path("tools/oindex/examples/arrays", n + ".oil") for n in ("width", "slots")]
    new.write_bytes(width.read_bytes().replace(b" + 1", b" + 2"))
    report = json.loads(output("--diff", "--impact", "--before-files", "2", width, slots, new, slots, status=1))
    assert report["changes"][0]["reasons"] == ["constant_value"]
    callers = report["impact"]["callers"]
    assert [(c["name"], c["distance"]) for c in callers] == [
        ("receive", 1), ("relay", 1), ("update", 1), ("main", 2)]
    for c in callers:
        loc = c.get("changeSite", c["site"])["location"]
        assert loc["file"] == 1 and slots.read_bytes()[loc["byte"]:loc["endByte"]] == b"WIDTH"

print("Verified option array spans, selectors, contracts and breaking changes")
