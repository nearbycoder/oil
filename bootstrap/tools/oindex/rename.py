"""Verify rename plans against marked source and recompile edits with both seeds."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

index, compiler, emulator, cross_index, cross_compiler = sys.argv[1:]
reference = os.environ.get("OIL_REFERENCE")
record_seed = os.environ.get("OIL_SEED")
indexes = [[index]]
compilers = [[compiler]]
if emulator:
    indexes.append([emulator, cross_index])
    compilers.append([emulator, cross_compiler])


def query(*args, source=b"", error=None):
    results = []
    for tool in indexes:
        result = subprocess.run([*tool, *map(str, args)], input=source, capture_output=True, timeout=15)
        assert result.returncode == (2 if error else 0) and result.stderr == b"", (args, result)
        results.append(result.stdout)
    assert len(set(results)) == 1, args
    doc = json.loads(results[0])
    assert doc["schema"] == "oil.index.v1" and doc["ok"] == (error is None), doc
    if error:
        assert doc["error"]["code"] == error and "rename" not in doc, doc
    return doc


def compile_sources(paths, mode):
    images = []
    for seed in compilers:
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "program"
            subprocess.run([*seed, mode, *paths, "-o", dest, "--target", "linux-x64"], check=True, timeout=30)
            images.append(dest.read_bytes())
    assert len(set(images)) == 1, paths
    return images[0]


def check_records(parts, native):
    source = b"\n".join(parts)
    if reference:
        result = subprocess.run([reference, "check", "-", "--json"], input=source,
                                capture_output=True, timeout=15)
        assert result.returncode == 0 and json.loads(result.stdout)["ok"], result
    # The two-binder lines() fixture only targets the hosted language.
    if native and record_seed:
        return subprocess.check_output([record_seed], input=source, timeout=15)


def plan(old, new, kind, roles, *marked, build="build"):
    # An @ marks the first byte of each expected edit, leaving every
    # unmarked occurrence of the same spelling untouched.
    parts = [part.replace(b"@", b"") for part in marked]
    expected = []
    for file, part in enumerate(parts):
        at = 0
        for piece in marked[file].split(b"@")[:-1]:
            at += len(piece)
            assert part.startswith(old.encode(), at)
            expected.append(dict(
                file=file, byte=at, endByte=at + len(old),
                combinedByte=sum(len(p) + 1 for p in parts[:file]) + at,
                line=part.count(b"\n", 0, at) + 1, column=at - part.rfind(b"\n", 0, at),
            ))
    assert len(expected) == len(roles) and roles.count("definition") == 1
    with tempfile.TemporaryDirectory() as folder:
        paths = [Path(folder) / f'part "{i}" é.oil' for i in range(len(parts))]
        for path, part in zip(paths, parts):
            path.write_bytes(part)
        loc = expected[-1]
        doc = query("--rename-position", loc["file"], loc["line"], loc["column"], new, "--", *paths)
        assert doc == query("--rename-at", expected[0]["combinedByte"] + len(old) - 1, new, *paths)
        if kind in ("function", "model", "record", "enum"):
            assert doc == query("--rename", old, new, *paths)
        assert doc["matched"] == 1
        assert doc["rename"] == dict(
            kind=kind, name=old, newName=new, location=expected[roles.index("definition")],
            edits=[dict(kind=r, location=where, newText=new) for r, where in zip(roles, expected)],
        ), doc
        assert [path.read_bytes() for path in paths] == parts
        if build in ("records", "reference"):
            original = check_records(parts, build == "records")
        elif build:
            original = compile_sources(paths, build)
        for edit in reversed(doc["rename"]["edits"]):
            where = edit["location"]
            i, a, b = where["file"], where["byte"], where["endByte"]
            assert parts[i][a:b] == old.encode()
            parts[i] = parts[i][:a] + edit["newText"].encode() + parts[i][b:]
        for path, part in zip(paths, parts):
            path.write_bytes(part)
        if build in ("records", "reference"):
            assert original == check_records(parts, build == "records"), paths
        elif build:
            assert original == compile_sources(paths, build), paths


# A parameter, local, comment, string, longer name and function can all
# contain the same spelling. Calls and bare reads use separate namespaces.
plan("cost", "cost_2", "function", ["definition", "call", "call", "call"],
     b"fn @cost(cost:u64)->u64{cost} // cost()",
     b"",
     'fn costs(cost:u64)->u64{ @cost(@cost(cost)) }\r\n'
     'fn main()->unit needs{stdout}{let cost = 5; print("é cost()");\tprint(@cost(cost))}'.encode())
plan("v", "data", "parameter", ["definition", "read", "read"],
     b"fn v(@v:u64)->u64{ if @v==0 {0} else {@v} }",
     b"fn main()->unit needs{stdout}{let v=1;print(v(v))}")
plan("n", "answer", "let", ["definition", "read"],
     b"fn main()->unit needs{stdout}{let @n:u64=if true{let n=4;n}else{2}; print(@n)}")
plan("k", "index", "for", ["definition", "read"],
     b"fn main()->unit needs{stdout}{for @k in range(3){print(@k)};for k in range(2){print(k)}}")
plan("i", "j", "fold", ["definition", "read"],
     b"fn main()->unit needs{stdout}{print(fold @i in range(2) with a=if true{let i=1;i}else{0}{wrap_add(a,@i)})}")
plan("a", "sum", "accumulator", ["definition", "read"],
     b"fn main()->unit needs{stdout}{print(fold i in range(2) with @a=fold j in range(1) with a=2{a}{wrap_add(@a,i)})}")
for role in ("ok", "err"):
    pattern = b"@v" if role == "ok" else b"v"
    other = b"@v" if role == "err" else b"v"
    plan("v", "payload", role, ["definition", "read"],
         b"fn main()->unit needs{stdout}{match ok(1){ok(%s){print(%s)}err(%s){print(%s)}}}"
         % (pattern, pattern, other, other))
plan("service", "handle", "function", ["definition", "defer", "and_then", "recover"],
     b"fn @service(n:u64, enabled:bool)->result{ok(n & 255)}",
     b"fn main()->unit{let service=1;let p=recover(and_then(defer(@service,service),@service),@service);}")
plan("update", "tick", "function", ["definition", "model"],
     Path("models/fixed.oil").read_bytes().replace(b"fn update", b"fn @update"),
     Path("models/counter.oil").read_bytes().replace(b"step update", b"step @update"), build="model")

# Select the same symbol by definition and by a use in another file.
# Bare reads of Point and x stay separate from types, calls and fields.
plan("Point", "Location", "record", ["definition", "type", "type", "type", "call", "call", "type"],
     b"record @Point(x:u64,y:u64[0..=10],on:bool,); // Point\n",
     b"fn move(p:@Point)->@Point{let next:@Point=@Point(p.x,p.y,p.on);next}\n"
     b"fn other(Point:u64)->u64{@Point(Point,3,false).x}\n"
     b"fn id(p:@Point)->u64{p.x}\nfn main()->unit needs{stdout}{print(other(9))}", build="records")
plan("x", "width", "field", ["definition"] + ["field"] * 8,
     b"record Point(@x:u64,y:u64[0..=10],on:bool); record Size(x:u64,width:u64);",
     b"fn shift(p:Point)->Point{Point(p.@x,p.y,p.on)} // p.x\n"
     b"fn read(x:u64,s:Size)->u64{\n"
     b"    let q:Point=Point(x,5,true); let alias=shift(q);\n"
     b"    let a=Size(q.@x,s.width).x; let b=Point(x,1,false).@x; let c=(alias).@x;\n"
     b"    let d=shift(q).@x; let e=(if q.on {shift(q)} else {alias}).@x;\n"
     b"    fold i in range(2) with acc=q {Point(acc.@x,q.y,q.on)}.@x\n"
     b"}\nfn main()->unit needs{stdout}{print(read(1,Size(3,4)))}", build="records")
plan("x", "value", "parameter", ["definition", "read"],
     b"record Point(x:u64); fn test(@x:u64)->u64{let p:Point=Point(@x); p.x}\n"
     b"fn main()->unit needs{stdout}{print(test(5))}", build="records")
plan("state", "next", "accumulator", ["definition", "read"],
     b"record State(state:u64); fn test(p:State)->u64{"
     b"fold i in range(2) with @state=p {State(@state.state)}.state}\n"
     b"fn main()->unit needs{stdout}{print(test(State(3)))}", build="records")
plan("n", "number", "fold", ["definition", "read"],
     b"record State(n:u64); fn test()->u64 needs{stdin}{"
     b"(fold line,@n in lines() with state=State(0){State(wrap_add(@n,state.n))}).n}", build="reference")
sample = b"record Point(x:u64,y:u64);record Size(x:u64);fn f(p:Point)->u64{p.x}"
query("--rename", "Point", "lower", source=sample, error="invalid_record_name")
query("--rename", "Point", "Size", source=sample, error="rename_conflict")
query("--rename", "x", "width", source=sample, error="rename_not_found")
query("--rename-at", sample.rindex(b"x"), "y", source=sample, error="rename_conflict")
query("--rename-at", sample.rindex(b"x"), "extern", source=sample, error="reserved_name")
partial = sample + b"fn g(p:Missing)->u64{p.x}"
query("--rename", "Point", "Missing", source=partial, error="rename_conflict")
query("--rename-at", partial.rindex(b"x"), "width", source=partial, error="rename_not_found")
query("--rename-at", partial.index(b"x"), "width", source=partial, error="rename_conflict")
capture = sample + b"fn g(p:Missing)->u64{p.width}"
query("--rename-at", sample.index(b"x"), "width", source=capture, error="rename_conflict")
mixed = sample + b"fn g(p:Point,s:Size)->u64{(if true{p}else{s}).x}"
query("--rename-at", mixed.rindex(b"x"), "width", source=mixed, error="rename_not_found")
query("--rename-at", mixed.index(b"x"), "width", source=mixed, error="rename_conflict")
if reference:
    print("Checked record fixtures before and after applying rename plans with the reference compiler")

# Compile edits with both seeds. A same-spelled variant in another enum
# and a same-spelled binding in the next arm must stay unchanged.
plan("record", "enum", "function", ["definition", "call"],
     b"record R(n:u64); enum E{Some(u64)} fn @record()->u64{42}"
     b"fn main()->unit needs{stdout}{print(@record())}")
plan("Signal", "Reading", "enum", ["definition"] + ["type"] * 5,
     b"enum @Signal{Count(u64),Switch(bool)}",
     b"fn value(s:@Signal)->u64{match s{@Signal.Count(n){n}@Signal.Switch(n){if n{1}else{0}}}}"
     b"fn main()->unit needs{stdout}{let s:@Signal=@Signal.Count(5);print(value(s))}")
plan("Count", "Level", "variant", ["definition", "variant", "pattern"],
     b"enum Signal{@Count(u64)} enum Event{Count(u64)}",
     b"fn main()->unit needs{stdout}{match Signal.@Count(2){Signal.@Count(n){print(n)}};"
     b"match Event.Count(5){Event.Count(n){print(n)}}}")
plan("n", "level", "pattern", ["definition", "read"],
     b"enum E{A(u64),B(u64)} fn f(x:u64)->u64{match E.A(x){E.A(@n){@n}E.B(n){n}}}"
     b"fn main()->unit needs{stdout}{print(f(1))}")
enum = b"enum E{A(u64),B(u64)} fn f(x:u64)->E{E.A(x)}"
query("--rename", "E", "lower", source=enum, error="invalid_enum_name")
query("--rename-at", enum.index(b"A"), "lower", source=enum, error="invalid_variant_name")
query("--rename-at", enum.rindex(b"A"), "B", source=enum, error="rename_conflict")
query("--rename-at", enum.index(b"x"), "E", source=enum, error="rename_conflict")
query("--rename", "E", "X", source=enum.replace(b"x", b"X"), error="rename_conflict")
partial = enum + b"fn g()->E{Missing.A(5)}"
query("--rename", "E", "Missing", source=partial, error="rename_conflict")
query("--rename-at", enum.index(b"A"), "Other", source=partial, error="rename_conflict")
query("--rename-at", partial.rindex(b"A"), "Other", source=partial, error="rename_not_found")

# Partial inputs remain navigable, including nested shadowing that a
# compiler will diagnose. Initializers must still resolve in the old scope.
plan("x", "outer", "parameter", ["definition", "read", "read"],
     b"fn f(@x:u64)->u64{if true{let x=@x;x}else{@x}}", build=None)
plan("x", "inner", "let", ["definition", "read"],
     b"fn f(x:u64)->u64{if true{let @x=x;@x}else{x}}", build=None)
plan("n", "outer", "parameter", ["definition", "read", "read"],
     b"fn f(@n:u64)->u64{fold n in range(@n) with a=@n{wrap_add(a,n)}}", build=None)
plan("p", "arg2", "parameter", ["definition", "read"],
     b"use limits; fn f(a:u64[1..=2], @p:u64[0..=9])->u64[0..=9]{let t:u64[0..=9]=@p;t}", build=None)
plan("go", "jump", "function", ["call", "definition", "call"],
     b"fn f()->unit{@go()} fn @go()->unit{@go()}", build=None)
plan("M", "Next", "model", ["definition"], b"fn M2()->unit{} model @M{step M2;}", build=None)
plan("try", "attempt", "function", ["definition", "call"],
     b"fn @try(n:u64)->result{ok(n & 255)} fn f()->result{let x=try(ok(2));@try(x)}", build=None)
plan("range", "bound", "function", ["definition", "call"],
     b"fn @range()->u64{3} fn main()->unit{for i in range(@range()){}}")

sample = b'fn f(a:u64,b:u64)->u64{let c=a; if true {let z=b;z} else {c}} fn g()->unit{print("f");}//f'
for value in ("", "1abc", "a-b", "a.b", "a b", "é", "x" * 257):
    query("--rename", "f", value, source=sample, error="usage")
for value in ("if", "for", "let", "defer", "try", "fn", "true", "print", "wrap_mul", "main", "file_info"):
    query("--rename", "f", value, source=sample, error="reserved_name")
for value in ("g", "f"):
    query("--rename", "f", value, source=sample, error="rename_conflict")
for src, dest in ((b"a:", "b"), (b"c=", "a"), (b"z=", "c"), (b"c=", "z"), (b"a:", "z")):
    query("--rename-at", sample.index(src), dest, source=sample, error="rename_conflict")
for offset in [sample.index(b"fn"), sample.index(b"u64"), sample.index(b"print"),
               sample.index(b'"f"') + 1, sample.index(b"//f") + 2, sample.index(b"if"), len(sample)]:
    query("--rename-at", offset, "new", source=sample, error="rename_not_found")
query("--rename", "main", "other", source=b"fn main()->unit{}", error="reserved_name")
query("--rename", "f", "missing", source=b"fn f()->unit{defer(missing,0)}", error="rename_conflict")
query("--rename", "f", "missing", source=b"fn f()->unit{} model C{step missing;}", error="rename_conflict")
query("--rename-at", 5, "free", source=b"fn f(x:u64)->u64{wrap_add(x,free)}", error="rename_conflict")
query("--rename", "f", "a", source=b"fn f()->unit{}model f{}", error="ambiguous_name")
query("--rename", "M", "a" * 65, source=b"model M{}", error="invalid_model_name")
query("--rename", "missing", "new", source=sample, error="rename_not_found")
query("--rename-position", 1, 1, 1, "n", source=sample, error="invalid_position")
for args in [("--rename",), ("--rename-at", 0), ("--rename-position", 0, 1, 1), ("--calls", "--rename", "f", "x")]:
    query(*args, source=sample, error="usage")
assert query("--rename", "f", "a" * 256, source=sample)["rename"]["newName"] == "a" * 256
# The synthetic replacement and local links must survive the full source
# and token budgets, including a definition in the last few token slots.
tail = b"let x=0;x}"
prefix = b"fn f()->u64{" + b";" * (524288 - 7 - 7)
full = (prefix + tail).rjust(2097152)
doc = query("--rename-at", len(full) - 2, "a" * 256, source=full)
assert doc["tokens"] == 524288
assert [e["location"]["byte"] for e in doc["rename"]["edits"]] == [full.index(b"x"), len(full) - 2]
print(f"Verified scoped rename edits and rebuilt programs with {len(compilers)} seed(s)")
