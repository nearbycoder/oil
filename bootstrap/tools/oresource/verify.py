"""Compare the complete report and exit code on both targets. Run via verify.sh."""

import json
from pathlib import Path
import re
import subprocess
import sys

folder, host, other, emulator, *libs = sys.argv[1:]
tmp = Path(folder)
targets = [(host, [])] + ([(other, [emulator])] if emulator else [])
examples = Path("tools/oresource/examples")
runs = checks = 0


def invoke(cmd, data=b""):
    proc = subprocess.run(cmd, input=data, capture_output=True, timeout=30)
    assert not proc.stderr, (cmd, proc.stderr[:400])
    return proc.returncode, proc.stdout


def check(files):
    global checks
    for arch, prefix in targets:
        compiler = tmp / ("oil" if arch == host else "guest")
        rc, raw = invoke([*prefix, compiler, "check", "--json", *files])
        assert rc == 0 and json.loads(raw)["ok"], (arch, files, raw)
        checks += 1


def run(*args, data=b"", code=0):
    global runs
    results = [invoke([*prefix, tmp / arch, *args], data) for arch, prefix in targets]
    assert all(result == results[0] for result in results)
    rc, raw = results[0]
    assert rc == code, (args, data[:100], rc, raw[:2000])
    runs += 1
    return json.loads(raw)


def token(loc, parts):
    part = parts[loc["file"]]
    a, b = loc["byte"], loc["endByte"]
    assert 0 <= a < b <= len(part)
    assert loc["line"] == 1 + part.count(b"\n", 0, a)
    assert loc["column"] == a - part.rfind(b"\n", 0, a)
    assert loc["combinedByte"] == a + sum(len(x) + 1 for x in parts[:loc["file"]])
    return part[a:b].decode()


def report(files, expected=(), *, data=b"", flags=(), models=73, forwarders=0):
    parts = [Path(f).read_bytes() for f in files] or [data]
    raw = b"\n".join(parts)
    conflicts = sum(code.startswith("use-after-") for code, _, _ in expected)
    unknowns = len(expected) - conflicts
    code = int(bool(conflicts or (unknowns and "--deny-unknown" in flags)))
    doc = run(*flags, *files, data=data, code=code)
    assert doc["schema"] == "oil.resource.v1" and doc["ok"] is True
    assert doc["modeledDeclarations"] == models and doc["forwarders"] == forwarders, doc
    assert len(doc["files"]) == len(parts)
    off = 0
    for f, part, path in zip(doc["files"], parts, files or [None]):
        assert f == {"path": str(path) if path else None, "start": off, "bytes": len(part)}
        off += len(part) + 1
    findings = doc["diagnostics"]
    actual = [(d["code"], d["operation"], d.get("argument")) for d in findings]
    assert actual == list(expected), (actual[:30], list(expected)[:30], parts[-1][:800])
    assert doc["count"] == len(findings) == conflicts + unknowns
    assert doc["status"] == ("conflict" if conflicts else "unknown" if unknowns else "clear")
    assert (doc["conflicts"], doc["unknowns"]) == (conflicts, unknowns)
    for d in findings:
        assert d["kind"] == ("conflict" if d["code"].startswith("use-after-") else "unknown")
        assert d["message"] and token(d, parts) == d["operation"]
        for loc in d.values():
            if isinstance(loc, dict):
                token(loc, parts)
        if "declaration" in d:
            assert token(d["declaration"], parts) == d["operation"]
        if "argument" in d:
            a, b = d["argumentSpan"]
            assert d["combinedByte"] < a < b <= len(raw)
            if "binding" in d:
                assert raw[a:b].strip(b"() ") == token(d["binding"], parts).encode()
        if d["kind"] == "conflict":
            assert {"owner", "origin", "binding", "declaration", "invalidator"} <= d.keys()
            assert token(d["invalidator"], parts) == token(d["invalidatorDeclaration"], parts)
            origin, invalidate, use = d["origin"]["combinedByte"], d["invalidator"]["combinedByte"], d["combinedByte"]
            assert origin < min(invalidate, use)
            assert invalidate < use or raw[:use].rstrip().endswith(b"on_exit")
    return doc


