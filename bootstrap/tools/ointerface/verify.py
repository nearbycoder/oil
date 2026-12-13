"""Exercise the freestanding command on independent programs and edited pins."""
import json
from pathlib import Path
import subprocess
import sys

tmp, seeds, host, other, emulator, lang2 = sys.argv[1:]
work, seeds = Path(tmp), Path(seeds)
demo = Path(__file__).parent / "example"
core, pin = demo / "core.oil", demo / "core.oi"
package, client = "transit.core", "transit.cli"
runners = {host: []}
if emulator:
    runners[other] = [emulator]
flags = ["--must-use", "--strict-borrows"]


def execute(argv, status=0):
    p = subprocess.run(argv, input=b"", capture_output=True, timeout=30)
    assert p.returncode == status, (argv, p.returncode, p.stdout[:600], p.stderr[:600])
    return p.stdout, p.stderr


def tool(*args, error=None, status=0):
    replies = [execute(run + [work / cpu, *args], status) for cpu, run in runners.items()]
    assert replies[0] == replies[-1], args
    out, err = replies[0]
    if error:
        assert not out and error.encode() in err, (args, out[:300], err)
        return err
    assert not err, (args, err)
    return out


def source(name, data):
    path = work / name
    path.write_text(data)
    return path


def pair(name, api, saved, consumer):
    paths = []
    for side in ("provider", "consumer"):
        out = tool("lower", side, package, api, saved, client, consumer)
        dest = work / f"{name}-{side}.oil"
        dest.write_bytes(out)
        paths.append(dest)
    return paths


def program(name, paths, expected, flags=flags):
    images = {}
    for cpu, prefix in runners.items():
        compiler = prefix + [seeds / f"oil-{cpu}"]
        report, err = execute(compiler + ["check", "--json", "--all", *flags, *paths])
        assert not err and json.loads(report)["ok"]
        for target in (host, other):
            exe = work / f"{name}-{cpu}-{target}"
            assert execute(compiler + ["build", *flags, *paths, "-o", exe, "--target", target]) == (b"", b"")
            image = exe.read_bytes()
            assert images.setdefault(target, image) == image, (name, target)
            if target in runners:
                assert execute(runners[target] + [exe]) == (expected, b""), (target, name)
    print(f"{name} ran on {', '.join(runners)}, stdout {expected!r}")


def emitted(api, saved):
    out = tool("emit", package, api)
    assert out == saved.read_bytes() and out.endswith(b"\n")
    doc = json.loads(out)
    assert doc["schema"] == "oil.interface.v1" and doc["wordBytes"] == 8 and doc["package"] == package
    rows = doc["declarations"]
    assert [r["id"] for r in rows] == sorted(set(r["id"] for r in rows))
    assert all(r["id"].startswith(package + "::") for r in rows)
    report = json.loads(tool("check", package, api, saved))
    assert report == {"schema": "oil.interface.check.v1", "package": package,
                      "ok": True, "declarations": len(rows)}
    return {row["id"].split("::")[1]: row for row in rows}


consumers = [demo / "display.oil", demo / "status.oil"]
rows = emitted(core, pin)
assert set(rows) == {"Route", "make_route", "route_speed", "show_route"}
assert rows["Route"]["words"] == 3
assert rows["Route"]["fields"][1] == {"name": "limit", "type": "option<T>", "words": 2, "offset": 1}
assert rows["route_speed"]["parameters"] == ["transit.core::Route<u64>", "u64"]
assert rows["show_route"]["effects"] == ["stdout"]
providers = []
for consumer, answer in zip(consumers, [b"42\n0\n", b"unset\n8\n"]):
    paths = pair(consumer.stem, core, pin, consumer)
    providers.append(paths[0].read_bytes())
    for path, owner in zip(paths, (package, client)):
        data = path.read_text()
        for private in ("State", "adjust"):
            assert "OiP" + owner.encode().hex() + "_" + private in data
    assert "OiP" + package.encode().hex() + "_route_speed" in paths[1].read_text()
    program(consumer.stem, paths, answer)
