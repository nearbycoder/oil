"""Run from bootstrap via verify.sh. Only the test driver needs Python."""
import json
import random
import re
import tempfile
from pathlib import Path
import subprocess
import sys

command = sys.argv[1:]


def query(source=b"", *args, error=None):
    r = subprocess.run([*command, *args], input=source, capture_output=True, timeout=12)
    assert r.returncode == (2 if error else 0) and r.stderr == b"", (r, r.stderr)
    doc = json.loads(r.stdout)
    assert doc["schema"] == "oil.index.v1" and doc["ok"] == (error is None), doc
    if error:
        assert doc["error"]["code"] == error, doc
    return doc


assert query()["tokens"] == 0
source = b'// comment\nfn test_2()->bytes{"a\\"{}//"}'
doc = query(source)
assert doc["bytes"] == len(source) and doc["tokens"] == 9, doc
assert query(b'//x\n"abc\\', error="unterminated_string")["error"]["line"] == 2
assert query(b"//\0", error="nul")["error"]["byte"] == 2
assert query(b" " * 2097152)["tokens"] == 0
limit = query(b" " * 2097150 + b"\nxy", error="source_limit")["error"]
assert (limit["byte"], limit["line"], limit["column"]) == (2097152, 2, 2)
for raw, code in [
    (b'"\\q"', "unsupported_escape"), (b'"\\\0"', "nul"),
    (b'"\t"', "invalid_string_byte"), (b'"\n"', "invalid_string_byte")
]:
    err = query(b'fn f()->bytes{' + raw + b'}', error=code)["error"]
    assert err["byte"] == len(b"fn f()->bytes{") + (2 if raw[1] == 92 else 1)
with tempfile.TemporaryDirectory() as tmp:
    a, b = Path(tmp) / "first", Path(tmp) / "second"
    a.write_bytes(b" " * 2097152)
    b.write_bytes(b"")
    err = query(b"", a, b, error="source_limit")["error"]
    assert err["file"] == str(a) and err["byte"] == 2097152
    a.write_bytes(b" " * 2097148)
    b.write_bytes(b"\r\nab")
    err = query(b"", a, b, error="source_limit")["error"]
    assert err["file"] == str(b) and err["byte"] == 3 and err["column"] == 2
query(b"!" * 524289, error="token_limit")
assert query(Path("oil.oil").read_bytes())["tokens"] > 10000
symbol, = doc["declarations"]
assert symbol.pop("location") == {"file": 0, "byte": 14, "endByte": 20, "combinedByte": 14, "line": 2, "column": 4}
assert source[symbol.pop("start"):symbol.pop("end")] == source.splitlines()[1]
assert source[symbol.pop("bodyStart")] == ord("{")
assert symbol == {
    "kind": "function", "id": 0, "name": "test_2", "exported": False, "parameters": [],
    "returns": "bytes", "effects": []
}
doc = query(b"""export fn ready(n:u64, good:bool) -> bool { if good { true } else { false } }
fn main()->unit needs{native, stdout, args}{ print("} fn bogus()"); }""")
first, last = doc["declarations"]
assert [(p["name"], p["type"], p["location"]["byte"]) for p in first["parameters"]] == [
    ("n", "u64", 16), ("good", "bool", 23)
]
assert first["exported"] and first["returns"] == "bool"
assert last["effects"] == ["native", "stdout", "args"]
for bad, code in [
    (b"fn foo(){", "expected_arrow"), (b"fn ()->unit{}", "expected_identifier"),
    (b"fn a(x u64)->u64{}", "expected_colon"), (b"fn x()->unit{", "unclosed_body"),
    (b"fn a()->unit{}", None), (b"fn a()->unit needs{stdout args}{}", "expected_comma")
]:
    query(bad, error=code)
# Preserve the borrow marker without changing ordinary parameter objects.
typed = b"""record Head(k:u64); enum Failure{Bad(bool)}
fn read(r:result<Head, Failure>,borrow input:slice,borrow:u64)->result<Head,Failure>{
    borrow view:slice=input;
    let out:result<Head,Failure>=r;out
}"""
typed_doc = query(typed, "--calls", "--locals")["declarations"][-1]
assert typed_doc["returns"] == "result<Head,Failure>"
assert [(p["name"], p["type"], p.get("borrowed")) for p in typed_doc["parameters"]] == [
    ("r", "result<Head,Failure>", None), ("input", "slice", True), ("borrow", "u64", None)
]
assert [(l["kind"], l["name"]) for l in typed_doc["locals"]] == [("borrow", "view"), ("let", "out")]
assert [(c["kind"], c["target"]) for c in typed_doc["calls"]] == [("type", 0), ("type", 1)] * 3
assert [e["sites"] for e in query(typed, "--graph")["edges"]] == [3, 3]
assert query(typed, "--at", str(typed.rindex(b"Failure")))["declarations"][0]["name"] == "Failure"

# Both option arm orders preserve a common receiver. Only some binds a
# payload. Neither the constructor nor the two patterns are graph sites.
options = b"""record Row(n:u64);
fn pick(input:option < bytes >, flag:bool)->option<bool>{
    let empty:option<bytes>=none;
    let x=match input {none{Row(0)}some(s){Row(2)}};
    let y=match empty {some(s){Row(1)}none{Row(2)}};
    some(x.n==y.n)
}"""
doc = query(options, "--external", "--unresolved", "--arguments", "--locals")
pick = doc["declarations"][-1]
assert [p["type"] for p in pick["parameters"]] == ["option<bytes>", "bool"]
assert pick["returns"] == "option<bool>" and not doc["unresolved"]
assert [(l["kind"], l["name"]) for l in pick["locals"]] == [
    ("let", "empty"), ("let", "x"), ("some", "s"), ("let", "y"), ("some", "s")
]
assert [(c["kind"], c["name"]) for c in pick["calls"]] == [("call", "Row")] * 4 + [("field", "n")] * 2
for ty in (b"option", b"option<>", b"option<u64,bool>", b"option<u64>="):
    query(b"fn f(v:" + ty + b")->unit{}", error="expected_option_type")
partial = query(b"record R(x:u64); fn f()->option<R>{none}", "--calls")
assert not partial["declarations"][-1]["calls"]
for fixture in sorted(Path("tests/option/pass").glob("*.oil")):
    doc = query(fixture.read_bytes(), "--external", "--locals")
    assert all(c["name"] not in ("some", "none") for row in doc["declarations"] for c in row.get("calls", []))

# Callback signature commas, local calls and forwarded parameters do not
# create extra references. Only bare names in the receiver's callback slots
# contribute dependency edges, even with other calls or blocks nested first.
callbacks = b"""fn main()->unit{
    let n=relay(identify,if true{let r:result<u64,bytes>=ok(1);1}else{0},add);
    let m=apply(missing,apply(missing,n));
    let k=unknown(identify,n);
}
fn relay(identify:fn( u64, )->u64,x:u64,combine:fn(u64,u64)->u64)->u64{
    combine(apply(identify,x),identify(x))
}
fn apply(f:fn(u64)->u64,x:u64)->u64{f(x)}
fn identify(x:u64)->u64{x}
fn add(a:u64,b:u64)->u64{a}
"""
doc = query(callbacks, "--external", "--unresolved", "--arguments")
main, relay, apply, identify, add = doc["declarations"]
assert [p["type"] for p in relay["parameters"]] == ["fn(u64,)->u64", "u64", "fn(u64,u64)->u64"]
assert [c["name"] for c in relay["calls"]] == ["apply"] and not apply["calls"]
refs = [c for c in main["calls"] if c["kind"] == "callback"]
assert [(c["name"], c["target"]) for c in refs] == [
    ("identify", 3), ("add", 4), ("missing", None), ("missing", None)
]
assert all("arguments" not in c and "callEnd" not in c for c in refs)
assert [(u["name"], u["sites"], u["first"]["kind"]) for u in doc["unresolved"]] == [
    ("missing", 2, "callback"), ("unknown", 1, "call")
]
assert query(callbacks, "--path", "main", "identify")["steps"][0]["kind"] == "callback"
assert query(callbacks, "--at", str(callbacks.index(b"identify")))["declarations"] == [
    query(callbacks, "--name", "identify")["declarations"][0]
]
assert query(callbacks, "--refs", "identify")["matched"] == 1
shadow = b"""fn f()->u64{1}fn apply(g:fn()->u64)->u64{g()}
fn run(x:option<u64>)->u64{
    let before=apply(f);
    let during=match x{some(f){apply(f)}none{apply(f)}};
    let f=apply(f);
    apply(f)
}"""
calls = query(shadow, "--refs", "f")["declarations"][0]["calls"]
assert [c["location"]["byte"] for c in calls] == [
    shadow.index(b"apply(f)") + 6, shadow.index(b"none{apply(f)") + 11, shadow.index(b"let f=apply(f)") + 12
]
for ty in (b"fn", b"fn(unit)->u64", b"fn(u8)->u64", b"fn(u64)->Missing", b"fn(u64)->u64 needs{}",
           b"fn(fn()->unit)->unit", b"fn(" + b"bool," * 17 + b")->unit"):
    query(b"fn f(cb:" + ty + b")->unit{}", error="expected_callback_type")
wide = b"fn f(" + b"".join(b"x%d:u64," % i for i in range(15)) + b"g:fn(" + b"bool," * 16 + b")->unit)->unit{}"
wide += b"fn run()->unit{f(" + b"0," * 15 + b"handler)}"
assert query(wide, "--external", "--refs", "handler")["declarations"][0]["calls"][0]["kind"] == "callback"
mixed = query(Path("tests/callbacks/mixed.oil").read_bytes(), "--calls")["declarations"]
assert [c["name"] for c in mixed[1]["calls"] if c["kind"] == "callback"] == [
    "numeric", "join", "done", "message", "nonempty", "narrow"
]

# A literal and its postfix index stay inside one argument. All element
# calls and the callback after a different literal remain navigable.
window = Path("tests/native-arrays/window.oil").read_bytes()
doc = query(window, "--external", "--unresolved", "--arguments")
width, main, sample, apply, increment = doc["declarations"]
assert [u["name"] for u in doc["unresolved"]] == ["print", "wrap_add"]
assert [window[a:b] for a, b in main["calls"][0]["arguments"]] == [
    b"[sample(10), sample(20), sample(30),][WIDTH - 2]"]
assert [c["target"] for c in main["calls"][1:5]] == [sample["id"]] * 3 + [width["id"]]
assert [c["target"] for c in main["calls"] if c["kind"] == "callback"] == [increment["id"]]
assert [p["type"] for p in apply["parameters"]] == ["[u64;WIDTH-1]", "fn(u64)->u64"]
assert [c["target"] for c in apply["calls"]] == [width["id"]]
assert query(window, "--path", "main", "increment")["steps"][0]["kind"] == "callback"
for ty in (b"[u64]", b"[bool;2]", b"[[u64;1];2]", b"[u64;]", b"[u64;N+]", b"[u64;f()]", b"[u64;1"):
    query(b"fn f(a:" + ty + b")->unit{}", error="expected_array_type")
    query(b"fn f()->unit{let x:" + ty + b"=[1];}", error="expected_array_type")