def program(body, expected=(), *, params="", extra="", forwarders=0):
    caller = tmp / 'caller "é".oil'
    caller.write_text(f"""// λ and 🛢 make byte offsets distinct from character counts.
{extra}
fn test({params}) -> result needs {{ native, stdin, stdout }} {{
{body}
}}
fn main() -> unit {{}}
""")
    files = [*libs, caller]
    check(files)
    return report(files, expected, forwarders=forwarders)


for arch, prefix in targets:
    for sample, expected in [("stale", b"4\n4\n116\n"), ("fresh", b"0\n0\n0\n"), ("unknown", b"")]:
        assert invoke([*prefix, tmp / f"{sample}-{arch}"]) == (0, expected)

reset = "use-after-reset"
bad = [(reset, "buf_len", 2), (reset, "own_get", 2), (reset, "region_copy", 3)]
stale = [*libs, examples / "stale.oil"]
doc = report(stale, bad, flags=("--json", "--"))
assert doc["calls"] == 13
parts = [Path(f).read_bytes() for f in stale]
for d, binding, producer, invalidator in zip(doc["diagnostics"], ("saved", "original", "alias"),
                                             ("arena_alloc", "own_alloc", "region_open"),
                                             ("arena_reset", "own_reset", "region_reset")):
    assert token(d["binding"], parts) == binding
    assert token(d["origin"], parts) == producer
    assert token(d["invalidator"], parts) == invalidator
    assert d["file"] == 8 and d["declaration"]["file"] < 8
    owner = d["owner"]["byte"]
    assert d["binding"]["byte"] == parts[-1].index(("let " + binding).encode(), owner) + 4
assert token(doc["diagnostics"][0]["root"], parts) == "arena_new"
assert token(doc["diagnostics"][1]["root"], parts) == "own_new"
assert report([*libs, examples / "fresh.oil"], flags=("--deny-unknown",))["calls"] == 18
unknown = [*libs, examples / "unknown.oil"]
maybe = [("unknown-call", "maybe_replace", 1), ("unknown-outcome", "region_len", 1)]
assert report(unknown, maybe) == report(unknown, maybe, flags=("--deny-unknown", "--json"))

# Reordering files, changing whitespace or presenting one stream preserves
# declaration identity. A changed implementation loses the contract.
report([stale[-1], *reversed(libs)], bad)
report([], bad, data=b"\n".join(parts).replace(b"fn ", b"fn  // trivia\n "))
region = parts[7]
tampered = region.replace(b"_region_replace(owner, true)", b"ok(owner)")
assert tampered != region
spoof = b"fn f(k:u64)->result needs{native}{let x=try region_reset(k);region_len(k)}"
untrusted = [("unknown-api", "region_reset", None), ("unknown-api", "region_len", None)]
report([], untrusted, data=spoof, models=0)
report([], untrusted, data=b"fn region_reset(owner:u64)->result needs{native}{ok(owner)}" + spoof, models=0)
changed = report([], untrusted, data=tampered + spoof, models=0)
assert all("declaration" in d for d in changed["diagnostics"])
report([], [(reset, "region_len", 1)], data=region + spoof, models=13)

arena = "let a=try arena_new(0,128,8);"
table = "let t=try own_new(256,128,8);"
key = "let k=try region_open(0,8);"
buffer = "let h=try arena_alloc(a,8);"
owner = "let h=try own_alloc(t,4);"
alias = "let copy:u64=((h));"
probe = "let v=try region_reset(k);"

# A type separator must not finish a binding. Commas in a literal must
# not change the arity of a resource call or the position of a later key.
for sample in ["tests/native-arrays/window.oil", "tests/array-with/copy.oil"]:
    check([sample])
    assert report([sample], flags=("--deny-unknown",), models=0)["calls"] == 0
doc = program(key + probe + """
let offsets: [u64; WIDTH] = [1, 0,];
region_copy(v, [0, 1][0], v, array_with(offsets, WIDTH - 1, 0)[1], 1)""",
              extra="const WIDTH: u64 = 1 + 1;")
assert doc["calls"] == 3
program(key + "ok(pick([1, 2,], k))", [("unknown-call", "pick", 2)],
        extra="fn pick(a:[u64;2], key:u64)->u64{a[0]}")

# Even an unselected element and a replacement in an unread slot run
# before the enclosing call. Keep all three witnesses in evaluation order.
doc = program(key + probe + """
region_copy(v, [match region_len(k) {ok(n){n} err(e){e}}, 0,][1],
            k, array_with([0, 1], 1, match region_get(k, 0) {ok(n){n} err(e){e}})[0], 1)""",
              [(reset, "region_len", 1), (reset, "region_get", 1), (reset, "region_copy", 3)])