assert providers[0] == providers[1]

# A pin represents the public contract. Body edits and private layout
# changes are allowed, including private names that coincide across files.
raw = core.read_text()
compatible = source("body.oil", raw.replace("State", "Internal")
                    .replace("state.value, 1", "state.value, 2")
                    .replace("limit: limit", "limit: // note\n limit")
                    .replace("index", "position"))
assert tool("emit", package, compatible) == pin.read_bytes()
program("body", pair("body", compatible, pin, consumers[0]), b"43\n0\n")


def mismatch(pkg, api, saved, current_id=None):
    expected = saved.read_bytes()
    actual = tool("emit", pkg, api)
    first = next((i for i, pair in enumerate(zip(expected, actual)) if pair[0] != pair[1]),
                 min(len(actual), len(expected)))
    report = json.loads(tool("check", pkg, api, saved, status=1))
    assert not report["ok"] and report["code"] == "interface_mismatch"
    assert report["byte"] == first and report["package"] == pkg
    if current_id:
        assert report["currentId"] == f"{pkg}::{current_id}", report
    # The selected side makes no difference. Neither command may expose
    # even a prefix of lowered source to a later compiler invocation.
    for consumer in consumers:
        for side in ("provider", "consumer"):
            tool("lower", side, pkg, api, saved, client, consumer,
                 status=1, error=f"interface_mismatch byte {first}")


for old, new, name in [
    ("id: u64, limit: option<T>", "limit: option<T>, id: u64", "Route"),
    ("limit: option<T>", "limit: T", "Route"),
    ("index: u64", "index: u32", "route_speed"),
    ("-> Route<u64>", "-> Route<bool>", "make_route"),
    ("needs { stdout }", "needs { clock, stdout }", "show_route"),
    ("needs { stdout }", "", "show_route"),
    ("// ovis export show_route\n", "", None),
]:
    changed = source("changed.oil", raw.replace(old, new))
    mismatch(package, changed, pin, name)

# Concrete payloads may differ in width. Keep the template and its empty
# variants distinct from a zero-sized or single-word specialization.
readings = demo.parent.parent / "oindex" / "examples" / "readings"
api = readings / "library.oil"
saved = work / "readings.oi"
saved.write_bytes(tool("emit", package, api))
surface = emitted(api, saved)
reading = surface["Reading"]
assert reading["typeParameters"] == ["Data", "Problem"] and reading["words"] is None
assert reading["variants"] == [
    {"name": "Missing", "type": None, "tag": 0, "words": 0},
    {"name": "Found", "type": "Data", "tag": 1, "words": None},
    {"name": "Fault", "type": "Problem", "tag": 2, "words": None},
    {"name": "Closed", "type": None, "tag": 3, "words": 0}]
assert surface["summarize"]["parameters"] == ["transit.core::Reading<transit.core::Stop,bytes>"]
report = pair("readings", api, saved, readings / "main.oil")
provider, consumer = [p.read_text() for p in report]
pfx, cfx = ["OiP" + n.encode().hex() + "_" for n in (package, client)]
assert pfx + "Reading<" + pfx + "Stop, bytes>::Found(s)" in provider
assert 'format(100, 32, f"{{West}} {try ' + pfx + 'passengers(s.count)}")' in provider
assert 'format(100, 32, f"next {' + cfx + 'format(on_exit)}",)' in consumer
assert "on_exit " + pfx + "finish(on_exit);" in consumer
program("readings", report, "{West} 42\nabsent\nnext 42\nλ ready\ndone 42\n".encode(), ["--checked"])
for old, new in [("Data, Problem", "Problem, Data"), (", Closed }", ", Closed(u64) }")]:
    mismatch(package, source("changed-enum.oil", api.read_text().replace(old, new)), saved, "Reading")
