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
        if kind in ("function", "model", "record", "enum", "const"):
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
# Calls and forwarded uses of the callback parameter stay local even when
# the argument is a global target of the same spelling in another file.
apply = b"fn apply(f:fn(u64)->u64,x:u64)->u64{f(x)}"
plan("inc", "grow", "function", ["callback", "call", "definition"],
     b"fn main()->unit{let n=relay(@inc,@inc(1));}", apply,
     b"fn relay(inc:fn(u64,)->u64,x:u64)->u64{apply(inc,inc(x))}",
     b"fn @inc(x:u64)->u64{x}")
plan("inc", "step", "parameter", ["definition", "read", "read"],
     b"fn main()->unit{let n=relay(inc,inc(1));}", apply,
     b"fn relay(@inc:fn(u64,)->u64,x:u64)->u64{apply(@inc,@inc(x))}",
     b"fn inc(x:u64)->u64{x}")
capture = apply + b"fn id(y:u64)->u64{y}fn relay(cb:fn(u64)->u64,x:u64)->u64{apply(id,cb(id(x)))}"
query("--rename", "id", "cb", source=capture, error="rename_conflict")
query("--rename", "apply", "cb", source=capture, error="rename_conflict")
query("--rename-at", capture.index(b"cb:"), "apply", source=capture, error="rename_conflict")
query("--rename-at", capture.index(b"cb:"), "some", source=capture, error="reserved_name")
query("--rename-at", capture.rindex(b"x:"), "id", source=capture, error="rename_conflict")
for name in ("id", "cb"):
    query("--rename-at", capture.rindex(name.encode()), "none", source=capture, error="reserved_name")
plan("n", "answer", "let", ["definition", "read"],
     b"fn main()->unit needs{stdout}{let @n:u64=if true{let n=4;n}else{2}; print(@n)}")
# Scalar spellings can also name functions, fields and locals. Preserve
# annotations and unrelated identifiers in the same scope.
plan("u8", "scale", "function", ["definition", "call"],
     b"fn @u8(u8:u8[1..=127])->u8{u8}fn main()->unit{let u8:u8=@u8(7);}")
plan("u16", "count", "field", ["definition", "field", "field"],
     b"record R(tag:u8[1..=127],@u16:u16);fn f(u16:u16)->u16{R(@u16:u16,tag:7).@u16}",
     b"fn main()->unit{let n=f(7);}")
plan("u32", "size", "let", ["definition", "read"],
     b"fn f()->u32{let @u32:u32[1..=7]=3;let n:u32=@u32;n}fn main()->unit{let n=f();}")
plan("i64", "adjust", "function", ["definition", "call"],
     b"fn @i64(i64:i64[-3..=-1])->i64{i64}fn main()->unit{let i64:i64=@i64(-2);}")
plan("i64", "offset", "parameter", ["definition", "read"],
     b"fn f(@i64:i64[-10..=10],x:i64[-1..=1])->i64[-11..=11]{@i64+x}fn main()->unit{let n=f(-2,1);}")
plan("i64", "minimum", "let", ["definition", "read"],
     b"fn main()->unit{let @i64:i64=-9223372036854775808;let copy:i64[-9223372036854775808..=-1]=@i64;}")
plan("i64", "value", "field", ["definition", "field", "field"],
     b"record Sample(@i64:i64[-500..=500],id:u8);fn f(i64:i64[-20..=20])->i64{Sample(id:1,@i64:i64).@i64}",
     b"fn main()->unit{let n=f(-1);}")
plan("i64", "LIMIT", "const", ["definition", "const", "const"],
     b"const @i64:u64=4;fn main()->unit{let n:i64[-4..=0]=-1;let m:u64[0..=@i64]=@i64;}")