assert doc["calls"] == 5
doc = program(key + "region_len([k, 0,][0])", [("unknown-handle", "region_len", 1)])
begin, end = doc["diagnostics"][0]["argumentSpan"]
assert end - begin == len("[k, 0,][0]")

program(arena + buffer + alias + "let x=try arena_reset((a));buf_clear(a,((copy)))",
        [(reset, "buf_clear", 2)])
program(arena + buffer + "let x=try arena_reset(a);let fresh=try arena_alloc(a,1);buf_len(a,fresh)")
program(arena + buffer + "let b=try arena_new(128,64,2);let x=try arena_reset(b);buf_len(a,h)")
program(arena + "let pending=arena_alloc(a,8);let x=try arena_reset(a);let h=try pending;buf_len(a,h)",
        [(reset, "buf_len", 2)])
program(arena + buffer + alias + "let x=try arena_free(a,copy);buf_len(a,h)",
        [("use-after-free", "buf_len", 2)])
program(arena + buffer + "let x=try arena_close(a);buf_len(a,h)",
        [("use-after-close", "buf_len", 1), ("use-after-close", "buf_len", 2)])
program(arena + buffer + """
let mark=try arena_mark(a);
let after=try buf_snapshot(a,h,0,0,4);
let nested=try arena_mark(a);
let x=try arena_rewind(a,mark);
let keep=buf_len(a,h);
let stale=arena_rewind(a,nested);
let second=arena_rewind(a,mark);
buf_extend(a,h,after,0,0)""",
        [("use-after-rewind", "arena_rewind", 2)] * 2 + [("use-after-rewind", "buf_extend", 3)])

program(table + owner + alias + """
let fresh=try own_move(t,h);
let n=own_len(t,copy);
let x=try own_release(t,fresh);
own_get(t,fresh,0)""", [("use-after-move", "own_len", 2), ("use-after-release", "own_get", 2)])
program(table + owner + """
let loan=try own_borrow_mut(t,h);
let other=loan;
let done=try own_finish(t,other,own_set(t,loan,0,4));
let keep=own_get(t,h,0);
own_get(t,loan,0)""", [("use-after-finish", "own_get", 2)])
program(table + owner + """
let s=try own_scope_new(t);
let s2=try own_scope_new(t);
let a=try own_scope_borrow(t,s,h);
let b=try own_scope_borrow(t,s2,h);
let x=try own_scope_finish(t,s,ok(0));
let keep=own_get(t,b,0);
let ended=own_end(t,a);
own_scope_finish(t,s,ok(0))""",
        [("use-after-finish", "own_end", 2), ("use-after-finish", "own_scope_finish", 2)])
program(table + owner + "let a=try own_borrow(t,h);let x=try own_end(t,a);own_len(t,a)",
        [("use-after-end", "own_len", 2)])
program(table + "let h=try ovec_new(t,8,8);let x=try ovec_reserve(t,h,16);ovec_len(t,h)")
program(table + owner + "let other=try own_new(0,128,8);let x=try own_reset(other);own_len(t,h)")
program(key + "let v=try region_transfer(k);let keep=region_len(v);region_len(k)",
        [("use-after-transfer", "region_len", 1)])
program(key + """
let loan=try region_borrow(k,0,1);
let end=try region_finish(loan,region_get(loan,0));
let keep=region_len(k);
region_len(loan)""", [("use-after-finish", "region_len", 1)])
program(key + "match region_finish(k,err(1)){ok(x){ok(0)}err(e){region_len(k)}}",
        [("unknown-outcome", "region_len", 1)])

program(key + "let expired=try region_finish(k,ok(k));region_len(expired)",
        [("use-after-finish", "region_len", 1)])