fixed = source("fixed.oil", """// ovis export Tag
// ovis export Row
// ovis export Item
// ovis export probe
enum Tag{Cold,Hot}
record Row(a:[u64;6]);
enum Item<T>{Value(T),Missing,Fixed(Row)}
fn probe(x:Item<slice>)->result<Item<Row>,Item<bytes>>{}
""")
fixed_pin = work / "fixed.oi"
fixed_pin.write_bytes(tool("emit", package, fixed))
layouts = emitted(fixed, fixed_pin)
assert layouts["Tag"]["words"] == 2 and [v["words"] for v in layouts["Tag"]["variants"]] == [0, 0]
assert layouts["Item"]["variants"][2]["words"] == 6
assert layouts["probe"]["returns"] == "result<transit.core::Item<transit.core::Row>,transit.core::Item<bytes>>"

# Both programs use labels. The reordered layout builds after an explicit
# pin update even though the old contract correctly blocked both builds.
swapped = source("swapped.oil", raw.replace("id: u64, limit: option<T>", "limit: option<T>, id: u64"))
updated = work / "swapped.oi"
updated.write_bytes(tool("emit", package, swapped))
for consumer, answer in zip(consumers, [b"42\n0\n", b"unset\n8\n"]):
    name = "swapped-" + consumer.stem
    program(name, pair(name, swapped, updated, consumer), answer)

mismatch("transit.copy", core, pin)
for bad in (b"", b"{}", pin.read_bytes()[:-1], pin.read_bytes() + b"\x00",
            pin.read_bytes().replace(b".v1", b".v2"), pin.read_bytes().replace(b'"words":3', b'"words":4')):
    path = work / "stale.oi"
    path.write_bytes(bad)
    mismatch(package, core, path)

# A changed body without a declared effect still requires the real checker.
# This demonstrates the distinction between contract and implementation.
missing = source("missing.oil", raw.replace("print(route.id)", "print(arg(route.id))"))
changed = pair("missing", missing, pin, consumers[0])
for cpu, run in runners.items():
    compiler = run + [seeds / f"oil-{cpu}"]
    diag, _ = execute(compiler + ["check", "--json", "--all", *flags, *changed], 2)
    error = json.loads(diag)["diagnostics"][0]
    assert error["code"] == "effect" and error["byte"] == changed[0].read_bytes().index(b"arg("), diag
    exe = work / f"invalid-{cpu}"
    execute(compiler + ["build", *flags, *changed, "-o", exe], 2)
    assert not exe.exists()

# Unqualified private references and attempts to spell a mangled name by
# hand both fail before either source is emitted. A declaration in the
# consumer cannot make an unresolved provider type valid.
for text, reason in [
    ("fn main()->unit{ let bad = State(value:1); }", "private_reference"),
    ("fn main()->unit{ let bad = adjust(1); }", "private_reference"),
    ("fn main()->unit{ removed_function(1) }", "unresolved_reference"),
    ("fn use_it(s:State)->unit{} fn main()->unit{}", "private_reference"),
    ("fn main()->unit{ let bad = OiP7472616e7369742e636f7265_State(1); }", "reserved_prefix"),
    ("record Route(x:u64); fn main()->unit{}", "duplicate_declaration"),
    ("fn main()->unit{", "unclosed_body"),
]:
    bad = source("private.oil", text)
    for side in ("provider", "consumer"):
        err = tool("lower", side, package, core, pin, client, bad, status=2, error=reason)
        assert err.startswith(b"transit.cli:1:")
        if reason == "private_reference":
            site = text.index("State" if "State" in text else "adjust")
            assert err.endswith(f"byte {site}\n".encode())
hole = source("provider-hole.oil", "// ovis export f\nfn f(a:Unbound)->unit{}")
client_type = source("reverse.oil", "record Unbound(x:u64); fn main()->unit{}")
tool("lower", "provider", package, hole, pin, client, client_type, status=2, error="unresolved_type")