assert query(b"record R(a:[u64;1]);")["declarations"][0]["fields"][0]["type"] == "[u64;1]"
query(b"export fn f()->[u64;1]{[1]}", error="unsupported_array_export")
query(b"fn f()->unit{g([1,2)}", error="mismatched_delimiter")
query(b"fn f()->unit{" + b"[" * 8192, error="nesting_limit")

# A result carries one array type including its complete length expression.
# The compact >= ends the local type without creating a comparison or read.
update = b"""const W:u64=2;
fn put(r:result<[u64;W],u64>,i:u64)->result<[u64;(W)],u64>{
    let a=try r;
    let copy:result<[u64;W],u64>=array_set(a,i,42,);
    copy
}"""
width, put = query(update, "--external", "--arguments", "--locals")["declarations"]
assert [p["type"] for p in put["parameters"]] == ["result<[u64;W],u64>", "u64"]
assert put["returns"] == "result<[u64;(W)],u64>"
assert [local["name"] for local in put["locals"]] == ["a", "copy"]
assert [(s["kind"], s["target"]) for s in put["calls"]] == [("const", width["id"])] * 3 + [("call", None)]
assert [update[a:b] for a, b in put["calls"][-1]["arguments"]] == [b"a", b"i", b"42"]
assert len(query(update, "--rename", "W", "WIDTH")["rename"]["edits"]) == 4
for ty in (b"result<[bool;1],u64>", b"result<[u64;1],bool>", b"result<u64,[u64;1]>", b"option<[u64;1]>"):
    query(b"fn f()->" + ty + b"{}", error="unsupported_array_payload")
    query(b"fn f()->unit{let x:" + ty + b"=r;}", error="unsupported_array_payload")
for n in (b"0", b"8", b"18446744073709551616"):
    query(b"fn f()->result<[u64;" + n + b"],u64>{}", error="array_result_width")
for n in range(1, 8):
    ty = f"result<[u64;{n}],u64>"
    example = f"fn keep(r:{ty})->{ty}{{let a=try r;ok(a)}}".encode()
    keep, = query(example)["declarations"]
    assert keep["parameters"][0]["type"] == keep["returns"] == ty
query(b"record R(a:result<[u64;1],u64>);", error="unsupported_array_field")
query(b"export fn f()->result<[u64;1],u64>{}", error="unsupported_array_export")
query(b"fn f()->result<[u64;1],u64>={}", error="expected_result_close")

# The u64 after a literal's comma is a value. The u64 after an array
# type's comma belongs to the annotation, even in a compact binding.
names = b"fn f(u64:u64)->unit{let r:result<[u64;(2+0)],u64>=array_set([0,u64],u64,u64);}"
edits = query(names, "--rename-at", str(names.index(b"u64:")), "word")["rename"]["edits"]
assert [e["location"]["byte"] for e in edits] == [
    names.index(b"u64:"), names.index(b"u64]"), names.index(b"u64,u64"), names.rindex(b"u64)")]
query(names, "--rename-at", str(names.index(b"u64>")), "word", error="rename_not_found")

# An optional success occupies one result argument. In a compact binding
# neither the inner scalar nor the u64 error is a read of a local name.
for item in ("u64", "bool", "bytes"):
    ty = f"result<option<{item}>,u64>"
    example = f"fn relay(r:{ty},u64:u64)->{ty}{{let copy:{ty}=r;copy}}".encode()
    relay, = query(example, "--external", "--locals")["declarations"]
    assert [p["type"] for p in relay["parameters"]] == [ty, "u64"]
    assert relay["returns"] == ty and not relay["calls"]
    assert [local["name"] for local in relay["locals"]] == ["copy"]
    edits = query(example, "--rename-at", str(example.index(b"u64:")), "word")["rename"]["edits"]
    assert [e["location"]["byte"] for e in edits] == [example.index(b"u64:")]
for ty in (b"result<option,u64>", b"result<option<>,u64>", b"result<option<u64>=,u64>",
           b"result<option<u64>,bool>", b"result<u64,option<u64>>", b"result<option<slice>,u64>",
           b"result<option<u8>,u64>", b"result<option<i64>,u64>", b"result<option<u64>,u64[0..=7]>",
           b"result<option<T>,u64>", b"result<option<option<bool>>,u64>", b"result<option<bool>,u64"):
    query(b"fn f(r:" + ty + b")->unit{}", error="unsupported_option_payload")
    query(b"fn f()->" + ty + b"{}", error="unsupported_option_payload")
    query(b"fn f()->unit{let x:" + ty + b"=r;}", error="unsupported_option_payload")
query(b"record R(x:result<option<u64>,u64>);", error="unsupported_result_field")
query(b"export fn f()->result<option<u64>,u64>{}", error="unsupported_result_export")
query(b"fn f(r:result<option<u64>,u64>=x)->unit{}", error="expected_result_close")
query(b"fn f()->unit{let x:result<option<u64>,u64>>=r;}", error="expected_assignment")
query(b"fn f()->unit{let x:option<result<option<u64>,u64>>=r;}", error="expected_option_type")
for suffix in (b"==r;", b"=;", b" = "):
    query(b"fn f()->unit{let x:result<option<u64>,u64>" + suffix + b"}", error="expected_initializer")

# Follow the annotated result through a copy and try. When a parameter or
# constant shares a type spelling, only the value reads belong to it.
aliases = b"""fn relay(result:u64,option:u64,u64:u64,bool:u64,r:result<option<bool>,u64>)->result<option<bool>,u64>{
    let alias:result<option<bool>,u64>=r;
    let copy=alias;
    let item=try copy;
    let i=wrap_add(wrap_add(result,option),wrap_add(u64,bool));
    match item {some(n){ok(some(n))} none{err(i)}}
}"""
for name in (b"result", b"option", b"u64", b"bool", b"alias", b"copy", b"item"):
    start = aliases.index(name + (b"=" if name in (b"copy", b"item") else b":"))
    read = aliases.rindex(name)
    plan = query(aliases, "--rename-at", str(read), "new_name")["rename"]
    assert [e["location"]["byte"] for e in plan["edits"]] == [start, read]
for name in (b"result", b"option", b"bool", b"u64"):
    token = aliases.index(name, aliases.index(b"alias:"))
    query(aliases, "--rename-at", str(token), "new_name", error="rename_not_found")
    const = (b"const " + name + b":u64=1;fn f()->result<option<bool>,u64>{"
             b"let x:result<option<bool>,u64>=ok(some(" + name + b">0));x}")
    edits = query(const, "--rename", name.decode(), "WORD")["rename"]["edits"]
    assert [e["location"]["byte"] for e in edits] == [6, const.rindex(name)]

# Record arguments on either side of the result comma are type names.
# Only the actual arguments to use_values are value reads, including
# when the success type shifts the start of a scalar error.
for pair in (b"Route<bool>,u64", b"Route<bool>,Box<bytes>", b"u64,Box<bytes>",
             b"Quad<u64,bool,bytes,u64>,Quad<bytes,u64,bool,bool>"):
    source = (b"fn use_it(bool:bool,u64:u64,bytes:bytes)->unit{let x:result<" + pair +
              b">=reply();use_values(bool,u64,bytes)}")
    for name in (b"bool", b"u64", b"bytes"):
        offset = source.index(name + b":")
        plan = query(source, "--rename-at", str(offset), "changed")["rename"]
        assert [e["location"]["byte"] for e in plan["edits"]] == [offset, source.rindex(name)]
        if name in pair:
            at = source.index(name, source.index(pair))
            query(source, "--rename-at", str(at), "changed", error="rename_not_found")
    const = b"const u64:u64=1;fn f()->unit{let x:result<" + pair + b">=reply(u64);}"
    edits = query(const, "--rename", "u64", "WORD")["rename"]["edits"]
    assert [e["location"]["byte"] for e in edits] == [6, const.rindex(b"u64")]
query(b"fn f()->unit{let x:result<Route<u64>,u64>>=r;}", error="expected_assignment")
query(b"fn f()->unit{let x:result<u64,Box<bytes>>=;}", error="expected_initializer")

# The type list has its own limit. References to its names are scoped to
# the function and contribute neither dependency edges nor unresolved sites.
generic = b"""fn choose<T>(flag:bool,a:T,b:T)->T{if flag{a}else{b}}
fn first<Left, // split
    U_2,>(a:Left,b:U_2)->Left{let value:Left=a;value}
fn main()->unit{let v=choose(true,first(1,false),2);}"""
doc = query(generic, "--external", "--unresolved", "--arguments", "--locals")
choose, first, main = doc["declarations"]
assert not doc["unresolved"] and "typeParameters" not in main
for row, expected in [(choose, ["T"]), (first, ["Left", "U_2"])]:
    assert [t["name"] for t in row["typeParameters"]] == expected
    for t in row["typeParameters"]:
        loc = t["location"]
        assert generic[loc["byte"]:loc["endByte"]] == t["name"].encode()
    assert all(c["target"] == row["id"] and c["kind"] == "typeParameter" for c in row["calls"])
assert [c["name"] for c in first["calls"]] == ["Left", "U_2", "Left", "Left"]
assert [p["type"] for p in choose["parameters"]] == ["bool", "T", "T"]
assert first["returns"] == "Left" and first["locals"][0]["name"] == "value"
assert [c["target"] for c in main["calls"]] == [0, 1]
assert [generic[a:b] for a, b in main["calls"][0]["arguments"]] == [b"true", b"first(1,false)", b"2"]
assert [(e["from"], e["to"]) for e in query(generic, "--graph")["edges"]] == [(2, 0), (2, 1)]
assert not query(generic, "--cycles")["matched"]
assert len(query(generic, "--refs", "Left")["declarations"][0]["calls"]) == 3
for pos, kind in [(generic.index(b"Left"), "definition"), (generic.rindex(b"Left"), "reference")]:
    cursor = query(generic, "--at", str(pos + 1))
    assert cursor["cursor"]["kind"] == kind and cursor["declarations"][0]["name"] == "first"
full = b"fn f<A,B,C,D,>(" + b",".join(f"x{i}:{'ABCD'[i%4]}".encode() for i in range(16)) + b")->D{x3}"
assert len(query(full)["declarations"][0]["parameters"]) == 16
# Both result positions infer type arguments. The compact local closing
# token and an unrelated nominal payload must not disturb local links.
pair = b"""record Failure(code:u64);
fn unwrap<T,E>(r:result<T,E>,fallback:T)->T{match r{ok(v){v}err(e){fallback}}}
fn echo<T,E>(r:result<T,E>)->result<T,E>{let copy:result<T,E>=r;copy}
fn send<T>(x:T)->result<T,Failure>{ok(x)}
fn keep<T>(x:T)->T{let y:result<u64,T>=err(x);x}"""
rows = query(pair, "--external", "--unresolved")
assert not rows["unresolved"]
_, unwrap, echo, send, keep = rows["declarations"]
assert [c["name"] for c in unwrap["calls"]] == ["T", "E", "T", "T"]
assert [c["name"] for c in echo["calls"]] == ["T", "E"] * 3
assert all(c["kind"] == "typeParameter" and c["target"] == echo["id"] for c in echo["calls"])
assert echo["returns"] == echo["parameters"][0]["type"] == "result<T,E>"
assert [(c["kind"], c["target"]) for c in send["calls"]] == [
    ("typeParameter", 3), ("typeParameter", 3), ("type", 0)]