program(key + """
let b=try region_open(20,2);
let fresh=try region_finish(k,region_reset(b));
let live=region_len(fresh);
region_len(b)""", [(reset, "region_len", 1)])
program(table + owner + """
let scope=try own_scope_new(t);
let x=try own_scope_borrow_mut(t,scope,h);
let outcome=ok(x);
let dead=try own_scope_finish(t,scope,outcome);
own_get(t,dead,0)""", [("use-after-finish", "own_get", 2)])
program(table + owner + """
let n=try own_reset(t);
let scope=try own_scope_new(t);
own_scope_borrow_mut(t,scope,h)""", [(reset, "own_scope_borrow_mut", 3)])
program(key + probe + "for i in range(3){break;let dead=region_len(k);};region_len(v)")
program(key + probe + "process_exit(0);region_len(k)")
program(key + "for i in range(1){let dead=region_reset(k);};ok(1)")
program(key + "for i,v in [1,2]{let r=region_reset(k);};region_len(k)",
        [("unknown-loop", "region_reset", None), ("unknown-outcome", "region_len", 1)])
program(key + 'for c in bytes("abc"){let r=region_len(k);};region_len(k)')

# Scope, reachability, result tags and observations of the same operation.
program(key + """
let pending=region_reset(k);
let alias=pending;
match (alias) {
    err(e){region_len(k)}
    ok(newer){let keep=region_len(newer);region_len(k)}
}""", [(reset, "region_len", 1)])
program(key + """
let pending=region_reset(k);
let replacement=try pending;
match pending {ok(n){region_len(n)}err(e){region_len(k)}}""")
program(key + """
let op=if flag {
    let fresh=try region_reset(k);
    region_len(k)
} else {region_len(k)};
region_len(k)""", [(reset, "region_len", 1), ("unknown-outcome", "region_len", 1)],
        params="flag:bool")
program(key + """
if false {let r=region_reset(k);} else {let r=region_len(k);};
for i in range(0) {let r=region_reset(k);};
region_len(k)""")
program(key + """
for i in range(n) {let r=region_reset(k);};
region_len(k)""", [("unknown-loop", "region_reset", None), ("unknown-outcome", "region_len", 1)],
        params="n:u64")
program("""
match arena_new(0,64,3) {
    ok(a){
        match arena_alloc(a,2) {
            ok(h){let x=try arena_reset(a);buf_len(a,h)}
            err(code){err(code)}
        }
    }
    err(code){err(code)}
}""", [(reset, "buf_len", 2)])
program("""
if flag {
    let a=try region_open(0,8);
    let copy=a;
    let b=try region_reset(a);
    region_len(copy)
} else {
    let a=try region_open(32,8);
    let copy=a;
    region_len(copy)
}""", [(reset, "region_len", 1)], params="flag:bool")
program("""
let copy=a;
let h=try arena_alloc(copy,1);
let x=try arena_reset(a);
buf_len(copy,h)""", [(reset, "buf_len", 2)], params="a:u64")
program("""
let h=try arena_alloc(a,1);
let x=try arena_reset(b);
buf_len(a,h)""", [("unknown-alias", "buf_len", 2)], params="a:u64,b:u64")
program(key + """
let box=Holder(k);
let y=try region_reset(k);
region_get(box.value,0)""", [("unknown-call", "Holder", 1), ("unknown-handle", "region_get", 1)],
        extra="record Holder(value:u64);")
program(key + probe + """
let text="region_reset(k) region_len(k)";
// region_len(k)
let z=region_put(v,0,k);
region_len(v)""")
program("let fresh=try own_move(t,h);own_get(t,fresh,0)", params="t:u64,h:u64")
program("let done=try arena_close(a);arena_remaining(b)",
        [("unknown-alias", "arena_remaining", 1)], params="a:u64,b:u64")
doc = program(key + "let x=region_reset(k);region_len(k)", [("unknown-api", "region_reset", None)],
              params="region_reset:fn(u64)->u64")
assert doc["diagnostics"][0]["declaration"]["file"] == len(libs)
program(key + "let box=Key.Wrap(k);region_len(k)", [("unknown-call", "Wrap", 1)],
        extra="enum Key{Wrap(u64)}")
program(key + """
let saved=opaque(k);
let x=try region_reset(k);
region_len(saved)""", [("unknown-call", "opaque", 1), ("unknown-handle", "region_len", 1)],
        extra="fn opaque(key:u64)->u64{key}")
program(key + "let v=try rotate(k);region_len(k)", [("unknown-call", "rotate", 1)],
        extra="fn rotate(key:u64)->result needs{native}{let keep=key;region_reset(keep)}")