plan("u64", "WIDTH", "const", ["definition"] + ["const"] * 4,
     b"const @u64:u64=2;",
     b"fn flip(a:[u64;@u64])->[u64;(@u64-1)+1]{let b:[u64;@u64]=[a[@u64-1],a[0]];b}"
     b"fn main()->unit needs{stdout}{print(flip([1,42])[0])}")
plan("u64", "value", "parameter", ["definition", "read"],
     b"fn first(@u64:u64)->u64{let a:[u64;2]=[@u64,1];a[0]}fn main()->unit{let n=first(42);}")
plan("i8", "delta", "field", ["definition", "field", "field"],
     b"record R(note:option<bytes>,@i8:i8[-128..=-1],ok:option<bool>);"
     b"fn i16(i8:i8[-128..=-1])->i16[-128..=-1]{R(ok:none,@i8:i8,note:none).@i8}",
     b"fn main()->unit{let i32:i32[-128..=-1]=i16(-128);}")
# The declaration, initializer, field/parameter/return/local bounds and
# value reads form one rename. Same-spelled fields and variants stay put.
plan("Count", "Limit", "const", ["definition"] + ["const"] * 8,
     b"const @Count:u64=3;const N:u64[0..=@Count]=@Count;record R(Count:u64[0..=@Count]);enum E{Count(R)}",
     b"fn f(x:u64[0..=@Count])->u64[0..=@Count]{let v:u64[0..=@Count]=x;v}"
     b"fn main()->unit{match E.Count(R(Count:f(@Count))){E.Count(r) if r.Count==@Count{}E.Count(r){}}}")
plan("Count", "Total", "field", ["definition", "field", "field"],
     b"const Count:u64=3;record R(@Count:u64[0..=Count]);fn main()->unit{let n=R(@Count:Count).@Count;}")
conflicts = b"const N:u64=3;record Box<T>(item:T);fn f(v:u64)->u64{let x=N;x}"
for name in ("T", "v", "x", "Box"):
    query("--rename", "N", name, source=conflicts, error="rename_conflict")
query("--rename-at", conflicts.index(b"v:"), "N", source=conflicts, error="rename_conflict")
query("--rename", "N", "Other", source=conflicts + b"const M:u64=Other;", error="rename_conflict")
plan("k", "index", "for", ["definition", "read"],
     b"fn main()->unit needs{stdout}{for @k in range(3){print(@k)};for k in range(2){print(k)}}")
# Both names start at the body. The source may have its own blocks or
# pass a callback with the same spelling as the new iteration variable.
plan("index", "pos", "for", ["definition", "read"],
     b"fn main()->unit needs{stdout}{for @index,item in if true{let index=1;[index,2]}else{[3,4]}"
     b"{for n in [@index,item]{print(n)}}}")
plan("next", "item", "for", ["definition", "read"], apply,
     b"fn next(x:u64)->u64{wrap_add(x,1)}fn main()->unit needs{stdout}{"
     b"for i,@next in [apply(next,40)]{print(wrap_add(i,@next))};for next in [1]{print(next)}}")
plan("next", "step", "function", ["definition", "callback"], apply,
     b"fn @next(x:u64)->u64{wrap_add(x,1)}fn main()->unit needs{stdout}{"
     b"for next in [apply(@next,40)]{print(next)}}")
plan("bytes", "text", "let", ["definition", "read", "read"],
     b'fn main()->unit{let @bytes="hello";for b in bytes(@bytes){};for b in @bytes{}}')
plan("N", "bytes", "const", ["definition", "const"],
     b'const @N:u64=1;fn main()->unit needs{stdout}{for b in bytes("x"){print(@N)}}')
plan("input", "slice", "let", ["definition", "read", "read"],
     b"fn main()->unit needs{native}{let @input=packed_slice(1,2);for i,b in slice(@input){};for b in @input{}}")
plan("bytes", "read", "function", ["definition", "call"],
     b'fn @bytes(x:bytes)->bytes{x}fn main()->unit{for b in bytes("hi"){};for b in (@bytes("hi")){}}')