assert len(keep["calls"]) == 3
assert [(e["from"], e["to"]) for e in query(pair, "--graph")["edges"]] == [(3, 0)]
cursor = query(pair, "--at", str(pair.index(b"E>=")))["cursor"]
assert (cursor["kind"], cursor["name"], cursor["owner"]) == ("reference", "E", echo["id"])

# Every record argument can independently supply a type parameter. The
# record's names and a function's names have disjoint scopes.
boxes = b"""record Quad<A,B,C,D,>(z:D, x:B, y:C, w:A);
fn copy<D,C,B,A>(p:Quad<A, B, // tail
 C,D>)->Quad<A,B,C,D>{let q:Quad<A,B,C,D>=Quad(z:p.z,..p);q}
fn main()->unit{let a=copy(Quad(1,2,false,"w")).w;}"""
doc = query(boxes, "--external", "--unresolved", "--arguments", "--locals")
quad, copy, main = doc["declarations"]
assert not doc["unresolved"]
assert boxes[quad["bodyStart"]:].startswith(b"(z:D,")
assert [p["name"] for p in quad["typeParameters"]] == list("ABCD")
assert [p["type"] for p in quad["fields"]] == list("DBCA")
assert [(s["kind"], s["name"], s["target"]) for s in quad["calls"]] == [
    ("typeParameter", name, 0) for name in "DBCA"]
assert copy["returns"] == copy["parameters"][0]["type"] == "Quad<A,B,C,D>"
assert [s["name"] for s in copy["calls"] if s["kind"] == "typeParameter"] == list("ABCD") * 3
assert [(s["kind"], s["name"]) for s in copy["calls"] if s["target"] == 0] == [
    ("type", "Quad")] * 3 + [("call", "Quad"), ("field", "z"), ("field", "z")]
assert main["calls"][-1]["kind"] == "field" and main["calls"][-1]["target"] == 0
assert [(e["from"], e["to"], e["sites"]) for e in query(boxes, "--graph")["edges"]] == [
    (1, 0, 6), (2, 1, 1), (2, 0, 2)]
for pos, owner in [(boxes.index(b"D,"), 0), (boxes.index(b"D, x"), 0), (boxes.index(b"D>="), 1)]:
    assert query(boxes, "--at", str(pos))["cursor"]["owner"] == owner
for bad, code in [
    (b"fn f<>(x:T)->T{x}", "expected_type_parameter"),
    (b"fn f<t>(x:t)->t{x}", "invalid_type_parameter"),
    (b"fn f<_T>(x:_T)->_T{x}", "invalid_type_parameter"),
    (b"fn f<T,T>(x:T)->T{x}", "duplicate_type_parameter"),
    (b"fn f<T U>(x:T)->T{x}", "expected_comma"),
    (b"fn f<T,,>(x:T)->T{x}", "expected_identifier"),
    (b"fn f<A,B,C,D,E>(x:A)->A{x}", "type_parameter_limit"),
    (b"fn f<T,U>(x:T)->U{x}", "unused_type_parameter"),
    (b"export fn f<T>(x:T)->T{x}", "generic_export"),
    (b"fn f<T,E>(x:result<T,T>)->result<T,E>{x}", "unused_type_parameter"),
    (b"fn f<T>(x:result<result<T,u64>,u64>)->T{}", "expected_comma"),
    (b"fn f<T>(x:box<T>)->T{}", "expected_comma"),
    (b"record Box<T,T>(x:T);", "duplicate_type_parameter"),
    (b"record Box<T,U>(x:T);", "unused_type_parameter"),
    (b"record Box<A,B,C,D,E>(x:A);", "type_parameter_limit"),
    (b"record Box<T>(x:T);enum E{A(Box)}", "expected_variant_type"),
    (b"fn f(x:Box<T,>)->unit{}", "expected_comma"),
    (b"fn f()->Box<T>={}", "expected_record_close"),
    (b"enum Box<T>{Item(bool)}", "unused_type_parameter"),
]:
    query(bad, error=code)

# Independently recover every top-level declaration and name position from the compiler.
compiler = Path("oil.oil").read_bytes()
symbols = query(compiler)["declarations"]
matches = list(re.finditer(rb"^fn (\w+)\(", compiler, re.MULTILINE))
assert len(symbols) == len(matches) > 100
for symbol, match in zip(symbols, matches):
    pos = match.start(1)
    assert symbol["name"].encode() == match.group(1)
    assert symbol["location"] == {
        "file": 0, "byte": pos, "endByte": match.end(1), "combinedByte": pos,
        "line": 1 + compiler[:pos].count(b"\n"), "column": 4
    }
    assert compiler[symbol["start"]:symbol["end"]].endswith(b"}")
unusual = '// ää\r\nfn\thello()->bytes{"😄"} fn main()->unit{}'.encode()
loc = query(unusual)["declarations"][1]["location"]
assert loc["byte"] == unusual.index(b"main") and loc["column"] == unusual.splitlines()[1].index(b"main") + 1
assert query()["files"] == [{"path": None, "start": 0, "bytes": 0}]
with tempfile.TemporaryDirectory() as folder:
    a = Path(folder) / 'lib "élément"\\\t\n.oil'
    b = Path(folder) / "main.oil"
    a.write_bytes(b'fn a()->u64{1}//end')
    b.write_bytes(b"\nfn main()->unit needs{stdout}{print(a())}")
    doc = query(b"", a, b)
    base = a.stat().st_size + 1
    assert doc["files"] == [
        {"path": str(a), "start": 0, "bytes": base - 1},
        {"path": str(b), "start": base, "bytes": b.stat().st_size}
    ]
    assert doc["declarations"][1]["location"] == {
        "file": 1, "byte": 4, "endByte": 8, "combinedByte": base + 4, "line": 2, "column": 4
    }
    b.write_bytes(b"\nfn bad(?")
    err = query(b"", a, b, error="expected_identifier")["error"]
    assert err["file"] == str(b) and err["byte"] == 8 and err["combinedByte"] == base + 8
    b.unlink()
    err = query(b"", a, b, error="open")["error"]
    assert err["errno"] == 2 and err["byte"] == 0 and err["file"] == str(b)
    assert query(b"", str(b).encode() + b"\xff", error="open")["error"]["file"] == str(b) + "�"
for flag, value, wanted in [
    ("--name", "lex", ["lex"]), ("--name", "no_such_function", []),
    ("--prefix", "lex", [d["name"] for d in symbols if d["name"].startswith("lex")]),
    ("--effect", "fs", [d["name"] for d in symbols if "fs" in d["effects"]]),
]:
    doc = query(b"", flag, value, "--", "oil.oil")
    assert [d["name"] for d in doc["declarations"]] == wanted
    assert doc["total"] == len(symbols) and doc["matched"] == len(wanted)
assert query(compiler, "--name", "main")["matched"] == 1
for args in [("--name",), ("--effect", "1a"), ("--bad",), ("--name", "x" * 257), ("--prefix", "hi", "--effect", "fs")]:
    query(b"", *args, error="usage")
query(b"fn f()->unit{} fn f()->unit{}", error="duplicate_declaration")
query(b"private fn main()->unit{}", error="private_main")
for prefix in (b"private export fn", b"export private fn", b"private private fn", b"private record"):
    query(prefix + b" f()->unit{}", error="expected_declaration")
helper = b"private fn F()->unit{}"
query(helper * 2, error="duplicate_declaration")
with tempfile.TemporaryDirectory() as tmp:
    a, b = Path(tmp, "a"), Path(tmp, "b")
    a.write_bytes(helper)
    for shared in (b"fn F()->unit{}", b"export fn F()->unit{}", b"record F(x:u64);",
                   b"enum F{X(bool)}", b"const F:u64=1;"):
        b.write_bytes(shared)
        for paths in ((a, b), (b, a)):
            issue = query(b"", *paths, error="duplicate_declaration")["error"]
            assert issue["file"] == str(paths[1]) and issue["byte"] == paths[1].read_bytes().index(b"F")
    for split in (b"private", b"private fn", b"private fn F", b"private fn F()->unit{"):
        a.write_bytes(split)
        b.write_bytes(helper[len(split):])
        query(b"", a, b, error="split_private_function")
        a.write_bytes(split[len(b"private"):])
        assert query(b"", a, b)["matched"] == 1
tests = query(b"private fn test_local()->bool{true} fn test_shared()->bool{true}", "--unreachable")
assert [d["name"] for d in tests["entryPoints"]] == ["test_shared"]
assert [d["name"] for d in tests["declarations"]] == ["test_local"]
query(b"fn f(x:u64,x:bytes)->unit{}", error="duplicate_parameter")
query(b"fn f(x:u64[0..=1],x:u64)->unit{}", error="duplicate_parameter")
query(b"use m fn f()->unit{}", error="expected_semicolon")
typed, = query(b"""use helper;
fn f(a:u64 [ 00 ..= 9 ],b:u64,c:u64[1..=4])->u64[1..= // bound
4]{let n:u64[1..=4]=c;n}""", "--locals")["declarations"]
assert [(p["name"], p["type"]) for p in typed["parameters"]] == [
    ("a", "u64[00..=9]"), ("b", "u64"), ("c", "u64[1..=4]")
]
assert typed["returns"] == "u64[1..=4]" and typed["locals"][0]["name"] == "n"

# Widths keep their source spelling. A range occupies one annotation slot
# even when a later parameter or field uses the same name as a scalar type.
narrow = b"""record Packet(tag: u8 [ 01 ..= 127 ], u16: u16[1..=65535], total: u32);
fn u8(x: u8[1..=127], p: Packet, y: u16) -> u32[0..= // max
4294967295] { let u32: u32[0..=4294967295] = p.total; u32 }
fn read(u8: u8[1..=127], u16: u16[1..=65535]) -> u32 {
    let p = Packet(total: 65536, u16: u16, tag: u8);
    u8(p.tag, p, p.u16)
}"""
doc = query(narrow, "--external", "--unresolved", "--arguments", "--locals")
packet, scalar, read = doc["declarations"]
assert not doc["unresolved"]
assert [(p["name"], p["type"]) for p in packet["fields"]] == [
    ("tag", "u8[01..=127]"), ("u16", "u16[1..=65535]"), ("total", "u32")]
assert [p["type"] for p in scalar["parameters"]] == ["u8[1..=127]", "Packet", "u16"]
assert scalar["returns"] == "u32[0..=4294967295]" and scalar["locals"][0]["name"] == "u32"
assert [(s["kind"], s["target"]) for s in scalar["calls"]] == [("type", 0), ("field", 0)]
assert [(s["name"], s["target"]) for s in read["calls"]] == [
    ("Packet", 0), ("total", 0), ("u16", 0), ("tag", 0), ("u8", 1), ("tag", 0), ("u16", 0)]
refs, = query(narrow, "--arguments", "--refs", "u8")["declarations"]
assert refs["calls"] == [read["calls"][4]]
assert query(narrow, "--at", str(narrow.index(b"u16[")))["cursor"]["kind"] == "enclosing"
query(b"fn f(x:u16[1..=9],x:u8)->unit{}", error="duplicate_parameter")
query(b"record R(x:u32[1..=9],x:u8);", error="duplicate_field")
query(b"fn f(x:u8[1..=])->unit{}", error="expected_comma")
query(b"fn f(x:u9[1..=7])->unit{}", error="expected_comma")
# Out-of-range drafts remain navigable until the compiler checks them.
assert query(b"fn f()->u8[0..=256]{}")["declarations"][0]["returns"] == "u8[0..=256]"
for width in (b"u8", b"u16", b"u32"):
    query(b"enum E{A(" + width + b")}", error="expected_variant_type")