doc = program("""
let h=try allocate(0,64,3);
let b=try reserve(h,4);
let n=try discard(h);
read_size(h,b)""", [(reset, "read_size", 2)], forwarders=4, extra="""
fn allocate(a:u64,b:u64,c:u64)->result needs{native}{arena_new(a,b,c)}
fn reserve(a:u64,n:u64)->result needs{native}{arena_alloc(a,n)}
fn discard(a:u64)->result needs{native}{arena_reset(a)}
fn read_size(a:u64,h:u64)->result needs{native}{buf_len(a,h)}
""")
d, = doc["diagnostics"]
assert token(d["apiDeclaration"], parts) == "buf_len"
assert token(d["invalidatorApiDeclaration"], parts) == "arena_reset"
program(key + "let v=try reorder(0,k);region_len(k)", [("unknown-call", "reorder", 2)],
        extra="fn reorder(at:u64,key:u64)->result needs{native}{region_get(key,at)}")
program(key + """
let opt:option<u64>=some(1);
let data=Item.Pair(Pair(2));
match data {
    Item.Pair(p) if p.value == 1 {region_len(k)}
    Item.Pair(p) {let v=try region_reset(k);region_len(k)}
    Item.Other(n) {region_len(k)}
}""", [(reset, "region_len", 1)],
        extra="record Pair(value:u64);enum Item{Pair(Pair),Other(u64)}")

# Delayed wrappers run in reverse order. Their spans still point to the
# original calls, including the one registered before a confirmed reset.
cleanup = """
fn reset(k:u64)->unit needs{native}{let _discard_reset=region_reset(k);}
fn inspect(k:u64)->unit needs{native}{let _discard_use=region_len(k);}
"""
doc = program(key + """
on_exit inspect(k);
let x=try region_reset(k);
on_exit inspect(x);
on_exit reset(x);
ok(0)""", [("unknown-outcome", "inspect", 1), (reset, "inspect", 1)],
              extra=cleanup, forwarders=2)
later, earlier = doc["diagnostics"]
assert later["combinedByte"] > earlier["invalidator"]["combinedByte"] > earlier["combinedByte"]
assert later["invalidator"]["combinedByte"] > later["combinedByte"]
assert "invalidatorApiDeclaration" in later and "apiDeclaration" in earlier
assert doc["calls"] == 5
program(key + "on_exit reset(k);on_exit inspect(k);region_len(k)", extra=cleanup, forwarders=2)
program(key + "if true {on_exit reset(k);};region_len(k)",
        [("unknown-outcome", "region_len", 1)], extra=cleanup, forwarders=2)
program(key + "on_exit opaque(k);ok(0)", [("unknown-call", "opaque", 1)],
        extra="fn opaque(key:u64)->unit{let saved=key;}")
eager = "on_exit print(match region_len(k){ok(n){n} err(e){e}});"
program(key + probe + eager + "ok(0)", [(reset, "region_len", 1)])
program(key + eager + probe + "ok(0)")

# The first call argument contains a qualifier comma. The second handle
# remains argument 2, including across guarded and empty patterns.
program(key + """
let n=pick(Pair<u64,bytes>::Missing, k);
let q=Pair<u64,bytes>.Left(k);
match q {
    Pair.Missing if false { ok(0) }
    Pair<u64,bytes>::Missing { ok(1) }
    Pair.Left(v) { region_len(v) }
    _ { ok(2) }
}""", [("unknown-call", "pick", 2), ("unknown-call", "Left", 1),
       ("unknown-handle", "region_len", 1)], extra="""
enum Pair<A,B>{Left(A),Right(B),Missing}
fn pick(q:Pair<u64,bytes>,k:u64)->u64{k}
""")
program(key + probe + """
let message=format(1,8,f"{try region_len(k)}");
print(f"λ {match region_get(k,0) {ok(n){n} err(e){e}}}");
ok(0)""", [(reset, "region_len", 1), (reset, "region_get", 1)])