direct = b'fn source(x:bytes)->bytes{x}fn main()->unit{for i,b in source("a"){}}'
indirect = b'fn show(f:fn(bytes)->bytes)->unit{for b in f("x"){}}'
for name in ("bytes", "slice"):
    query("--rename", "source", name, source=direct, error="rename_conflict")
    query("--rename-at", indirect.index(b"f:"), name, source=indirect, error="rename_conflict")
    wrapper = b"fn f(input:" + name.encode() + b")->unit{for b in " + name.encode() + b"(input){}}"
    query("--rename-at", wrapper.rindex(name.encode()), "text", source=wrapper, error="rename_not_found")
paired = b"fn f()->unit{for i,x in [1,2]{};let y=x;}"
query("--rename-at", paired.index(b"x in"), "i", source=paired, error="rename_conflict")
query("--rename-at", paired.rindex(b"x"), "item", source=paired, error="rename_not_found")
for incomplete in (b"", b"bytes()", b"[1];", b"range(1) trailing"):
    broken = b"fn f()->unit{for x in " + incomplete + b"{}}"
    query("--rename-at", broken.index(b"x"), "n", source=broken, error="invalid_scope")
plan("i", "j", "fold", ["definition", "read"],
     b"fn main()->unit needs{stdout}{print(fold @i in range(2) with a=if true{let i=1;i}else{0}{wrap_add(a,@i)})}")
plan("a", "sum", "accumulator", ["definition", "read"],
     b"fn main()->unit needs{stdout}{print(fold i in range(2) with @a=fold j in range(1) with a=2{a}{wrap_add(@a,i)})}")
plan("v", "value", "some", ["definition", "read"],
     b"fn f(x:option<u64>)->u64{match x{none{0}some(@v){@v}}}fn main()->unit{let n=f(some(1));}")
plan("none", "count", "let", ["definition", "read", "read"],
     b"fn main()->unit{let @none=8;let z=match some(@none){some(n){n}none{@none}};}")
plan("some", "x", "parameter", ["definition", "read"],
     b"fn f(@some:u64)->option<u64>{some(@some)}fn main()->unit{}")
# An optional field's label, the constructor, the arm and the payload
# binding can all use the same spelling in a generic record update.
plan("some", "value", "field", ["definition", "field", "field"],
     b"record Keep<T>(@some:option<u64>,owner:T,none:option<bool>);",
     b"fn patch(k:Keep<u64>,some:u64)->Keep<u64>{Keep(@some:some(some),none:none,..k)}"
     b"fn get(k:Keep<u64>)->u64{match k.@some{some(some){some}none{0}}}"
     b"fn main()->unit{let a=Keep(none,3,some(false));let n=get(patch(a,4));}")
plan("n", "some", "accumulator", ["definition", "read"],
     b"fn f(v:option<u64>)->u64{fold i in range(2) with @n=match v{none{0}some(x){x}}"
     b"{@n}}fn main()->unit{}")
capture = b"fn value(x:u64)->option<u64>{if x==0{none}else{some(x)}}"
query("--rename-at", capture.index(b"x:"), "none", source=capture, error="rename_conflict")
for name in ("some", "none"):
    query("--rename", "value", name, source=capture, error="reserved_name")
    query("--rename-at", capture.index(name.encode()), "new", source=capture, error="rename_not_found")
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

# Select a label by byte in the first file and its definition by position
# in the second. The seeds building oindex predate labeled construction.
plan("width", "span", "field", ["field", "field", "field", "definition"],
     b"fn make(width:u64)->Box{let b=Box(on:true, @width: Size(width:width).width,);"
     b"Box(@width:b.@width,on:b.on)}",
     b"record Size(width:u64); record Box(@width:u64,on:bool);", build=None)
plan("width", "value", "parameter", ["definition", "read", "read"],
     b"record Box(width:u64);fn make(@width:u64)->Box{let b=Box(width:@width);"
     b"Box(width:if true{let width=b.width;width}else{@width})}", build=None)