# Both endpoints can have a separate minus token. The spelling survives
# normalization, including the magnitude of the minimum signed integer.
signed = b"""record Reading(i64: i64[-500..=500], channel: u8);
fn adjust(x: i64[- // minimum
 9223372036854775808 ..= 9223372036854775807], sample: Reading, y:i64[-020..=-1])->i64[-500..=-0]{
    let i64:i64[-500..=-0]=-1; i64
}
fn read(sample:Reading)->i64{adjust(sample.i64,sample,-12)}
"""
doc = query(signed, "--external", "--unresolved", "--arguments", "--locals")
reading, adjust, read = doc["declarations"]
assert not doc["unresolved"]
assert [f["type"] for f in reading["fields"]] == ["i64[-500..=500]", "u8"]
assert [p["type"] for p in adjust["parameters"]] == [
    "i64[-9223372036854775808..=9223372036854775807]", "Reading", "i64[-020..=-1]"
]
assert adjust["returns"] == "i64[-500..=-0]" and read["returns"] == "i64"
assert [(l["name"], l["kind"]) for l in adjust["locals"]] == [("i64", "let")]
assert [(s["kind"], s["target"]) for s in read["calls"]] == [("type", 0), ("call", 1), ("field", 0)]
assert [signed[a:b] for a, b in read["calls"][1]["arguments"]] == [b"sample.i64", b"sample", b"-12"]
assert query(signed, "--refs", "i64")["declarations"][0]["calls"] == [read["calls"][2]]
assert query(signed, "--at", str(signed.index(b"i64[")))["cursor"]["kind"] == "enclosing"
for bound in (b"-..=0", b"0..=-", b"+1..=2", b"--1..=2", b"0..=N", b"N..=1",
              b"0..=(2)", b"-1..=1+2", b"-1 . . = 1"):
    query(b"fn f(x:i64[" + bound + b"])->unit{}", error="expected_signed_range")
for bad, code in [
    (b"fn f()->i64[0..=X]{}", "expected_signed_range"),
    (b"fn f()->unit{let n:i64[-X..=2]=0;}", "expected_signed_range"),
    (b"record R(x:i64[-1..=2*2]);", "expected_signed_range"),
    (b"const N:i64=-1;", "expected_constant_type"),
    (b"enum E{A(i64)}", "expected_variant_type"),
    (b"fn f(cb:fn(i64)->bool)->unit{}", "expected_callback_type"),
    (b"fn f(cb:fn()->i64)->unit{}", "expected_callback_type"),
    (b"fn f(x:Pair<u64,i64>)->unit{}", "unsupported_signed_payload"),
    (b"fn f()->option<i64>{none}", "unsupported_signed_payload"),
    (b"fn f()->result<i64,u64>{}", "unsupported_signed_payload"),
    (b"fn f()->unit{let r:result<u64,i64>=err(-1);}", "unsupported_signed_payload"),
    (b"export fn f(x:i64)->unit{}", "unsupported_signed_export"),
    (b"export fn f()->i64{-1}", "unsupported_signed_export"),
]:
    for width in (b"i8", b"i16", b"i32", b"i64"):
        query(bad.replace(b"i64", width), error=code)
# The compiler checks endpoint order and magnitude, as for unsigned drafts.
assert query(b"fn f()->i64[0..=-1]{}")["declarations"][0]["returns"] == "i64[0..=-1]"
assert query(b"fn f()->i8[-129..=128]{}")["declarations"][0]["returns"] == "i8[-129..=128]"
for name in (b"i08", b"i32x"):
    query(b"fn f(x:" + name + b"[-1..=1])->unit{}", error="expected_comma")
query(b"record R(n:i64);enum E{A(R)}fn f()->result<R,bool>{ok(R(-1))}")
temperature = Path("tests/signed-native/temperature.oil").read_bytes()
correct, = query(temperature, "--name", "correct")["declarations"]
assert [p["type"] for p in correct["parameters"]] == ["i64[-500..=500]", "i64[-20..=20]"]
assert correct["returns"] == "i64[-500..=500]"
main, = query(temperature, "--arguments", "--refs", "toward_zero")["declarations"]
assert [temperature[a:b] for site in main["calls"] for a, b in site["arguments"]] == [
    b"-9223372036854775808", b"9223372036854775807"
]
samples = Path("tests/signed-narrow/samples.oil").read_bytes()
sample, main, correct, negative, advance = query(samples, "--arguments", "--locals")["declarations"]
assert [field["type"] for field in sample["fields"]] == ["u8", "i16", "i8", "i32"]
assert correct["returns"] == "i16" and correct["locals"][0]["name"] == "n"
assert negative["parameters"][0]["type"] == negative["returns"] == "i8[-128..=-1]"
assert [samples[a:b] for a, b in main["calls"][0]["arguments"]] == [
    b"index: -2147483648", b"raw: -32768", b"channel: 7", b"offset: -128"]

# Constants link from earlier expressions, all type positions and normal
# code. Preserve the source spelling rather than evaluating expressions.
constants = b"""const WORD:u64=04;
const SIZE:u64[WORD..=64]=(WORD + // padding
 1)*2;
record Packet(n:u8[WORD..=SIZE]);
fn payload(n:u8[WORD..=SIZE])->u64[0..=SIZE-WORD]{
    let x:u16[0..=SIZE-WORD]=n-WORD; x
}
fn main()->unit{let result=payload(Packet(SIZE).n);}"""
doc = query(constants, "--external", "--unresolved", "--arguments")
word, size, packet, payload, main = doc["declarations"]
assert not doc["unresolved"]
assert [(d["kind"], d["type"], d["value"]) for d in [word, size]] == [
    ("const", "u64", "04"), ("const", "u64[WORD..=64]", "(WORD+1)*2")]
assert constants[size["bodyStart"]:size["end"]].startswith(b"=(WORD")
assert packet["fields"][0]["type"] == payload["parameters"][0]["type"] == "u8[WORD..=SIZE]"
assert payload["returns"] == "u64[0..=SIZE-WORD]"
for row, targets in [(size, [0, 0]), (packet, [0, 1]), (payload, [0, 1, 1, 0, 1, 0, 0]), (main, [1])]:
    reads = [s for s in row["calls"] if s["kind"] == "const"]
    assert [s["target"] for s in reads] == targets
    assert all("arguments" not in s for s in reads)
    for s in reads:
        hit = query(constants, "--at", str(s["location"]["byte"]))
        assert hit["cursor"]["kind"] == "reference" and hit["declarations"][0]["id"] == s["target"]
assert query(constants, "--path", "main", "WORD")["path"] == [4, 3, 0]
assert [d["distance"] for d in query(constants, "--impact", "WORD")["declarations"]] == [0, 1, 1, 1, 2]
assert [(e["from"], e["to"], e["sites"]) for e in query(constants, "--graph")["edges"]][:5] == [
    (1, 0, 2), (2, 0, 1), (2, 1, 1), (3, 0, 4), (3, 1, 3)]
assert len(query(constants, "--refs", "SIZE")["declarations"]) == 3
assert query(b"const X:u64=2*(3+4)/5%7&9^0|8;", "--name", "X")["matched"] == 1
shadow = b"const N:u64=1;fn f(N:u64)->u64[N..=N]{N}fn g()->u64{let N=N;N}"
assert [len(d["calls"]) for d in query(shadow, "--calls")["declarations"]] == [0, 2, 1]
for bad, code in [
    (b"const A:u64=1;fn A()->unit{}", "duplicate_declaration"),
    (b"const A:bool=true;", "expected_constant_type"),
    (b"const A:u64 1;", "expected_assignment"),
    (b"const A:u64=1+;", "expected_constant_expression"),
    (b"const A:u64=(1;", "expected_constant_expression"),
    (b'const A:u64="bad";', "expected_constant_expression"),
    (b"const A:u64=1", "expected_semicolon"),
    (b"fn f(n:u64[(1..=2])->unit{}", "expected_comma"),
]:
    query(bad, error=code)

# Type annotations and constructors spell the record name. A projection
# spells the field name, but points to the record that owns that field.
records = b"""use geometry;
record Point(x: u64, y: u64 [ 0 ..= 10 ], on: bool,);
record Size(x: u64);
fn shift(p:Point)->Point {let q:Point=Point(p.x, p.y, p.on); q}
export fn width(s:Size)->u64 {let q=shift(Point(s.x, 3, true)); (q).x}"""
doc = query(records, "--external", "--unresolved", "--arguments", "--locals")
point, size, shift, width = doc["declarations"]
assert doc["unresolved"] == []
assert [(d["kind"], d["name"]) for d in (point, size)] == [("record", "Point"), ("record", "Size")]
assert records[point["start"]:point["end"]] == records.splitlines()[1]
assert records[point["bodyStart"]] == ord("(")
assert [(f["name"], f["type"]) for f in point["fields"]] == [
    ("x", "u64"), ("y", "u64[0..=10]"), ("on", "bool")
]
for record in (point, size):
    for field in record["fields"]:
        loc = field["location"]
        assert records[loc["byte"]:loc["endByte"]] == field["name"].encode()
        hit = query(records, "--position", "0", str(loc["line"]), str(loc["column"]))
        assert hit["cursor"]["kind"] == "definition" and hit["cursor"]["owner"] == record["id"]
assert shift["parameters"][0]["type"] == shift["returns"] == "Point"
assert [binding["name"] for binding in shift["locals"]] == ["q"]
assert [(s["kind"], s["name"], s["target"]) for s in shift["calls"]] == [
    ("type", "Point", 0), ("type", "Point", 0), ("type", "Point", 0), ("call", "Point", 0),
    ("field", "x", 0), ("field", "y", 0), ("field", "on", 0)
]
assert [(s["kind"], s["name"], s["target"]) for s in width["calls"]] == [
    ("type", "Size", 1), ("call", "shift", 2), ("call", "Point", 0), ("field", "x", 1), ("field", "x", 0)
]
constructor = shift["calls"][3]
assert [records[a:b] for a, b in constructor["arguments"]] == [b"p.x", b"p.y", b"p.on"]
assert records[constructor["callEnd"]:].startswith(b"; q}")
for site in shift["calls"] + width["calls"]:
    assert ("arguments" in site) == ("callEnd" in site) == (site["kind"] == "call")
    doc = query(records, "--at", str(site["location"]["byte"]))
    assert doc["cursor"]["kind"] == "reference" and doc["declarations"][0]["id"] == site["target"]
for name, expected in [("Point", [0, 0, 0, 0, 0]), ("x", [0, 1, 0])]:
    refs = query(records, "--refs", name)["declarations"]
    assert [s["target"] for d in refs for s in d["calls"]] == expected