# Check visibility closure, structural diagnostics and logical word limits.
for text, reason in [
    ("// ovis export Missing\nfn f()->unit{}", "unknown_export"),
    ("// ovis export f\nprivate fn f()->unit{}", "private_export"),
    ("// ovis export f\n// ovis export f\nfn f()->unit{}", "duplicate_export"),
    ("fn f()->unit{} // ovis export f", "misplaced_export"),
    ("use extra; fn f()->unit{}", "unsupported_import"),
    ("fn f()->unit needs { stdout, stdout }{}", "duplicate_effect"),
    ("fn f()->unit needs { unknown }{}", "unknown_effect"),
    ("// ovis export f\nrecord Hidden(x:u64);fn f(x:Hidden)->unit{}", "private_signature"),
    ("// ovis export f\nrecord Hidden(x:u64);fn f()->result<u64,Hidden>{}", "private_signature"),
    ("// ovis export f\nconst SIZE:u64=1;fn f(x:[u64;SIZE])->unit{}", "private_signature"),
    ("// ovis export SIZE\nconst N:u64=1;const SIZE:u64=N+1;", "private_signature"),
    ("// ovis export Tag\nrecord Hidden(x:u64);enum Tag{X(Hidden)}", "private_signature"),
    ("// ovis export Tag\n// ovis export read\nrecord Hidden(x:u64);"
     "enum Tag<T>{X(T),Empty}fn read(x:Tag<Hidden>)->unit{}", "private_signature"),
    ("record Row(a:[u64;7]);enum Tag<T>{X(T)}fn f()->result<Tag<Row>,u64>{}", "result_payload_limit"),
    ("record R(x:R);", "recursive record layout byte 9"),
    ("record R(x:[option<R>;2]);", "recursive record layout byte 9"),
    ("record R(a:[u64;8],b:[u64;8],c:u64);", "record_word_limit"),
    ("record R(a:[u64;8],b:[u64;8]);fn f()->result<R,u64>{}", "result_payload_limit"),
    ("record R(a:[option<u64>;5]);", "array_field_width"),
    ("record R(a:[u64;0]);", "array_field_width"),
    ("record R(a:option<u64>,b:option<u64>,c:option<u64>,d:option<u64>,e:u64);", "record_word_limit"),
    ("record R(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64,i:u64);", "field_limit"),
    ("record R<T>(a:T);fn f()->result<R<slice>,u64>{}", "invalid_type_argument"),
    ("record R<T>(a:T);fn f<T>(x:T)->result<u64,R<T>>{}", "invalid_type_argument"),
    ("record R<T>(a:T);fn f()->result<R,u64>{}", "type_argument_count"),
    ("fn f()->unit{\x00}", "nul"),
]:
    tool("emit", package, source("invalid.oil", text), status=2, error=reason)
for bad in ("", "1a", ".test", "a.", "a..b", "bad::package", 'a"b', "a" * 65):
    tool("emit", bad, core, status=2, error="package")
tool("lower", "consumer", package, core, pin, package, consumers[0], status=2, error="duplicate_package")
tool("check", package, core, work / "missing.oi", status=2, error="interface_read")
tool("emit", package, source("big.oil", "//" + "a" * 2097151), status=2, error="source_limit")
many = "".join(f"export fn function_{n}()->u64{{1}}\n" for n in range(800))
tool("emit", package, source("large.oil", many), status=2, error="interface_limit")
big_pin = source("large.oi", "x" * 65537)
tool("check", package, core, big_pin, status=2, error="interface_read")