# Derive all access calls from the library signatures independently of
# the checker. Every handle position must report, no scalar position may.
matrix = []
expected = []
covered = set()
for lib in libs:
    signatures = re.findall(r"^fn ([^_]\w*)\(([^)]*)\) -> result", Path(lib).read_text(), re.M)
    for name, args in signatures:
        types = [s.split(": ")[1] for s in args.split(", ")]
        values = [{"u64": "1", "result": "ok(1)", "bytes": '"x"'}[t] for t in types]
        if name in {"arena_size", "own_size", "ovec_cells"}:
            continue
        covered.add(name)
        # These are checked as successful producers or invalidators in
        # the other cases. None accepts a stale child or region key.
        if name in {"arena_new", "own_new", "own_alloc", "own_scope_new", "ovec_new",
                    "own_reset", "region_open"}:
            continue
        if name.startswith("region_"):
            code = reset
            setup = key + probe
            positions = [1, 3] if name == "region_copy" else [1]
            handle = "k"
        elif name.startswith("arena_") and name not in {"arena_rewind", "arena_free"}:
            code = "use-after-close"
            setup = arena + "let closed=try arena_close(a);"
            positions = [1]
            handle = "a"
        elif name.startswith(("buf_", "arena_")):
            code = reset
            alloc = "let h=try arena_mark(a);" if name == "arena_rewind" else buffer
            setup = arena + alloc + "let n=try arena_reset(a);"
            values[0] = "a"
            positions = {"buf_copy": [2, 4], "buf_extend": [2, 3]}.get(name, [2])
            handle = "h"
        else:
            values[0] = "t"
            code = reset
            alloc = "let h=try ovec_new(t,4,8);" if name.startswith("ovec_") else owner
            setup = table + alloc + "let n=try own_reset(t);"
            positions = [2]
            handle = "h"
            if name in {"own_end", "own_finish"}:
                setup = table + owner + "let r=try own_borrow(t,h);let n=try own_end(t,r);"
                code, handle = "use-after-end", "r"
            if name.startswith("own_scope_"):
                setup = table + owner + "let s=try own_scope_new(t);let n=try own_scope_finish(t,s,ok(0));"
                code, handle = "use-after-finish", "s"
                if name != "own_scope_finish":
                    values[2] = "h"
        for pos in positions:
            values[pos - 1] = handle
            expected.append((code, name, pos))
        matrix.append(f"fn check_{name}()->result needs{{native,stdin,stdout}}{{{setup}{name}({','.join(values)})}}")
assert len(covered) == 73
program("ok(0)", expected, extra="\n".join(matrix))

# Real callers using unwrap helpers require review. No contract is
# inferred from the helper name or a native effect annotation.
for sample in ["lib/arena/examples/manifest.oil", "lib/owned/examples/unique.oil", "lib/regions/upper.oil"]:
    check([*libs, sample])
    doc = run(*libs, sample)
    assert doc["conflicts"] == 0 and doc["unknowns"] > 0
    assert any(d["code"] == "unknown-call" for d in doc["diagnostics"])
assert run("oil.oil")["status"] == "clear"

# Limits and errors must return a single JSON object, never partial findings.
assert "usage" in run("--help")
for code, args, data in [
        ("unknown_option", ["--bogus"], b""),
        ("open", [tmp / "absent"], b""),
        ("nul", [], b"// hi\x00"),
        ("duplicate_declaration", [], b"fn f()->unit{}fn f()->unit{}"),
        ("unclosed_body", [], b"fn f()->unit{"),
        ("expected_array_type", [], b"fn f()->unit{let x:[u64;]=[1];}"),
        ("invalid_binding", [], b"fn f()->unit{let x:[u64;1]=;}"),
        ("binding_limit", [], b"fn f()->unit{" + b"let x=1;" * 65 + b"}"),
        ("resource_limit", [], region + b"fn f()->unit{" + b"region_open(0,8);" * 4097 + b"}"),
        ("diagnostic_limit", [], b"fn f()->unit{" + b"arena_reset(1);" * 8193 + b"}"),
        ("source_limit", [], b" " * 2097153),
]:
    doc = run(*args, data=data, code=2)
    assert not doc["ok"] and doc["error"]["code"] == code, doc

# Cross the 64 KiB output buffer and cover joined group delimiters.
report([], [("unknown-api", "own_reset", None)] * 512,
       data=b"fn f()->unit{" + b"own_reset(1);" * 512 + b"}", models=0)
program(key + probe + "region_len(" + "(" * 100 + "k" + ")" * 100 + ")", [(reset, "region_len", 1)])
print(f"oresource passed {runs} report/exit comparisons, {checks} compiler checks, "
      f"{len(covered)} API contracts and 3 runtime samples on {', '.join(arch for arch, _ in targets)}")