plan("Box", "Item", "record", ["definition", "call", "call"],
     b"record @Box(Box:u64);fn f(Box:u64)->u64{@Box(Box:@Box(Box:Box).Box).Box}", build=None)
plan("T", "Type", "typeParameter", ["definition", "typeParameter", "typeParameter"],
     b"record R(x:u64);fn f<@T>(T:@T)->R{let a:@T=T;R(x:T)}", build=None)
plan("T", "arg", "parameter", ["definition", "read"],
     b"record R(x:u64);fn f<T>(@T:T)->R{R(x:@T)}", build=None)
plan("inc", "step", "function", ["definition", "call"],
     b"fn @inc(n:u64)->u64{n}record R(inc:u64);fn f(inc:u64)->R{R(inc:@inc(inc))}", build=None)
partial = b"record R(x:u64);fn f(width:u64)->R{R(width:width,x:1)}"
query("--rename-at", partial.index(b"x:"), "width", source=partial, error="rename_conflict")
query("--rename-at", partial.index(b"width:width"), "v", source=partial, error="rename_not_found")
plan("width", "v", "parameter", ["definition", "read"],
     b"record R(x:u64);fn f(@width:u64)->R{R(width:@width,x:1)}", build=None)
query("--rename-at", partial.index(b"width:"), "free", source=partial.replace(b"x:1", b"x:free"),
      error="rename_conflict")

# The same name can be an override, a projection and a bare base. The
# seeds only build the indexer. Exercise the update syntax as index input.
plan("x", "width", "field", ["field", "field", "field", "field", "definition"],
     b"fn shift(x:Point,s:Size)->u64{Point(@x:x.@x,..Point(@x:s.x,..x),).@x}",
     b"record Size(x:u64);record Point(@x:u64);", build=None)
plan("x", "origin", "parameter", ["definition", "read", "read"],
     b"record Point(x:u64);fn shift(@x:Point)->Point{Point(x:@x.x,. // base\n . @x,)}", build=None)
plan("p", "origin", "let", ["definition", "read", "read"],
     b"record R(p:u64);fn f(q:R)->R{let @p=q;R(p:@p.p,..if true{let p=q;p}else{@p})}", build=None)
plan("r", "state", "accumulator", ["definition", "read"],
     b"record R(x:u64);fn f(p:R)->R needs{stdin}{R(..fold line,n in lines() with @r=p {R(x:n,..@r)},)}",
     build=None)
plan("R", "Item", "record", ["definition", "type", "type", "call", "call"],
     b"record @R(R:u64);fn f(R:@R)->@R{@R(R:R.R,..@R(..R))}", build=None)
plan("base", "fetch", "function", ["call", "definition"],
     b"record R(base:u64);fn f(base:R)->R{R(base:base.base,..@base(base),)}",
     b"fn @base(p:R)->R{p}", build=None)
partial = b"record R(x:u64);fn f(width:R)->R{R(width:width.x,..width)}"
query("--rename-at", partial.index(b"x:"), "width", source=partial, error="rename_conflict")
query("--rename-at", partial.index(b"width:width"), "w", source=partial, error="rename_not_found")
plan("width", "w", "parameter", ["definition", "read", "read"],
     b"record R(x:u64);fn f(@width:R)->R{R(width:@width.x,..@width)}", build=None)
query("--rename-at", partial.index(b"width:R"), "free", source=partial.replace(b"..width", b"..free"),
      error="rename_conflict")