assert [(e["from"], e["to"], e["sites"]) for e in query(records, "--graph")["edges"]] == [
    (2, 0, 7), (3, 1, 2), (3, 2, 1), (3, 0, 2)
]
assert query(records, "--path", "shift", "Point")["steps"][0]["kind"] == "type"
assert [d["name"] for d in query(records, "--impact", "Point")["declarations"]] == ["Point", "shift", "width"]
assert query(records, "--unreachable")["matched"] == 0
assert query(records, "--cycles")["matched"] == 0

# The label names a member of the nearest constructor. Its value can
# start with a nested call, projection or bare read of the same spelling.
labeled = b"""fn make(x:u64)->Point {
    Point(y: Size(x: x,).x, x // label
        : inc(x),)
}
record Size(x:u64);
record Point(x:u64,y:u64);
fn inc(x:u64)->u64{x}"""
doc = query(labeled, "--external", "--unresolved", "--arguments", "--locals")
make, size, point, inc = doc["declarations"]
assert not doc["unresolved"] and not make["locals"]
assert [(s["kind"], s["name"], s["target"]) for s in make["calls"]] == [
    ("type", "Point", 2), ("call", "Point", 2), ("field", "y", 2), ("call", "Size", 1),
    ("field", "x", 1), ("field", "x", 1), ("field", "x", 2), ("call", "inc", 3)
]
outer, inner, value = [s for s in make["calls"] if "arguments" in s]
assert [labeled[a:b] for a, b in outer["arguments"]] == [b"y: Size(x: x,).x", b"x // label\n        : inc(x)"]
assert labeled[outer["callEnd"]:].startswith(b"\n}")
assert [labeled[a:b] for a, b in inner["arguments"]] == [b"x: x"]
assert [labeled[a:b] for a, b in value["arguments"]] == [b"x"]
refs, = query(labeled, "--arguments", "--refs", "x")["declarations"]
assert refs["calls"] == make["calls"][4:7]
for site, offset in zip(refs["calls"], [labeled.index(b"x: x"), labeled.index(b".x") + 1, labeled.index(b"x //")]):
    assert site["location"]["byte"] == offset and site["location"]["endByte"] == offset + 1
    hit = query(labeled, "--at", str(offset))
    assert hit["cursor"]["kind"] == "reference" and hit["declarations"][0]["id"] == site["target"]
assert query(labeled, "--at", str(labeled.index(b"x,)")))["cursor"]["kind"] == "enclosing"
assert [(e["to"], e["sites"]) for e in query(labeled, "--graph")["edges"]] == [(2, 4), (1, 3), (3, 1)]

# A base is one argument, including the dots. Even a full set of overrides
# keeps the dependency on the base, which can itself be an update or call.
updates = b"""fn move(p:Point,x:u64)->u64 needs{stdout}{
    let q=Point(y: Point(..p,).y, x: x, . // base
        . Point(x: p.x, ..fetch(p),),);
    q.x
}
record Point(x:u64,y:u64[0..=10]);
fn fetch(p:Point)->Point needs{stdout}{print(p.x);p}"""
move, = query(updates, "--arguments", "--locals", "--name", "move")["declarations"]
assert [(s["name"], s["kind"]) for s in move["locals"]] == [("q", "let")]
assert [(s["kind"], s["name"], s["target"]) for s in move["calls"]] == [
    ("type", "Point", 1), ("call", "Point", 1), ("field", "y", 1), ("call", "Point", 1),
    ("field", "y", 1), ("field", "x", 1), ("call", "Point", 1), ("field", "x", 1),
    ("field", "x", 1), ("call", "fetch", 2), ("field", "x", 1)
]
outer, copy, inner, fetch = [s for s in move["calls"] if "arguments" in s]
assert [updates[a:b] for a, b in outer["arguments"]] == [
    b"y: Point(..p,).y", b"x: x", b". // base\n        . Point(x: p.x, ..fetch(p),)"
]
assert [updates[a:b] for a, b in copy["arguments"]] == [b"..p"]
assert [updates[a:b] for a, b in inner["arguments"]] == [b"x: p.x", b"..fetch(p)"]
assert [updates[a:b] for a, b in fetch["arguments"]] == [b"p"]
assert updates[outer["callEnd"]:].startswith(b";") and inner["callEnd"] == outer["arguments"][-1][1]
assert fetch["callEnd"] == inner["arguments"][-1][1]
assert query(updates, "--at", str(updates.index(b"fetch")))["declarations"][0]["name"] == "fetch"
assert query(updates, "--at", str(updates.index(b"..p") + 2))["cursor"]["kind"] == "enclosing"
assert query(updates, "--path", "move", "fetch")["steps"][0]["kind"] == "call"
assert [d["name"] for d in query(updates, "--impact", "fetch")["declarations"]] == ["move", "fetch"]

# On incomplete input both known labels remain navigable. Unknown labels
# never become reads or calls, and the missing base function stays visible.
partial = b"record R(x:u64);fn f(p:R)->R{R(x:1,other:2,x:3,..missing(p))}"
doc = query(partial, "--external", "--unresolved", "--arguments", "--name", "f")
assert [(s["name"], s["target"]) for s in doc["declarations"][0]["calls"]] == [
    ("R", 0), ("R", 0), ("R", 0), ("x", 0), ("x", 0), ("missing", None)
]
assert [s["name"] for s in doc["unresolved"]] == ["missing"]

# An argument label does not turn its value into a type annotation.
# Preserve real annotations inside an expression and skip unknown labels.
partial = b"""record Box(x:u64);
fn make<T>(T:T)->Box{Box(missing: if true {let a:T=T; a} else {T}, x: T)}"""
row, = query(partial, "--external", "--refs", "T")["declarations"]
assert [s["location"]["byte"] for s in row["calls"]] == [partial.index(b"T)"), partial.index(b"T=")]
assert not query(partial, "--external", "--refs", "missing")["matched"]
# Incomplete code must not link the same token twice and create a cycle
# in the incoming reference list when a record and its field share a name.
for fragment in [b"p.X()", b"let p:X(1);"]:
    broken = b"record X(X:u64);fn g(p:X)->u64{" + fragment + b"}"
    assert query(broken, "--impact", "X")["matched"] == 2
# The subject's ok(1) is a constructor, even though a brace follows it.
# The fold accumulator becomes visible after the complete match expression.
fold = b"""record P(x:u64);
fn f(p:P)->u64 {
    (fold i in range(3) with a=match ok(1){ok(n){p} err(e){P(0)}} {P(a.x)}).x
}"""
fn, = query(fold, "--refs", "x")["declarations"]
assert [(s["location"]["byte"], s["target"]) for s in fn["calls"]] == [
    (fold.index(b".x") + 1, 0), (fold.rindex(b".x") + 1, 0)
]
lines = b"""record State(n:u64);
fn total()->u64 needs{stdin}{
    for line, n in lines() {};
    (fold line, n in lines() with state=State(0){State(wrap_add(n,state.n))}).n
}"""
total, = query(lines, "--locals", "--refs", "n")["declarations"]
assert [(s["name"], s["kind"]) for s in total["locals"]] == [
    ("line", "for"), ("n", "for"), ("line", "fold"), ("n", "fold"), ("state", "accumulator")
]
assert [s["target"] for s in total["calls"]] == [0, 0]
# The comma between iteration variables does not start a new argument.
fold_arg = b"fold line, n in lines() with last=0 {n}"
source = b"record Seen(n:u64,ok:bool); fn read()->Seen needs{stdin}{Seen(" + fold_arg + b",true)}"
seen, = query(source, "--arguments", "--name", "read")["declarations"]
constructor, = [site for site in seen["calls"] if site["kind"] == "call"]
assert [source[a:b] for a, b in constructor["arguments"]] == [fold_arg, b"true"]
# A grouped collection source does not call 'in'. A nested call still
# resolves normally, even with the same name as a collection wrapper.
loops = b"""fn bytes(x:bytes)->bytes{x}
fn slice(x:bytes)->bytes{x}
fn f(x:bytes,s:slice)->unit{
    for b in bytes(bytes(x)){};
    for i,b in slice(s){};
    for i,b in (slice(x)){}
}"""
doc = query(loops, "--external", "--unresolved", "--arguments", "--name", "f")
row, = doc["declarations"]
assert not doc["unresolved"]
assert [(s["name"], s["target"], s["location"]["byte"]) for s in row["calls"]] == [
    ("bytes", 0, loops.index(b"bytes(x)")), ("slice", 1, loops.index(b"slice(x)"))]
assert [[loops[a:b] for a, b in s["arguments"]] for s in row["calls"]] == [[b"x"], [b"x"]]
fields = b",".join(f"x{i}:u64".encode() for i in range(8))
assert len(query(b"record R(" + fields + b",);")["declarations"][0]["fields"]) == 8
query(b"record R(" + fields + b",last:bool);", error="field_limit")
# Field locations and constructor arguments stay indexed by source field.
# Physical word limits include one extra tag per option.
options = b"a:option<u64>,b:option<bytes>,c:option<bool>"
seven = b"record R(" + options + b",id:u8);"
eight = b"record R(" + options + b",d:option<u64>);"
enum = b"enum E{Item(R)}"
assert query(seven + enum, "--path", "E", "R")["path"] == [1, 0]
assert len(query(eight)["declarations"][0]["fields"]) == 4
query(eight + enum, error="expected_variant_type")
query(b"record R(" + options + b",d:option<u64>,extra:bool);", error="record_word_limit")
query(b"record R(a:u8,b:u8,c:u8,d:u8,e:u8,f:u8,g:u8,extra:option<bool>);", error="record_word_limit")
generic = b"record R<A,B,C,D>(a:option<D>,b:option<A>,c:option<C>,d:option<B>);"
row, = query(generic, "--calls")["declarations"]
assert [f["type"] for f in row["fields"]] == [f"option<{p}>" for p in "DACB"]
assert [s["name"] for s in row["calls"]] == list("DACB")
query(generic.replace(b");", b",extra:u64);"), error="record_word_limit")
query(b"record R<T,U>(x:option<T>);", error="unused_type_parameter")
query(b"fn f<T>(x:option<T>)->unit{}", error="unused_type_parameter")
query(b"record R(x:option<T>);", error="expected_option_payload")
query(b"record R<T>(x:option<T>=);", error="expected_option_type")
for payload in (b"U", b"Missing", b"slice", b"u8", b"unit"):
    query(b"record R<T>(v:T,x:option<" + payload + b">);", error="expected_option_payload")
query(b"record R(x:option<i64>);", error="unsupported_signed_payload")
query(b"record R(x:option<option<u64>>);", error="expected_option_type")
# The result width and aggregate parameter budget belong to the compiler.
query(seven + enum + b"fn relay(x:result<E,u64>,y:R,z:R)->unit{}")
for source, code in [
    (b"record point(x:u64);", "invalid_record_name"), (b"record P();", "expected_field"),
    (b"record P(x:u64,x:bool);", "duplicate_field"), (b"record P(x u64);", "expected_colon"),
    (b"record P(x:u64)", "expected_semicolon"), (b"record P(x:u64);fn P()->unit{}", "duplicate_declaration")
]:
    query(source, error=code)