# The parser distinguishes labels, enum variants, callback parameters,
# ordinary locals, comments, strings and constants from declaration uses.
kinds = source("kinds.oil", """// ovis export SIZE
// ovis export ITEMS
// ovis export Span
// ovis export Event
// ovis export route
// ovis export publish
const SIZE: u64 = 3;
const ITEMS: u64 = SIZE + 1;
record Span(value: u8[1..=SIZE], label: option<bytes>);
enum Event { Done(Span), Count(u64) }
fn route(event: Event, f: fn(u64) -> u64) -> result<Span,Event> {
    match event {
        Event.Done(item) { ok(item) }
        Event.Count(n) { err(Event.Count(f(n))) }
    }
}
fn publish(borrow note:slice, a:[u64;ITEMS]) -> u64 needs { stdout, clock } { 1 }
export fn next(n: u64) -> u64 { wrap_add(n, 1) }
""")
drive = source("drive.oil", """fn bump(i:u64) -> u64 { wrap_add(i,1) }
fn main() -> unit needs { stdout } {
    // Span and route are not references here.
    let route = "Span";
    let row: Span = Span(label: some(route), value: 1);
    let event: Event = Event.Done(row);
    match route(event, bump) {
        ok(span) { print(span.value) }
        err(e) { print("failed") }
    };
    print(ITEMS);
    print(route);
    print(next(4))
}
""")
saved = work / "kinds.oi"
saved.write_bytes(tool("emit", package, kinds))
more = emitted(kinds, saved)
assert more["Event"]["variants"][0] == {"name": "Done", "type": "transit.core::Span", "tag": 0, "words": 3}
assert more["Event"]["words"] == 4
assert more["Span"]["fields"][0]["type"] == "u8[1..=transit.core::SIZE]"
assert more["ITEMS"]["value"] == "transit.core::SIZE+1"
assert more["publish"]["effects"] == ["clock", "stdout"]
assert more["publish"]["parameters"] == ["borrow slice", "[u64;transit.core::ITEMS]"]
assert more["next"]["nativeExport"] is True
paths = pair("drive", kinds, saved, drive)
assert b"// Span and route are not references here." in paths[1].read_bytes()
program("drive", paths, b"1\n4\nSpan\n5\n")
reordered = kinds.read_text().replace("stdout, clock", "clock, stdout")
decl = reordered[reordered.index("export fn next"):]
reordered = reordered.replace(decl, "").replace("fn route", decl + "fn route")
assert tool("emit", package, source("reordered.oil", reordered)) == saved.read_bytes()

# The 0.2 seed builds the interface tool and exercises the full contract
# even before a driver that executes the 0.3 syntax is available.
stops = demo / "stops.oil"
stop_pin = demo / "stops.oi"
future = emitted(stops, stop_pin)
assert future["Route"]["words"] == 7
assert future["Route"]["fields"][1] == {"name": "stops", "type": "[option<T>;3]", "offset": 1, "words": 6}
assert future["lookup"]["returns"] == "result<transit.core::Route<u64>,u64>"
paths = pair("stops", stops, stop_pin, demo / "read.oil")
assert b"result<OiP7472616e7369742e636f7265_Route<u64>, u64>" in paths[0].read_bytes()
if lang2 == "1":
    program("stops", paths, b"0\nunset\n42\nerror 3\nerror 9\n")
else:
    print("0.3 stops fixture verified through lowering. Pass --lang2 with capable seeds to run it.")
for length in (7, 8):
    large = source("wide.oil", "// ovis export Wide\n"
                   f"record Wide(a:[u64;8],b:[u64;{length}]);")
    row = json.loads(tool("emit", package, large))["declarations"][0]
    assert row["words"] == 8 + length and row["fields"][1]["offset"] == 8
both = source("both.oil", """// ovis export Route
// ovis export choose
record Route<T>(stops:[option<T>;4], values:[u64;7]);
fn choose(r:result<Route<bool>,Route<bytes>>)->result<Route<bool>,Route<bytes>>{r}
""")
two_sides = json.loads(tool("emit", package, both))["declarations"]
assert two_sides[0]["words"] == 15
assert two_sides[1]["parameters"] == [two_sides[1]["returns"]]
assert two_sides[1]["returns"] == "result<transit.core::Route<bool>,transit.core::Route<bytes>>"
print("Verified oil.interface.v1 identities, layouts, effects, visibility and stale pin rejections")