query("--rename", "f", "missing", source=partial.replace(b"..width", b"..missing()"), error="rename_conflict")
duplicate = b"record R(x:u64);fn f(p:R)->R{R(x:R(x:1,..p).x,x:2,..p)}"
for cursor in [duplicate.index(b"x:"), duplicate.index(b"x:R"), duplicate.index(b"x:2")]:
    error = query("--rename-at", cursor, "width", source=duplicate, error="rename_conflict")["error"]
    assert error["byte"] == duplicate.index(b"x:2")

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
# A payload's lifetime includes its guard. Nested matches and repeated
# patterns can use the same variant and binding names independently.
plan("p", "point", "pattern", ["definition", "read", "read"],
     b"record P(x:u64);enum E{Move(P)}enum Flag{Move(bool)}",
     b"fn f(e:E,b:Flag)->u64{match e{E.Move(@p) if match b{Flag.Move(k) if k{@p.x>0}"
     b"Flag.Move(k){k}}{@p.x}E.Move(p){p.x}}}"
     b"fn main()->unit{let n=f(E.Move(P(1)),Flag.Move(true));}")
plan("Move", "Step", "variant", ["definition", "pattern", "pattern", "variant"],
     b"enum E{@Move(u64)}enum F{Move(bool)}"
     b"fn f(e:E,b:F)->u64{match e{E.@Move(n) if match b{F.Move(k){k}}{n}E.@Move(n){0}}}"
     b"fn main()->unit{let n=f(E.@Move(3),F.Move(true));}")
plan("x", "distance", "field", ["definition", "field", "field", "field"],
     b"record P(@x:u64);record Q(x:u64);enum E{Move(P),Wait(Q)}",
     b"fn f(e:E)->u64{match e{E.Move(p) if if p.@x==0{false}else{true}{p.@x}"
     b"E.Wait(p) if p.x==1{p.x}E.Move(p){p.@x}E.Wait(p){0}}}fn main()->unit{}")
partial = b"enum E{Move(u64)}fn f(e:E)->u64{match e{E.Move(n) if missing.Move(n){n}E.Move(n){0}}}"
query("--rename-at", partial.index(b"Move"), "Step", source=partial, error="rename_conflict")
query("--rename-at", partial.index(b"n) if"), "missing", source=partial, error="rename_conflict")
broken = b"enum E{Move(u64)}fn f(e:E)->u64{match e{E.Move(n) if n==1}}"
query("--rename-at", broken.index(b"n) if"), "v", source=broken, error="invalid_scope")
broken = b"record P(x:u64);enum E{Move(u64)}fn f(e:E,p:P)->u64{match e{E.Move(p) if p.x==1}}"
query("--rename-at", broken.index(b"x:"), "length", source=broken, error="rename_conflict")

# Only the middle underscore is syntax. Each selector must leave it in
# place, even when the replacement itself is an ordinary underscore.
plan("_", "event", "parameter", ["definition", "read", "read"],
     b"enum E{A(u64)}fn f(@_:E)->E{match @_ {_ {@_}}}fn main()->unit{}")
plan("n", "_", "let", ["definition", "read"],
     b"enum E{A(u64)}fn f(e:E)->u64{let @n=3;match e{E.A(v) if v>0{v} _{@n}}}fn main()->unit{}")
plan("_", "limit", "const", ["definition", "const", "const"],
     b"const @_:u64=4;enum E{A(u64)}",
     b"fn f(e:E)->u64{match e{E.A(n) if n>@_{n} _{@_}}}fn main()->unit{}")
plan("limit", "_", "const", ["definition", "const"],
     b"const @limit:u64=4;enum E{A(u64)}fn f(e:E)->u64{match e{_{@limit}}}fn main()->unit{}")
# A guarded payload survives a nested wildcard. Its sibling can reuse
# the name for a loan, and neither binding hides a later global callback.
plan("_", "count", "pattern", ["definition", "read", "read"],
     b"enum E{A(u64)}fn f(e:E,borrow s:slice)->u64{match e{E.A(@_) if match e{_{@_>0}}{@_}"
     b"_{borrow _=s;slice_len(_)}}}fn main()->unit{}")
plan("_", "view", "borrow", ["definition", "read"],
     b"enum E{A(u64)}fn f(e:E,borrow s:slice)->u64{match e{E.A(_) if _>0{_}"
     b"_{borrow @_=s;slice_len(@_)}}}fn main()->unit{}")