# Enum qualifiers and members are independently navigable, even when
# two enums use the same variant spelling. Only constructors have spans.
signals = Path("tools/oindex/examples/signals.oil").read_bytes()
doc = query(signals, "--external", "--unresolved", "--arguments", "--locals")
signal, event, sample, value, entry = doc["declarations"]
assert [(d["kind"], d["name"]) for d in (signal, event)] == [("enum", "Signal"), ("enum", "Event")]
assert [(v["name"], v["type"]) for v in signal["variants"]] == [("Count", "u64"), ("Switch", "bool")]
for d in (signal, event):
    assert signals[d["bodyStart"]:d["end"]].startswith(b"{") and signals[d["end"] - 1] == ord("}")
    assert d["calls"] == []
    for variant in d["variants"]:
        loc = variant["location"]
        assert signals[loc["byte"]:loc["endByte"]] == variant["name"].encode()
        hit = query(signals, "--position", "0", str(loc["line"]), str(loc["column"]))
        assert hit["cursor"]["kind"] == "definition" and hit["cursor"]["owner"] == d["id"]
assert [c["kind"] for c in sample["calls"]] == ["type", "type", "variant", "type", "variant"]
assert [c["kind"] for c in value["calls"]] == ["type", "type", "pattern", "type", "pattern"]
assert [(b["kind"], b["name"]) for b in value["locals"]] == [("pattern", "n"), ("pattern", "on")]
refs = query(signals, "--arguments", "--refs", "Count")["declarations"]
sites = [site for d in refs for site in d["calls"]]
assert [(s["kind"], s["target"]) for s in sites] == [
    ("variant", 0), ("pattern", 0), ("variant", 1), ("pattern", 1)]
for site in sites:
    at = site["location"]["byte"]
    cursor = query(signals, "--at", str(at))
    assert cursor["cursor"]["kind"] == "reference" and cursor["declarations"][0]["id"] == site["target"]
    assert ("arguments" in site) == ("callEnd" in site) == (site["kind"] == "variant")
    if site["kind"] == "variant":
        (a, b), = site["arguments"]
        assert signals[a:b] == (b"3" if site["target"] else b"n") and signals[b:site["callEnd"]] == b")"
assert [(e["from"], e["to"], e["sites"]) for e in query(signals, "--graph")["edges"]] == [
    (2, 0, 5), (3, 0, 5), (4, 0, 1), (4, 2, 1), (4, 3, 1), (4, 1, 4)]
assert [d["name"] for d in query(signals, "--impact", "Signal")["declarations"]] == [
    "Signal", "sample", "value", "main"]
assert query(signals, "--cycles")["matched"] == query(signals, "--unreachable")["matched"] == 0
# A local can shadow the constructor qualifier. The qualified pattern
# still names the enum, and the arm binding hides an outer record.
shadow = b"""enum E { X(u64) } record R(X:u64);
fn f(E:R, p:R)->u64 {match E.X {E.X(p){p.X}}}"""
sites = query(shadow, "--refs", "X")["declarations"][0]["calls"]
assert [(s["kind"], s["target"]) for s in sites] == [("field", 1), ("pattern", 0)]
partial = b"enum E{X(bool)} fn f()->E{E.Unknown(true)}"
assert query(partial, "--refs", "Unknown")["matched"] == 0
assert len(query(partial, "--refs", "E")["declarations"][0]["calls"]) == 2
assert query(b"enum E{E(u64)} fn f()->E{E.E(1)}", "--impact", "E")["matched"] == 2
# The enum itself depends on its record. A pattern binding supplies the
# receiver type only inside its arm, even across a local alias.
events = b"""record Point(x:u64,y:u64);
enum E{Move(Point),Data(bytes),Region(slice),Count(u64),Flag(bool)}
fn read(e:E)->u64{match e{E.Move(p){let a=p;a.x}E.Data(p){len(p)}
E.Region(p){slice_len(p)}E.Count(n){n}E.Flag(b){if b{1}else{0}}}}"""
point, event, read = query(events, "--calls")["declarations"]
assert [v["type"] for v in event["variants"]] == ["Point", "bytes", "slice", "u64", "bool"]
assert [(s["kind"], s["target"]) for s in event["calls"]] == [("type", point["id"])]
assert [(s["kind"], s["name"]) for s in read["calls"] if s["target"] == point["id"]] == [("field", "x")]
hit = query(events, "--at", str(events.rindex(b"Point")))
assert hit["cursor"]["owner"] == event["id"] and hit["declarations"][0]["name"] == "Point"
assert query(events, "--path", "E", "Point")["path"] == [1, 0]
# The guard's nested match and calls resolve with the outer pattern in
# scope. A later same-spelled binding can own another record's field.
guards = b"""record Point(x:u64); record Other(x:u64);
enum Event{Move(Point),Wait(Other)} enum Flag{Move(bool)}
fn positive(n:u64)->bool{n>0}
fn value(e:Event,flag:Flag)->u64{match e{
 Event.Move(p) if match flag{Flag.Move(on) if on{positive(p.x)} Flag.Move(on){on}} {p.x}
 Event.Wait(p) if if p.x==1{true}else{false} {p.x}
 Event.Move(p){p.x}
 Event.Wait(p){p.x}
}}"""
doc = query(guards, "--external", "--unresolved", "--arguments", "--locals")
value = doc["declarations"][-1]
assert not doc["unresolved"]
assert [(b["name"], b["kind"]) for b in value["locals"]] == [
    (name, "pattern") for name in ["p", "on", "on", "p", "p", "p"]]
assert [s["target"] for s in value["calls"] if s["kind"] == "field"] == [0, 0, 1, 1, 0, 1]
patterns = [s for s in value["calls"] if s["kind"] == "pattern"]
assert [s["target"] for s in patterns] == [2, 3, 3, 2, 2, 2]
assert all("arguments" not in s for s in patterns)
assert query(guards, "--path", "value", "positive")["path"] == [5, 4]

# A wildcard has no payload or site. The fold receives the common record
# type only after its entire initializer, including the fallback, ends.
wild = b"""record Point(x:u64);
enum E{N(Point),B(bool)}
fn f(e:E)->u64{let p=fold i in range(1) with p=match e{
 E.N(q) if q.x>1{q} _{Point(2)}
}{Point(wrap_add(p.x,i))};p.x}"""
doc = query(wild, "--external", "--unresolved", "--arguments", "--locals")
row = doc["declarations"][-1]
assert [(b["kind"], b["name"]) for b in row["locals"]] == [
    ("let", "p"), ("fold", "i"), ("accumulator", "p"), ("pattern", "q")]
assert [s["target"] for s in row["calls"] if s["kind"] == "field"] == [0, 0, 0]
assert [s["name"] for s in doc["unresolved"]] == ["wrap_add"]
assert query(wild, "--refs", "_")["matched"] == 0
assert query(wild.replace(b"Point(2)", b"missing()"), "--refs", "x")["declarations"][0]["calls"] == [
    next(s for s in row["calls"] if s["kind"] == "field")]

# The pattern and its payload are out of scope when the fallback passes
# the global callback. A callback parameter of the same name stays local.
wild = b"""enum E{A(u64)}
fn apply(cb:fn(u64)->u64,n:u64)->u64{cb(n)}
fn _(n:u64)->u64{n}
fn f(e:E,borrow s:slice)->u64{
    match e{E.A(_) if _>0{_} _{borrow view=s;apply(_,slice_len(view))}}
}
fn g(e:E,_:fn(u64)->u64)->u64{match e{_{apply(_,_(2))}}}"""
row, = query(wild, "--arguments", "--locals", "--refs", "_")["declarations"]
assert [(b["kind"], b["name"]) for b in row["locals"]] == [("pattern", "_"), ("borrow", "view")]
site, = row["calls"]
assert (site["kind"], site["target"], site["location"]["byte"]) == (
    "callback", 2, wild.index(b"_,slice_len"))
assert query(wild, "--path", "f", "_")["steps"][0]["kind"] == "callback"
assert query(wild, "--path", "g", "_")["path"] == []
for fixture in sorted(Path("tests/wildcards/pass").glob("*.oil")):
    assert query(fixture.read_bytes(), "--external", "--unresolved", "--locals", "--refs", "_")["matched"] == 0
seven = b",".join(f"x{i}:u64".encode() for i in range(7))
assert query(b"record R(" + seven + b");enum E{A(R)}")["matched"] == 2
query(b"record R(" + seven + b",last:bool);enum E{A(R)}", error="expected_variant_type")
variants = b",".join(f"V{i}(u64)".encode() for i in range(8))
assert len(query(b"enum E{" + variants + b",}")["declarations"][0]["variants"]) == 8
query(b"enum E{" + variants + b",Last(bool)}", error="variant_limit")
for source, code in [
    (b"enum lower{A(u64)}", "invalid_enum_name"), (b"enum E{}", "expected_variant"),
    (b"enum E{a(u64)}", "invalid_variant_name"), (b"enum E{A(u64),A(bool)}", "duplicate_variant"),
    (b"enum E{A B}", "expected_comma"), (b"enum E{A()}", "expected_variant_type"),
    (b"enum E{A(result)}", "expected_variant_type"), (b"enum E{A(u64[0..=1])}", "expected_close"),
    (b"enum E{A(E)}", "expected_variant_type"), (b"enum F{A(u64)}enum E{A(F)}", "expected_variant_type"),
    (b"enum E{A(R)}record R(x:u64);", "expected_variant_type"),
    (b"enum E{A(u64) B(bool)}", "expected_comma"), (b"enum E{A(u64),", "expected_identifier"),
    (b"enum E{A(u64)} record E(n:u64);", "duplicate_declaration"),
    (b"enum E{A(u64)} fn E()->unit{}", "duplicate_declaration")
]:
    assert "declarations" not in query(source, "--graph", error=code)
context, = query(b"fn f()->result{let n=try(get());try(n)}", "--external")["declarations"]
assert [site["name"] for site in context["calls"]] == ["get", "try"]
query(b"fn f()->unit needs{args,stdout,args}{}", error="duplicate_effect")
query(b"fn f(" + b",".join(f"x{i}:u64".encode() for i in range(17)) + b")->unit{}", error="parameter_limit")
# Deliberately find a colliding pair and ensure both can be retrieved.
seen = {}
for i in range(65537):
    key = f"func{i}"
    h = 14695981039346656037
    for byte in key.encode():
        h = (h ^ byte) * 1099511628211 & 65535
    if h in seen:
        break
    seen[h] = key
collision = f"fn {key}()->unit{{}} fn {seen[h]}()->unit{{}}".encode()
assert query(collision, "--name", seen[h])["declarations"][0]["id"] == 1
query(collision + f"fn {key}()->unit{{}}".encode(), error="duplicate_declaration")
collision_a, collision_b = key, seen[h]
missing = f"fn foo()->unit{{{collision_a}(); {collision_b}(); {collision_a}()}}".encode()
assert [(g["name"], g["sites"]) for g in query(missing, "--unresolved")["unresolved"]] == [
    (collision_a, 2), (collision_b, 1)
]
calls = b"""fn cost(n:u64)->u64{n}
fn repeat(n:u64)->u64{ cost(cost(n)) }
fn main()->unit needs{stdout}{ print("cost(1)"); // cost()
    if (true) { print(repeat(2)) }
}"""
doc = query(calls, "--calls")
cost, repeat, main = doc["declarations"]
assert cost["calls"] == []
assert [c["target"] for c in repeat["calls"]] == [0, 0]
assert [c["location"]["byte"] for c in repeat["calls"]] == [calls.index(b"cost(cost"), calls.index(b"cost(n))")]
assert [c["name"] for c in main["calls"]] == ["repeat"]
assert query(calls, "--calls", "--name", "repeat")["declarations"] == [repeat]
args_source = b"""fn f()->unit{}
fn main()->unit{
    f( f(), // skip, )
       "x,y", if flag { f(1,2) } else { 9 }, (3 + 4) // end
    );
    other(,5,,); defer(f, 1)
}"""
args_main, = query(args_source, "--external", "--arguments", "--name", "main")["declarations"]
outer, empty, inner, partial, callback = args_main["calls"]
assert [args_source[a:b] for a, b in outer["arguments"]] == [
    b"f()", b'"x,y"', b"if flag { f(1,2) } else { 9 }", b"(3 + 4)"
]
assert args_source[outer["callEnd"]:].startswith(b";\n    other")
assert empty["arguments"] == [] and [args_source[a:b] for a, b in inner["arguments"]] == [b"1", b"2"]
five = args_source.index(b"5")
assert partial["arguments"] == [None, [five, five + 1], None, None]
assert "arguments" not in callback and "callEnd" not in callback
assert query(args_source, "--arguments", "--refs", "f")["declarations"][0]["calls"] == [outer, empty, inner, callback]
assert "arguments" not in repeat["calls"][0]
query(args_source, "--graph", "--arguments", error="usage")
with tempfile.TemporaryDirectory() as folder:
    a, b = Path(folder) / "a", Path(folder) / "b"
    a.write_bytes(b"fn f()->unit{} fn g()->unit{f( 12 +")
    b.write_bytes(b" 34, 56 )}")
    call = query(b"", "--arguments", a, b)["declarations"][1]["calls"][0]
    source = a.read_bytes() + b"\n" + b.read_bytes()
    assert [source[x:y] for x, y in call["arguments"]] == [b"12 +\n 34", b"56"]
    assert call["callEnd"] == len(source) - 1
deep = b"fn f()->unit{" + b"f(" * 8191 + b"x" + b")" * 8191 + b"}"
sites = query(deep, "--arguments")["declarations"][0]["calls"]
assert len(sites) == 8191 and sites[0]["callEnd"] == len(deep) - 1
assert sites[-1]["arguments"] == [[deep.index(b"x"), deep.index(b"x") + 1]]
smoke = query(b"", "--calls", "smoke.oil")
assert smoke["declarations"][1]["calls"][0]["name"] == "cost"
effects = query(b"", "--calls", "--name", "main", "effects.oil")
assert [(c["name"], c["kind"]) for c in effects["declarations"][0]["calls"]] == [
    ("authorize", "defer"), ("deliver", "and_then"), ("fallback", "recover")
]
nested = b"""fn step(n:u64, service:bool)->result{ok(n & 255)}
fn prog()->unit{
    let task = recover(and_then(defer(step, 0), step), step);
    let out = run(task, true);
}"""
assert [c["kind"] for c in query(nested, "--calls")["declarations"][1]["calls"]] == [
    "defer", "and_then", "recover"
]
query(b"fn a()->unit{)}", error="mismatched_delimiter")
query(b"fn a()->unit{(}", error="mismatched_delimiter")
query(b"fn a()->unit{" + b"(" * 8192, error="nesting_limit")
model = query(b"", "--calls", "--name", "Counter", "models/fixed.oil", "models/counter.oil")
counter, = model["declarations"]
assert counter["kind"] == "model"
assert [(f["key"], f["value"]) for f in counter["fields"]][-4:] == [
    ("step", "update"), ("reference", "expected"), ("observe", "visible"), ("invariant", "valid")
]
assert [(c["name"], c["kind"]) for c in counter["calls"]] == [
    (name, "model") for name in ("update", "expected", "visible", "valid")
]
query(b"model Counter{step foo}", error="expected_semicolon")
query(b"model X{}fn y()->unit{}", error="model_must_be_last")
repeat, = query(calls, "--refs", "cost")["declarations"]
assert len(repeat["calls"]) == 2 and repeat["name"] == "repeat"
main, = query(calls, "--refs", "print")["declarations"]
assert len(main["calls"]) == 2 and all(c["target"] is None for c in main["calls"])
assert query(calls, "--refs", "if")["matched"] == 0
assert query(calls, "--refs", "bogus")["matched"] == 0
assert len(query(calls, "--external", "--name", "main")["declarations"][0]["calls"]) == 3
linked = query(b"", "--refs", "deliver", "effects.oil")
assert linked["declarations"][0]["calls"][0]["kind"] == "and_then"
linked = query(b"", "--refs", "update", "models/counter.oil")
assert linked["declarations"][0]["calls"][0]["target"] is None
unknown = b"""fn helper()->unit{defer(job, 1); print("job()"); before()}
fn main()->unit{helper(); print("x"); print("y"); recover(t, job); and_then(t, next)}
fn before()->unit{}
model App{step job; observe show;}"""
doc = query(unknown, "--unresolved")
assert doc["declarations"] == query(unknown)["declarations"]
assert [(g["name"], g["sites"], g["callers"], g["first"]["caller"], g["first"]["kind"])
        for g in doc["unresolved"]] == [
    ("job", 3, 3, 0, "defer"), ("print", 3, 2, 0, "call"),
    ("next", 1, 1, 1, "and_then"), ("show", 1, 1, 3, "model")
]
for group in doc["unresolved"]:
    assert group["first"]["location"]["byte"] == unknown.index(group["name"].encode())
focus = query(unknown, "--external", "--unresolved", "--arguments", "--name", "main")
assert [g["name"] for g in focus["unresolved"]] == ["print", "job", "next"]
assert focus["unresolved"][0]["sites"] == 2 and focus["unresolved"][0]["callers"] == 1
assert focus["unresolved"][1]["first"]["kind"] == "recover"
assert query(unknown, "--unresolved", "--refs", "job")["unresolved"] == doc["unresolved"][:1]
assert query(unknown, "--unresolved", "--refs", "helper")["unresolved"] == []
assert query(unknown, "--unresolved", "--path", "main", "before")["unresolved"][0]["callers"] == 2
assert query(unknown, "--unresolved", "--unreachable")["unresolved"] == []
query(unknown, "--graph", "--unresolved", error="usage")
query(unknown, "--unresolved", "--unresolved", error="usage")
for flags in [[], ["--name", "main"], ["--impact", "set"], ["--deps", "main"]]:
    by_name = {}
    for symbol in query(compiler, "--external", *flags)["declarations"]:
        for site in symbol["calls"]:
            if site["target"] is None:
                by_name.setdefault(site["name"], []).append(symbol["id"])
    actual = query(compiler, "--unresolved", *flags)["unresolved"]
    assert [(g["name"], g["sites"], g["callers"]) for g in actual] == [
        (name, len(ids), len(set(ids))) for name, ids in by_name.items()
    ]
# The compiler uses forward calls as well as calls to earlier functions.
# Check the full graph for recursion, independently of declaration order.
compiler_links = query(compiler, "--calls")["declarations"]
assert query(compiler, "--cycles")["matched"] == 0
for function in compiler_links:
    for call in function["calls"]:
        assert compiler_links[call["target"]]["name"] == call["name"]
        loc = call["location"]
        assert compiler[loc["byte"]:loc["endByte"]] == call["name"].encode()
graph = query(calls, "--graph")
assert graph["edges"] == [
    {"from": 1, "to": 0, "sites": 2, "firstByte": calls.index(b"cost(cost")},
    {"from": 2, "to": 1, "sites": 1, "firstByte": calls.index(b"repeat(2)")}
]
assert query(b"", "--graph")["edges"] == []
query(calls, "--graph", "--name", "cost", error="usage")
expected_edges = {}
for function in compiler_links:
    for call in function["calls"]:
        key = function["id"], call["target"]
        expected_edges.setdefault(key, []).append(call["location"]["combinedByte"])
assert query(compiler, "--graph")["edges"] == [
    {"from": a, "to": b, "sites": len(sites), "firstByte": sites[0]}
    for (a, b), sites in expected_edges.items()
]
def distances(source, mode, root):
    doc = query(source, mode, root)
    return {f["name"]: f["distance"] for f in doc["declarations"]}


assert distances(calls, "--deps", "main") == {"cost": 2, "repeat": 1, "main": 0}
assert distances(calls, "--impact", "cost") == {"cost": 0, "repeat": 1, "main": 2}
assert distances(calls, "--deps", "none") == {}
cycle = b"""fn a()->unit{b(); c()} fn b()->unit{a(); c()} fn c()->unit{c()} fn d()->unit{a()}"""
assert distances(cycle, "--deps", "a") == {"a": 0, "b": 1, "c": 1}
assert distances(cycle, "--impact", "c") == {"a": 1, "b": 1, "c": 0, "d": 2}
assert query(compiler, "--cycles")["cyclicComponents"] == 0
assert query(b"", "--cycles")["declarations"] == []
query(cycle, "--graph", "--cycles", error="usage")
groups = query(cycle, "--calls", "--cycles")
assert groups["cyclicComponents"] == 2
assert [(f["id"], f["component"], f["componentSize"]) for f in groups["declarations"]] == [
    (0, 0, 2), (1, 0, 2), (2, 2, 1)
]
callback_loop = b"fn a()->unit{defer(b, 0)} fn b()->unit{recover(t, a)} model C{step b;}"
assert query(callback_loop, "--cycles")["matched"] == 2
islands = b"""fn shared()->unit{}
fn live()->unit{defer(shared, 0)}
export fn main()->unit{live()}
fn helper()->unit{shared()}
export fn api()->unit{helper()}
fn dead()->unit{other(); shared()}
fn other()->unit{dead()}
fn abandoned()->unit{other()}
fn observe()->unit{api()}
model Demo{observe observe; step missing;}"""
doc = query(islands, "--calls", "--unreachable")
assert [(p["id"], p["name"], p["kind"]) for p in doc["entryPoints"]] == [
    (2, "main", "main"), (4, "api", "export"), (9, "Demo", "model")
]
assert doc["reachable"] == 7 and doc["matched"] == 3
assert [d["name"] for d in doc["declarations"]] == ["dead", "other", "abandoned"]
assert [c["name"] for c in doc["declarations"][0]["calls"]] == ["other", "shared"]
doc = query(cycle, "--unreachable")
assert doc["entryPoints"] == [] and doc["reachable"] == 0 and doc["matched"] == 4
# A library can run tests without a main. Follow calls made only by tests
# while leaving lookalikes and invalid test signatures out of the roots.
suite = b"""fn leaf()->bool{true}
fn helper()->bool{leaf()}
fn test_only()->bool{helper()}
fn test_()->bool{false}
export fn test_export()->bool{true}
fn test()->bool{true}
fn Test_wrong_case()->bool{true}
fn test_arg(x:bool)->bool{x}
fn test_result()->result<bool,u64>{ok(true)}
fn test_io()->bool needs{stdout}{print(1);true}
fn mainly()->unit{}"""
doc = query(suite, "--unreachable")
assert [(p["id"], p["name"], p["kind"]) for p in doc["entryPoints"]] == [
    (2, "test_only", "test"), (3, "test_", "test"), (4, "test_export", "test")
]
assert doc["reachable"] == 5
assert [d["name"] for d in doc["declarations"]] == [
    "test", "Test_wrong_case", "test_arg", "test_result", "test_io", "mainly"]