plan("_", "step", "function", ["definition", "callback", "call"],
     apply, b"enum E{A(u64)}fn @_(x:u64)->u64{x}fn f(e:E)->u64{match e{E.A(_) if _>0{_}"
     b"_{apply(@_,@_(1))}}}fn main()->unit{}")
plan("_", "cb", "parameter", ["definition", "read", "read"],
     apply, b"enum E{A(u64)}fn f(e:E,@_:fn(u64)->u64)->u64{match e{_{apply(@_,@_(2))}}}fn main()->unit{}")
# The initializer's match must not start the accumulator's scope.
plan("x", "total", "accumulator", ["definition", "read"],
     b"enum E{A(u64)}fn f(e:E)->u64{fold i in range(1) with @x=match e{E.A(x) if x>0{x}"
     b"_{let x=2;x}}{wrap_add(@x,i)}}fn main()->unit{}")
# Navigation remains scoped in rejected drafts. The fallback sees the
# outer value after the shadowing pattern has gone out of scope.
plan("_", "outer", "parameter", ["definition", "read"],
     b"enum E{A(u64)}fn f(e:E,@_:u64)->u64{match e{E.A(_) if _>0{_} _{@_}}}", build=None)
draft = b"enum E{A(u64)}fn f(e:E,x:u64)->u64{match e{E.A(n) if n>0{x} _{_}}}"
query("--rename-at", draft.index(b"x:"), "_", source=draft, error="rename_conflict")
query("--rename-at", draft.rindex(b"_"), "x2", source=draft, error="rename_not_found")
mixed = b"record R(x:u64);record S(x:u64);enum E{A(R),B(bool)}fn f(e:E,s:S)->u64{match e{E.A(r){r} _{s}}.x}"
query("--rename-at", mixed.index(b"x:"), "y", source=mixed, error="rename_conflict")
query("--rename-at", mixed.rindex(b"x"), "y", source=mixed, error="rename_not_found")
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

# The type inside a variant is a record reference, even if the variant
# has the same spelling. Projections retain the arm's record identity.
plan("Point", "Location", "record", ["definition", "type", "call"],
     b"record @Point(x:u64);enum Event{Point(@Point),Data(bytes),Region(slice)}",
     b"fn main()->unit{let e=Event.Point(@Point(42));}", build=None)
plan("x", "distance", "field", ["definition", "field", "field"],
     b"record Point(@x:u64);record Other(x:u64);enum Event{Move(Point),Wait(Other)}",
     b"fn read(e:Event)->u64{match e{Event.Move(p){let a=p;wrap_add(p.@x,a.@x)}Event.Wait(p){p.x}}}"
     b"fn main()->unit needs{stdout}{print(read(Event.Move(Point(21))))}", build=None)
plan("p", "point", "pattern", ["definition", "read"],
     b"record Point(x:u64);enum Event{Move(Point),Count(u64)}"
     b"fn read(e:Event)->u64{match e{Event.Move(@p){@p.x}Event.Count(p){p}}}"
     b"fn main()->unit needs{stdout}{print(read(Event.Move(Point(42))))}", build=None)
plan("E", "Failure", "typeParameter", ["definition"] + ["typeParameter"] * 3,
     b"fn echo<T,@E>(r:result<T,@E>)->result<T,@E>{let copy:result<T,@E>=r;copy}"
     b"fn main()->unit{let a:result<bool,bytes>=ok(true);let b=echo(a);}", build=None)
plan("T", "Value", "typeParameter", ["definition"] + ["typeParameter"] * 3,
     b"fn unwrap<@T,E>(r:result<@T,E>,fallback:@T)->@T{match r{ok(v){v}err(e){fallback}}}"
     b"fn main()->unit needs{stdout}{let a:result<u64,bytes>=ok(42);print(unwrap(a,0))}", build=None)