project = Path("examples/project")
doc = query(b"", "--unreachable", project / "vendor/stock/order.oil",
            project / "src/receipt.oil", project / "src/main.oil")
assert doc["matched"] == 0
assert [(p["name"], p["kind"], p["location"]["file"]) for p in doc["entryPoints"]] == [
    ("test_exact_stock", "test", 0), ("test_shortfall", "test", 1),
    ("main", "main", 2), ("test_remaining", "test", 2)]
assert query(b"", "--unreachable")["matched"] == 0
assert query(b"", "--unreachable", "effects.oil")["matched"] == 0
assert query(b"", "--unreachable", "models/fixed.oil", "models/counter.oil")["entryPoints"][0]["kind"] == "model"
doc = query(compiler, "--unreachable")
roots = [f["id"] for f in compiler_links if f["name"] == "main" or f["exported"]]
assert [p["id"] for p in doc["entryPoints"]] == roots
active = set(roots)
while roots:
    new = {c["target"] for c in compiler_links[roots.pop()]["calls"]} - active
    active.update(new)
    roots.extend(new)
assert doc["reachable"] == len(active)
assert [f["id"] for f in doc["declarations"]] == [f["id"] for f in compiler_links if f["id"] not in active]
# Obtain strongly connected groups independently by closing a relation.
rng = random.Random(5381)
for probability in (0.015, 0.035, 0.055, 0.2):
    ids = range(40)
    edges = [{j for j in ids if rng.random() < probability} for _ in ids]
    source = "".join(f"fn n{i}()->unit{{" + "".join(f"n{j}();" for j in sorted(edges[i])) + "}" for i in ids)
    for k in ids:
        for i in ids:
            if k in edges[i]:
                edges[i].update(edges[k])
    mutually = {i: [j for j in edges[i] if i in edges[j]] for i in ids if i in edges[i]}
    expected = {i: (min(group), len(group)) for i, group in mutually.items()}
    groups = query(source.encode(), "--cycles")
    assert groups["cyclicComponents"] == len(set(expected.values()))
    assert {f["id"]: (f["component"], f["componentSize"]) for f in groups["declarations"]} == expected
# A BFS witness uses the first call site per edge and first source-order
# discovery to break ties. A back edge and a longer detour come first.
routes = b"""fn sink()->unit{}
fn start()->unit{long(); right(); left(); right()}
fn left()->unit{sink()}
fn right()->unit{start(); defer(sink, 0); sink()}
fn long()->unit{left()}
model Top{step start;}"""
route = query(routes, "--calls", "--path", "Top", "sink")
assert route["path"] == [5, 1, 3, 0]
assert [(f["id"], f["distance"]) for f in route["declarations"]] == [(0, 3), (1, 1), (3, 2), (5, 0)]
assert [(s["from"], s["to"], s["kind"], s["location"]["byte"]) for s in route["steps"]] == [
    (5, 1, "model", routes.index(b"start;")), (1, 3, "call", routes.index(b"right();")),
    (3, 0, "defer", routes.index(b"sink,"))
]
assert query(routes, "--path", "right", "right")["path"] == [3]
for src, dst in [("sink", "start"), ("missing", "Top"), ("start", "missing")]:
    doc = query(routes, "--path", src, dst)
    assert doc["path"] == doc["steps"] == doc["declarations"] == []
for args in [("start",), ("start", "1bad"), ("start", "x" * 257), ("?", "left")]:
    query(routes, "--path", *args, error="usage")
doc = query(b"", "--path", "Counter", "update", "models/fixed.oil", "models/counter.oil")
assert doc["steps"][0]["location"]["file"] == 1 and doc["declarations"][0]["location"]["file"] == 0
for mode, root in [("--deps", "main"), ("--impact", "cell"), ("--impact", "set")]:
    seen_ids = {f["id"]: 0 for f in compiler_links if f["name"] == root}
    frontier = list(seen_ids)
    for node in frontier:
        for a, b in expected_edges:
            src, dst = (a, b) if mode == "--deps" else (b, a)
            if node == src and dst not in seen_ids:
                seen_ids[dst] = seen_ids[node] + 1
                frontier.append(dst)
    assert distances(compiler, mode, root) == {compiler_links[i]["name"]: n for i, n in seen_ids.items()}
for offset, kind, result in [
    (calls.index(b"cost") + 2, "definition", ["cost"]),
    (calls.index(b"cost(cost") + 3, "reference", ["cost"]),
    (calls.index(b"cost(cost") + 4, "enclosing", ["repeat"]),
    (calls.index(b'"cost') + 1, "enclosing", ["main"]),
    (calls.index(b"// cost") + 3, "enclosing", ["main"]),
    (calls.index(b"print"), "external", []),
    (calls.index(b"\n"), "outside", []),
    (len(calls), "outside", [])
]:
    doc = query(calls, "--at", str(offset))
    assert doc["cursor"]["kind"] == kind and doc["cursor"]["combinedByte"] == offset
    assert [f["name"] for f in doc["declarations"]] == result
for bad in ["", "-1", "1foo", "2097153"]:
    query(calls, "--at", bad, error="usage")
offset = Path("models/fixed.oil").stat().st_size + 1 + Path("models/counter.oil").read_bytes().index(b"step update") + 5
doc = query(b"", "--at", str(offset), "models/fixed.oil", "models/counter.oil")
assert doc["cursor"]["location"]["file"] == 1 and doc["declarations"][0]["location"]["file"] == 0
# File-local navigation should exactly reproduce combined --at output.
with tempfile.TemporaryDirectory() as folder:
    files = [Path(folder) / f"{i}.oil" for i in range(3)]
    parts = [b"fn warn()->unit{}", 'fn main()->unit{\r\n  print("é"); warn()\n}\n'.encode(), b""]
    for file, part in zip(files, parts):
        file.write_bytes(part)
    for file, offsets in [(0, [3, len(parts[0])]), (1, [0, 17, parts[1].index(b"warn") + 1, len(parts[1])]), (2, [0])]:
        for pos in offsets:
            part = parts[file]
            line, column = part.count(b"\n", 0, pos) + 1, pos - part.rfind(b"\n", 0, pos)
            combined = sum(len(p) + 1 for p in parts[:file]) + pos
            assert query(b"", "--position", str(file), str(line), str(column), *files) == query(
                b"", "--at", str(combined), *files)
    for where in [(3, 1, 1), (1, 1, 19), (1, 5, 1), (2, 1, 2)]:
        query(b"", "--position", *map(str, where), *files, error="invalid_position")
assert query(calls, "--position", "0", "2", "24")["cursor"]["kind"] == "reference"
for where in [("0",), ("0", "0", "1"), ("0", "1", "0"), ("-1", "1", "1"), ("16384", "1", "1")]:
    query(calls, "--position", *where, error="usage")
assert query(b"\n" * 2097152, "--position", "0", "2097153", "1")["cursor"]["combinedByte"] == 2097152
# Names and output values crossing the buffered writer's capacity.
for width in [65535, 65536, 65537]:
    key = "x" * width
    doc = query(f"fn {key}()->unit{{}}".encode())
    assert doc["declarations"][0]["name"] == key
local_source = b"""fn example(x:u64)->unit needs{stdout}{
    let total = fold i in range(4) with sum = 0 { wrap_add(sum, i) };
    for k in range(total) { print(k) };
    match ok(x) { ok(value) { let a = value; print(a) } err(code) { print(code) } };
    print("let bogus = 5")
}"""
local_fn, = query(local_source, "--calls", "--locals")["declarations"]
assert [(b["name"], b["kind"]) for b in local_fn["locals"]] == [
    ("total", "let"), ("i", "fold"), ("sum", "accumulator"), ("k", "for"),
    ("value", "ok"), ("a", "let"), ("code", "err")
]
for binding in local_fn["locals"]:
    loc = binding["location"]
    assert local_source[loc["byte"]:loc["endByte"]] == binding["name"].encode()
assert "locals" not in query(local_source)["declarations"][0]
main, = query(b"", "--locals", "--name", "main", "effects.oil")["declarations"]
assert [b["kind"] for b in main["locals"]].count("ok") == 3
# Vector scans must stop at escaped quotes, control bytes and file ends.
for width in [0, 15, 16, 63, 64, 65535, 65536]:
    body = b'fn f()->bytes{"' + b'k' * width + b'\\"//\xff"} '
    source = body + b'fn after()->unit{}//' + b'x' * width
    loc = query(source)["declarations"][1]["location"]
    assert loc["byte"] == len(body) + 3 and loc["column"] == len(body) + 4
    assert query(source + b"\x00", error="nul")["error"]["byte"] == len(source)
# Exercise full-width token links, declaration IDs and breadth-first queues.
# These structural fixtures intentionally include a self-edge the compiler
# would reject. The index must still terminate on a file under repair.
dense = b"fn f()->unit{" + b"f();" * 131070 + b"}"
doc = query(dense, "--graph")
assert doc["tokens"] == 524288
assert doc["edges"] == [{"from": 0, "to": 0, "sites": 131070, "firstByte": 13}]
assert distances(dense, "--impact", "f") == {"f": 0}
summary = query(dense.replace(b"fn f", b"fn g"), "--unresolved")["unresolved"]
assert len(summary) == 1 and summary[0]["sites"] == 131070 and summary[0]["callers"] == 1
# Late groups exercise the full 19-bit source-order and collision links.
tail = f"{collision_a}();{collision_b}();{collision_a}();".encode()
late = b"fn f()->unit{" + b"x();" * 131067 + tail + b"}"
summary = query(late, "--unresolved")["unresolved"]
assert [(g["name"], g["sites"]) for g in summary] == [("x", 131067), (collision_a, 2), (collision_b, 1)]
query(dense + b";", error="token_limit")
chain = b"fn f0()->unit{}" + b"".join(f"fn f{i}()->unit{{f{i-1}()}}".encode() for i in range(1, 16384))
dist = distances(chain, "--impact", "f0")
assert len(dist) == 16384 and dist["f16383"] == 16383
doc = query(chain, "--path", "f16383", "f0")
assert doc["path"] == list(reversed(range(16384))) and len(doc["steps"]) == 16383
ring = chain.replace(b"{}", b"{f16383()}", 1)
doc = query(ring, "--cycles")
assert doc["matched"] == 16384 and doc["cyclicComponents"] == 1
assert all(f["component"] == 0 and f["componentSize"] == 16384 for f in doc["declarations"])
all_callers = chain.replace(b"{", b"{missing();")
summary = query(all_callers, "--unresolved")["unresolved"]
assert len(summary) == 1 and summary[0]["sites"] == summary[0]["callers"] == 16384
assert query(chain, "--calls", "--name", "f16383")["declarations"][0]["calls"][0]["target"] == 16382
query(chain + b"fn extra()->unit{}", error="declaration_limit")
info = query(b"bad input ignored", "--help")
assert info["coordinates"]["endExclusive"] and info["limits"]["tokens"] == 524288
assert info["limits"]["declarations"] == len(dist)
assert query(b"", "--help", "ignored", error="usage")["error"]["message"] == info["usage"]
print(f"Verified oindex on {command[-1]}")