plan("T", "value", "parameter", ["definition", "read"],
     b"fn make<T>(@T:T)->result<T,u64>{let r:result<T,u64>=ok(@T);r}fn main()->unit{}", build=None)
partial = b"fn f<T>(r:result<T,Missing>)->T{}"
query("--rename-at", partial.index(b"T,"), "Missing", source=partial, error="rename_conflict")

# Nominal names in either result position are type references, even when
# an ordinary read has the same spelling. Compact locals tokenize >= together.
plan("Head", "Header", "record", ["definition", "type", "type", "type", "call"],
     b"record @Head(tag:u64); enum Fail{Oops(u64)}",
     b"fn pass(Head:u64,h:result<@Head,Fail>)->result<@Head,Fail>{"
     b"let a:result<@Head,Fail>=ok(@Head(Head));a}fn main()->unit{}")
plan("Fail", "Fault", "enum", ["definition", "type", "type", "type", "type"],
     b"enum @Fail{Oops(u64)}",
     b"fn pass(x:result<u64,@Fail>)->result<u64,@Fail>{"
     b"let a:result<u64,@Fail> = err(@Fail.Oops(9));a}fn main()->unit{}")
plan("tag", "kind", "field", ["definition"] + ["field"] * 4,
     b"record Head(@tag:u64);record Bad(tag:u64);",
     b"fn parse()->result<Head,Bad>{ok(Head(3))}"
     b"fn check(x:result<Head,Bad>)->result<u64,Bad>{let a=try x;let b=try parse();ok(a.@tag ^ b.@tag)}"
     b"fn main()->unit needs{stdout}{let x:result<Head,Bad>=parse();"
     b"match x{err(a){print(a.tag)}ok(a){print(a.@tag)}};"
     b"match parse(){ok(a){print(a.@tag)}err(a){print(a.tag)}}}")
plan("code", "number", "field", ["definition", "field", "field"],
     b"record Good(@code:u64);record Bad(code:u64);"
     b"fn next()->result<Good,Bad>{ok(Good(0))}fn prev()->result<Good,Bad>{err(Bad(0))}"
     b"fn joined(b:bool)->result<u64,Bad>{let x=try if b{next()}else{prev()};ok(x.@code)}"
     b"fn main()->unit needs{stdout}{let y=if true{next()}else{prev()};"
     b"match y{ok(x){print(x.@code)}err(x){print(x.code)}}}")
plan("input", "source", "parameter", ["definition", "read"],
     b"fn count(r:result<bool,bytes>,borrow @input:slice)->u64{"
     b"borrow view:slice=@input;slice_len(view)}fn main()->unit{}")
plan("packet", "head", "borrow", ["definition", "read", "read"],
     b"fn main()->unit{borrow @packet=packed_slice(0,1);"
     b"let a=slice_len(@packet);let b=slice_valid(@packet);}")
plan("borrow", "source", "parameter", ["definition", "read"],
     b"fn length(@borrow:slice)->u64{borrow view=@borrow;slice_len(view)}fn main()->unit{}")
plan("u64", "value", "parameter", ["definition", "read"],
     b"fn copy(@u64:u64)->result<u64,bool>{let x:result<u64,bool>=ok(@u64);x}fn main()->unit{}")
for annotation in (b"result<Missing,u64>", b"result<bool,Missing>"):
    query("--rename", "Head", "Missing", source=b"record Head(n:u64);fn f()->" + annotation + b"{}",
          error="rename_conflict")
borrowed = b"fn f(s:slice)->unit{borrow b=s;let n=slice_len(b);}"
query("--rename-at", borrowed.index(b"b="), "s", source=borrowed, error="rename_conflict")
query("--rename-at", borrowed.index(b"borrow"), "v", source=borrowed, error="rename_not_found")

# Record parameters, function parameters and values have separate scopes.
# Different instances of a record share the same field declaration.
plan("T", "Item", "typeParameter", ["definition", "typeParameter", "typeParameter"],
     b"record Pair<@T>(first:@T,second:@T);",
     b"fn copy<T>(p:Pair<T>)->Pair<T>{p}fn main()->unit{let a=copy(Pair(1,2));}")
plan("T", "Value", "typeParameter", ["definition"] + ["typeParameter"] * 3,
     b"record Box<T>(value:T);fn copy<@T>(T:Box<@T>)->Box<@T>{let x:Box<@T>=T;x}"
     b"fn main()->unit{let a=copy(Box(true));}")
plan("Box", "Container", "record", ["definition", "type", "type", "type", "call"],
     b"record @Box<T>(x:T);fn copy<T>(v:@Box<T>)->@Box<T>{let b:@Box<T>=v;b}"
     b"fn main()->unit{let n=copy(@Box(3)).x;}")
plan("x", "item", "field", ["definition"] + ["field"] * 4,
     b"record Box<T>(@x:T);record Other<T>(x:T);",
     b"fn copy<T>(b:Box<T>)->Box<T>{Box(@x:b.@x,..b)}"
     b"fn main()->unit{let x=Other(1).x;let n=copy(Box(x)).@x;let v:Box<bool>=Box(true);let b=v.@x;}")
plan("u64", "n", "parameter", ["definition", "read"],
     b"record Box<T>(x:T);fn f(@u64:u64)->u64{let a:Box<u64>=Box(@u64);a.x}fn main()->unit{}")
partial = b"record Box<T>(x:T);fn read(p:Missing<u64>)->u64{p.x}"
query("--rename-at", partial.index(b"x:"), "item", source=partial, error="rename_conflict")
query("--rename-at", partial.index(b"T"), "Box", source=partial, error="rename_conflict")

# Type parameters, value parameters and adjacent functions can share names.
# The seed compiling the indexer need not itself accept this new syntax.
plan("T", "Value", "typeParameter", ["definition"] + ["typeParameter"] * 3,
     b"fn first<@T,U,>(T:@T,b:U)->@T{let value:@T=T;value}",
     b"fn echo<T>(x:T)->T{x}fn main()->unit{let x=first(true,1);}", build=None)
plan("T", "value", "parameter", ["definition", "read"],
     b"fn echo<T>(@T:T)->T{let y:T=@T;y}", build=None)
plan("first", "left", "function", ["call", "definition", "call"],
     b"fn f()->bool{@first(true,1)}fn @first<T,U>(a:T,b:U)->T{a}",
     b"fn main()->unit{let x=@first(1,true);}", build=None)
generic = b"record Item(x:u64);fn first<T,U>(a:T,b:U,v:Missing)->T{a}"
for new in ("U", "Item", "Missing"):
    query("--rename-at", generic.rindex(b"T"), new, source=generic, error="rename_conflict")
query("--rename", "Item", "U", source=generic, error="rename_conflict")
query("--rename-at", generic.index(b"T"), "value", source=generic, error="invalid_type_parameter")
query("--rename", "U", "Value", source=generic, error="rename_not_found")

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
plan("break", "limit", "function", ["definition", "call"],
     b"fn @break()->u64{3}fn main()->unit{for i in range(@break()){if i==1{break}else{continue}}}",
     build=None)
plan("continue", "value", "parameter", ["definition", "read"],
     b"fn f(@continue:u64)->u64{@continue}fn main()->unit{while true{continue}}", build=None)

sample = b'fn f(a:u64,b:u64)->u64{let c=a; if true {let z=b;z} else {c}} fn g()->unit{print("f");}//f'
for value in ("", "1abc", "a-b", "a.b", "a b", "é", "x" * 257):
    query("--rename", "f", value, source=sample, error="usage")
for value in ("if", "for", "let", "defer", "try", "fn", "true", "print", "wrap_mul", "main", "file_info",
              "break", "continue"):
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
