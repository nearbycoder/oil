"""Run from verify.sh. All generated inputs and executables are private to this run."""

from collections import Counter
from importlib import import_module
from itertools import accumulate
import json
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
ownership = import_module("ownership-probes.programs")
fields = import_module("field-spans.verify")
loans = import_module("loan-records.verify")

folder, host, other, emulator, *bundle = sys.argv[1:]
tmp = Path(folder).resolve()
runners = [(host, [])]
if emulator:
    runners.append((other, [Path(shutil.which(emulator)).resolve()]))
runs = 0
checked = 0


def invoke(exe, *args, cwd=None, data=b""):
    proc = subprocess.run([*exe, *args], cwd=cwd, input=data, capture_output=True, timeout=30)
    assert not proc.stderr, (proc, data[:200])
    return proc.returncode, proc.stdout


def compiler_checks(*args, cwd=None):
    for target, runner in runners:
        code, raw = invoke([*runner, tmp / f"oil-{target}"], "check", "--json", *args, cwd=cwd)
        yield code, json.loads(raw)


def check(*files, cwd=None):
    global checked
    for code, doc in compiler_checks(*files, cwd=cwd):
        assert code == 0 and doc["ok"], (files, doc)
    checked += 1


def run(*args, data=b"", cwd=None, code=0):
    global runs
    outputs = [invoke([*runner, tmp / target], *args, cwd=cwd, data=data)
               for target, runner in runners]
    status, raw = outputs[0]
    if code is None:
        code = int(json.loads(raw)["status"] == "conflict")
    assert status == code, (args, data[:300], status, raw[:2000])
    assert all(item == outputs[0] for item in outputs), (args, data[:300])
    runs += 1
    return json.loads(raw)


def spelling(loc, parts):
    part = parts[loc["file"]]
    a, b = loc["byte"], loc["endByte"]
    assert 0 <= a < b <= len(part), loc
    assert loc["line"] == 1 + part.count(b"\n", 0, a), loc
    assert loc["column"] == a - part.rfind(b"\n", 0, a), loc
    assert loc["combinedByte"] == sum(len(p) + 1 for p in parts[:loc["file"]]) + a, loc
    return part[a:b]


def report(conflicts, unknowns, loans, *, source=None, files=(), cwd=None, flags=()):
    data = b"" if source is None else source.encode()
    parts = [(Path(cwd or ".") / f).read_bytes() for f in files] or [data]
    raw = b"\n".join(parts)
    exit_code = int(bool(conflicts or (unknowns and "--deny-unknown" in flags)))
    doc = run(*flags, *files, cwd=cwd, data=data, code=exit_code)
    assert doc["schema"] == "oil.loan.v1" and doc["ok"] is True, doc
    assert len(doc["files"]) == len(parts)
    off = 0
    for f, part, path in zip(doc["files"], parts, files or [None]):
        assert f == {"path": path, "start": off, "bytes": len(part)}, f
        off += len(part) + 1
    findings = doc["diagnostics"]
    assert doc["conflicts"] == conflicts and doc["unknowns"] == unknowns, (source, doc)
    assert doc["count"] == len(findings) == conflicts + unknowns
    assert doc["loans"] == loans, (source, doc)
    assert doc["status"] == ("conflict" if conflicts else "unknown" if unknowns else "clear")
    assert sum(d["kind"] == "conflict" for d in findings) == conflicts
    def delayed(d):
        return raw[:d["combinedByte"]].rstrip().endswith(b"on_exit")
    ordinary = [d["combinedByte"] for d in findings if not delayed(d)]
    assert ordinary == sorted(ordinary)
    for d in findings:
        assert d["kind"] in ("conflict", "unknown") and d["message"]
        assert (d["kind"] == "conflict") == (d["code"] == "write-during-borrow")
        assert d["evidence"] in ("same-root", "packed-overlap", "unknown")
        assert {"owner", "root", "borrow", "scopeEnd", "accessRoot"} <= d.keys()
        assert spelling(d["scopeEnd"], parts) == b"}"
        assert d["combinedByte"] < d["scopeEnd"]["combinedByte"]
        assert d["borrow"]["combinedByte"] < d["combinedByte"] or delayed(d)
        if d["argument"] is None:
            assert d["argumentSpan"] is None
            site = d.get("effectSite", d)
            if spelling(site, parts) == b"capture_end":
                if "destinationSpan" in d:
                    a, b = d["destinationSpan"]
                    assert spelling(d["accessRoot"], parts) == b"capture_begin"
                    # A helper definition can precede its caller's begin.
                    assert d["accessRoot"]["combinedByte"] < a < b <= len(raw)
                    assert raw[d["accessRoot"]["combinedByte"]:a].strip().endswith(b"(")
                else:
                    assert d["code"] == "unknown-alias"
            elif d["code"] == "unknown-call":
                assert "destinationSpan" not in d and d["evidence"] == "unknown"
            else:
                a, b = d["destinationSpan"]
                assert "effectSite" in d and site["combinedByte"] < a < b <= len(raw)
        else:
            a, b = d["argumentSpan"]
            assert d["combinedByte"] < a < b <= len(raw) and d["argument"] > 0
        for loc in [d, *(v for v in d.values() if isinstance(v, dict))]:
            spelling(loc, parts)
    return findings


def program(source, conflicts, unknowns, loans):
    (tmp / "input.oil").write_text(source)
    check("input.oil", cwd=tmp)
    return report(conflicts, unknowns, loans, source=source)


def strict_case(source, conflicts, unknowns, loans, message=None, *, strict_byte=None):
    findings = program(source, conflicts, unknowns, loans)
    for code, doc in compiler_checks("--strict-borrows", "input.oil", cwd=tmp):
        if message is None:
            assert code == 0 and doc["ok"], (source, doc)
        else:
            assert code == 2 and not doc["ok"], (source, doc)
            error, = doc["diagnostics"]
            assert error["message"] == message, (source, doc)
            expected = findings[0]["byte"] if strict_byte is None else strict_byte
            assert error["byte"] == expected, (source, doc, findings)
    return findings


def examples():
    for target, runner in runners:
        assert invoke([*runner, tmp / f"demo-{target}"]) == (0, b"42\n")
    for paths, counts in [
        (bundle, (0, 0, 0)),
        (["oil.oil"], (0, 0, 0)),
        (["tests/borrows/packet.oil"], (0, 0, 4)),
        (["tests/native-arrays/window.oil"], (0, 0, 0)),
        (["tests/array-with/copy.oil"], (0, 0, 0)),
        (["tests/native-cleanup/lifetimes.oil"], (0, 0, 2)),
        (["tests/native-enums/pass/slices.oil"], (0, 0, 1)),
        ([f"tests/native-enums/pass/imports/{name}.oil" for name in ("types", "readings", "main")], (0, 0, 0)),
        (["tests/native-interpolation/tickets.oil"], (0, 0, 0)),
        (["examples/frames/src/protocol.oil", "examples/frames/src/main.oil"], (0, 0, 3)),
        (["tests/typed/pass/borrow.oil"], (0, 0, 2)),
        (["tests/generics/pass/mixed.oil"], (0, 1, 2)),
        (["lib/snapshot/snapshot.oil", "lib/snapshot/reuse.oil"], (0, 2, 2)),
    ]:
        check(*paths)
        report(*counts, files=paths)
    # Reintroduce the original live overlap and check the cross-file locations.
    bad = tmp / "early-borrow.oil"
    reuse = Path("lib/snapshot/reuse.oil").read_text()
    loan = "    borrow payload = body;\n"
    bad.write_text(reuse.replace(loan, "").replace("    let saved =", loan + "    let saved ="))
    paths = ["lib/snapshot/snapshot.oil", str(bad)]
    issues = report(1, 4, 2, files=paths)
    conflict, = [d for d in issues if d["kind"] == "conflict"]
    parts = [Path(f).read_bytes() for f in paths]
    assert conflict["file"] == 1 and spelling(conflict, parts) == b"slice_put"
    assert spelling(conflict["borrow"], parts) == b"payload"
    check(*paths)
    for code, doc in compiler_checks("--strict-borrows", *paths):
        assert code == 2 and not doc["ok"], doc
        error, = doc["diagnostics"]
        assert error["message"] == "write overlaps borrowed slice", doc
        assert error["file"] == str(bad) and error["byte"] == conflict["byte"], doc
    demo = "tools/oloan/examples/alias.oil"
    check(demo)
    d, = report(1, 0, 1, files=[demo])
    part = Path(demo).read_bytes()
    for field, expected in [("owner", b"observe"), ("root", b"frame"), ("borrow", b"payload"),
                            ("binding", b"alias"), ("accessRoot", b"frame")]:
        assert spelling(d[field], [part]) == expected
    assert spelling(d, [part]) == b"slice_put" and d["evidence"] == "same-root"
    assert part[slice(*d["argumentSpan"])] == b"alias"


def scopes():
    src = """fn main() -> unit needs { native } {
        let s = packed_slice(0, 32);
        let earlier: slice = ((s));
        let middle = subslice((earlier), 2, 10);
        let before = slice_put(s, 5, 1);
        // borrow fake = earlier; slice_put(s, 5, 1)
        let text = "borrow fake = s; slice_put(s, 5, 1)";
        if true {
            borrow loan: slice = (subslice(middle, (2), (3)));
            let later = ((earlier));
            let a = slice_put(s, 4, 1);
            let b = slice_put(later, 5, 1);
            let c = slice_put((subslice(subslice(middle, 1, 5), 3, 1)), 0, 1);
            let d = slice_put(later, 7, 1);
            let e = slice_put(subslice(s, 0, 4), 3, 1);
            if true {
                borrow inside = later;
                let f = slice_put(middle, 2, 1);
            };
            let g = slice_put(middle, 2, 1);
        } else {
            let loan = s;
            let h = slice_put(loan, 5, 1);
        };
        let after = slice_put(s, 5, 1);
    }"""
    found = program(src, 5, 0, 2)
    raw = src.encode()
    assert [spelling(d["borrow"], [raw]) for d in found] == [b"loan"] * 3 + [b"inside", b"loan"]
    assert [spelling(d["binding"], [raw]) for d in found] == [
        b"s", b"later", b"middle", b"middle", b"middle"]
    assert raw[slice(*found[2]["argumentSpan"])] == b"(subslice(subslice(middle, 1, 5), 3, 1))"

    # Only the write after the selected initializer runs under this loan.
    src = """fn main()->unit needs{native}{
        let s=packed_slice(0,4);
        borrow v=if true { let before=slice_put(s,0,3); s } else { s };
        let a=slice_put(s,0,4);
    }"""
    d, = strict_case(src, 1, 0, 1, "cannot write to slice while borrowed")
    assert d["byte"] == src.rindex("slice_put") and d["evidence"] == "same-root"
    src = """fn f(s:slice,t:slice)->result needs{native}{
        borrow original=s;
        borrow other=t;
        slice_put(s,0,7)
    }
    fn main()->unit{}"""
    d, = program(src, 1, 0, 2)
    assert spelling(d["borrow"], [src.encode()]) == b"original"
    for source in ("s", "slice(s)", "packed_slice(12,3)", "range"):
        src = f"""fn main()->unit needs{{native}}{{
            let s=packed_slice(12,3);
            let range=s;
            for i,v in {source} {{ let conflict=packed_set(14,v); }};
            let outside=packed_set(14,0);
            for item in [3,4] {{let other=packed_set(14,item);}};
        }}"""
        hit, = program(src, 1, 0, 1)
        assert spelling(hit["borrow"], [src.encode()]) == b"for"
        assert hit["byte"] == src.index("packed_set")
    program("""fn borrow(borrow:slice)->unit needs{native}{
        let shadow=borrow;
        for i in range(2) {
            borrow first=subslice(shadow,i,1);
            let a=slice_put(borrow,i,7);
        };
        while false { borrow second=borrow; let b=slice_put(shadow,0,7); break; };
        let c=slice_put(shadow,1,7);
    }
    fn main()->unit needs{native}{let borrow=packed_slice(8,8); borrow(borrow)}""", 2, 0, 2)
    program("""enum Item { Data(slice), Count(u64) }
    fn main()->unit needs{native}{
        let s=packed_slice(0,4);
        let value=fold i in range(3) with acc=if true{s}else{s} {
            borrow v=acc;
            let a=slice_put(acc,i,12);
            acc
        };
        match Item.Data(value) {
            Item.Data(data) { borrow v=data; let a=slice_put(data,0,7); }
            Item.Count(count) { let b=slice_put(value,count,7); }
        };
        match ok(1) {
            ok(n){ borrow v=value; let a=slice_put(value,n,7); }
            err(code){ let a=slice_put(value,code,7); }
        };
        let b=slice_put(value,1,7);
    }""", 3, 0, 3)
    program("""record Point(x:u64);
    fn main()->unit needs{native}{
        let s=packed_slice(0,4);
        borrow a=s;
        let n=Point(x:0);
        let p=Point(x:match slice_put(s,0,5){ok(k){k} err(e){e}},..n);
    }""", 1, 0, 1)
    # The compiler itself rejects a write through the view. Still explain
    # the underlying root when inspecting an incomplete program.
    report(1, 0, 1, source="fn f(borrow data:slice)->result{let r=data; slice_put(r,1,2)}")


def calls():
    left = """// π and a tab in the next line exercise byte columns.\r
fn main()->unit needs{native}{
    let s=packed_slice(16,8);
    let saved=subslice(s,0,5);
    borrow view=s;
    let a=read(view);
    let b=read(s);
    let c=slice_get(saved,0);
    let d=slice_valid(subslice(view,0,2));
    let e=slice_len(view);
    let title="κ";\tpass(1,view,(saved));
    pass(2,s,packed_slice(24,1))
}"""
    right = """fn pass(n:u64,borrow ro:slice,dest:slice)->unit needs{native}{
        let w=slice_put(dest,0,n);
    }
    fn read(borrow x:slice)->u64{slice_len(x)}"""
    paths = ['-first "file".oil', "helper.oil"]
    for path, text in zip(paths, [left, right]):
        (tmp / path).write_bytes(text.encode())
    check("./" + paths[0], paths[1], cwd=tmp)
    results = report(1, 2, 3, files=paths, cwd=tmp, flags=("--json", "--"))
    assert results == report(1, 2, 3, files=paths, cwd=tmp, flags=("--deny-unknown", "--"))
    d, write, second = results
    parts = [left.encode(), right.encode()]
    assert spelling(d, parts) == b"pass" and d["argument"] == 3
    assert d["code"] == "unknown-call" and d["evidence"] == "same-root"
    assert d["parameter"]["file"] == 1 and spelling(d["parameter"], parts) == b"dest"
    assert parts[0][slice(*d["argumentSpan"])] == b"(saved)"
    assert write["byte"] == d["byte"] and write["evidence"] == "same-root"
    assert write["accessRoot"] == d["root"] and write["binding"] == d["parameter"]
    assert spelling(write["effectSite"], parts) == b"slice_put"
    assert b"\n".join(parts)[slice(*write["destinationSpan"])] == b"dest"
    assert second["code"] == "unknown-alias" and spelling(second["borrow"], parts) == b"ro"
    assert second["evidence"] == "unknown"
    src = """fn keep(s:slice)->slice{s}
    fn main()->unit needs{native}{
        let s=packed_slice(16,4);
        let alias=keep(s);
        borrow v=s;
        let a=slice_put(alias,0,1);
        let b=slice_put(keep(s),1,1);
    }"""
    a, b, call = program(src, 0, 3, 1)
    assert a["code"] == b["code"] == "unknown-alias" and call["code"] == "unknown-call"
    assert spelling(a["accessOrigin"], [src.encode()]) == b"keep"
    program("""fn make()->slice{packed_slice(0,2)}
        fn main()->unit needs{native}{
            let s=make(); let copy=s; borrow v=copy; let a=slice_put(s,0,1);
        }""", 1, 0, 1)
    missing = "fn f(p:slice)->unit{borrow v=p; external(0,subslice(p,0,1),p)}"
    one, two = report(0, 2, 1, source=missing)
    assert [one["argument"], two["argument"]] == [2, 3] and "parameter" not in one
    assert one["code"] == two["code"] == "unknown-call"
    src = """fn keep(s:slice)->slice{s}
    fn main()->unit needs{native}{
        let s=packed_slice(0,4);
        borrow v=keep(s);
        let a=slice_put(s,0,1);
    }"""
    d, = program(src, 0, 1, 1)
    assert spelling(d["borrowOrigin"], [src.encode()]) == b"keep"


def arrays():
    # Every element runs, including a projected-away element, a replaced
    # element and a replacement whose slot is never read.
    rejected = "cannot write to slice while borrowed"
    for expr in ("[row[0], VALUE,][0]",
                 "array_with([row[0], VALUE], N-1, 7)[N-1]",
                 "array_with(row, N-1, VALUE,)[0]"):
        src = """const N:u64=1+1;
        fn read(row:[u64;N],borrow src:slice)->u64{wrap_add(row[0],slice_len(src))}
        fn f(s:slice)->u64 needs{native}{
            let alias=s;
            borrow v=s;
            let row:[u64;(N+1)-1]=[slice_len(v),read([0,1,],v)];
            EXPR
        }
        fn main()->unit{}""".replace("EXPR", expr)
        src = src.replace("VALUE", "match slice_put(alias,0,1){ok(n){n}err(e){e}}")
        d, = strict_case(src, 1, 0, 2, rejected)
        assert d["byte"] == src.index("slice_put") and d["evidence"] == "same-root"
        assert d["binding"]["byte"] == src.index("alias") and d["root"] == d["accessRoot"]
        strict_case(src.replace("slice_put(alias,0,1)", "slice_get(v,0)"), 0, 0, 2)

    # A loan inside one element expires before evaluating its sibling.
    src = """fn f(s:slice)->u64 needs{native}{
        let a=[
            if true {
                borrow v=s;
                let row:[u64;1]=[match slice_put(s,0,1){ok(n){n}err(e){e}}];
                row[0]
            } else {0},
            match slice_put(s,1,2){ok(n){n}err(e){e}}
        ];
        a[1]
    }
    fn main()->unit{}"""
    d, = strict_case(src, 1, 0, 1, rejected)
    assert d["scopeEnd"]["byte"] == src.index("} else")

    # User functions and callbacks can shadow array_with. Commas in the
    # first argument must not shift the slice or its corresponding formal.
    rejected = "cannot pass borrowed source to mutable parameter"
    src = """fn f(s:slice)->u64{borrow v=s; array_with([slice_len(v),1,],(s),0)}
        fn array_with(row:[u64;2],dst:slice,x:u64)->u64{row[1]}
        fn main()->unit{}"""
    d, = strict_case(src, 0, 1, 1, rejected)
    assert d["argument"] == 2 and src[slice(*d["argumentSpan"])] == "(s)"
    assert d["parameter"]["byte"] == src.index("dst") and d["evidence"] == "same-root"
    strict_case(src.replace("dst:slice", "borrow dst:slice"), 0, 0, 2)
    src = """fn f(s:slice,array_with:fn(u64,slice)->u64)->u64{
        borrow v=s;
        array_with([0,1][0],s)
    }
    fn main()->unit{}"""
    d, = strict_case(src, 0, 1, 1, rejected)
    assert d["argument"] == 2 and d["parameter"]["byte"] == src.index("array_with:")

    # The third argument still bounds the write after an indexed literal.
    src = """fn main()->unit needs{native}{
        let s=packed_slice(8,1);
        borrow v=s;
        let empty=packed_copy(8,[0,1][1],0);
        let one=packed_copy(8,[0,1][1],1);
    }"""
    d, = strict_case(src, 1, 0, 1, "write overlaps borrowed slice")
    assert d["byte"] == src.rindex("packed_copy") and d["evidence"] == "packed-overlap"


def callbacks():
    rejected = "cannot pass borrowed source to mutable parameter"
    src = """fn apply(f:fn(slice)->slice,x:slice)->slice{borrow view=x; f(x)}
        fn main()->unit{}"""
    d, = strict_case(src, 0, 1, 1, rejected)
    assert report(0, 1, 1, source=src, flags=("--deny-unknown",)) == [d]
    assert d["code"] == "unknown-call" and d["evidence"] == "same-root"
    assert spelling(d, [src.encode()]) == spelling(d["parameter"], [src.encode()]) == b"f"
    assert d["parameter"]["byte"] == src.index("f:fn")

    # The parameter shadows a global function with a different signature.
    # A trailing comma and non-slice arguments must preserve the positions.
    src = """fn read(borrow a:slice)->u64{slice_len(a)}
        fn apply(read:fn(u64,slice,bool,slice,)->u64)->u64 {
            let s=packed_slice(8,4);
            let t=packed_slice(12,4);
            borrow v=s;
            read(0,t,true,(s))
        }
        fn main()->unit{}"""
    d, = strict_case(src, 0, 1, 2, rejected)
    assert d["argument"] == 4 and src[slice(*d["argumentSpan"])] == "(s)"
    assert d["parameter"]["byte"] == src.index("read:fn")
    strict_case(src.replace("true,(s)", "true,(t)"), 0, 0, 2)

    # A callback result is a slice even without an annotation on the let.
    # Its relationship to the input is unknown without the target body.
    src = """fn discard<T>(x:T)->unit{}
        fn apply(f:fn(slice)->slice,x:slice)->unit needs{native}{
            let y=f(x); let z=y; borrow v=x;
            let w=slice_put(z,0,1); discard(z)
        }
        fn main()->unit{}"""
    a, b = strict_case(src, 0, 2, 1, "cannot write to slice while borrowed")
    assert [a["code"], b["code"]] == ["unknown-alias", "unknown-call"]
    assert all(d["accessOrigin"]["byte"] == src.index("f(x)") for d in (a, b))
    for name in ("subslice", "packed_slice"):
        shadowed = src.replace("f:fn", name + ":fn").replace("f(x)", name + "(x)")
        a, b = strict_case(shadowed, 0, 2, 1, "cannot write to slice while borrowed")
        assert all(spelling(d["accessOrigin"], [shadowed.encode()]) == name.encode() for d in (a, b))


def guards():
    rejected = "cannot write to slice while borrowed"
    enum = "enum Item { Data(slice), Count(u64) }\n"
    src = enum + """fn main()->unit needs{native}{
        let s=packed_slice(16,8);
        let item:Item=Item.Data(subslice(s,2,3));
        let alias=(item);
        borrow v=subslice(s,3,1);
        match alias {
            Item.Data(x) if match slice_put(x,1,7) {ok(n){true} err(e){false}} {
                let y=x; let w=slice_put(y,1,8);
            }
            Item.Data(x) if slice_valid(x) {let w=slice_put(x,0,9);}
            Item.Data(x) {let w=slice_put(x,1,10);}
            Item.Count(n) {}
        };
    }"""
    first, second, last = strict_case(src, 3, 0, 1, rejected)
    assert all(d["evidence"] == "same-root" and d["root"] == d["accessRoot"]
               for d in (first, second, last))
    assert [spelling(d["binding"], [src.encode()]) for d in [first, second, last]] == [b"x", b"y", b"x"]
    assert first["binding"]["byte"] != last["binding"]["byte"]

    # The match keeps the precise payload span even through a guard.
    src = enum + """fn main()->unit needs{native}{
        let s=packed_slice(16,4);
        borrow v=s;
        match Item.Data(packed_slice(19,2)) {
            Item.Data(d) if slice_valid(d) {let w=slice_put(d,0,1);}
            Item.Data(d) {let w=slice_put(d,1,2);}
            Item.Count(n) {}
        }
    }"""
    d, = strict_case(src, 1, 0, 1, "write overlaps borrowed slice")
    assert d["evidence"] == "packed-overlap"
    strict_case(src.replace("19,2", "20,2"), 0, 0, 1)

    # The outer payload survives a nested guard. Neither its binding nor
    # its local loan leaks to the sibling arm or beyond the match.
    src = enum + """fn main()->unit needs{native}{
        let s=packed_slice(0,4);
        match Item.Data(s) {
            Item.Data(d) if match Item.Count(1) {
                Item.Count(k) if k!=0 {slice_valid(d)}
                Item.Count(n) {false}
                Item.Data(other) {false}
            } {
                borrow v=d;
                let w=slice_put(d,0,1);
            }
            Item.Data(d) {let w=slice_put(d,0,2);}
            Item.Count(n) {}
        };
        let w=slice_put(s,0,3);
    }"""
    d, = strict_case(src, 1, 0, 1, rejected)
    assert spelling(d["root"], [src.encode()]) == b"s"
    assert d["binding"]["byte"] == src.index("d) if match")

    src = enum + """fn change(item:Item,s:slice)->unit needs{native}{
        borrow v=s;
        match item {
            Item.Data(d) if slice_valid(d) {let w=slice_put(d,0,1);}
            Item.Data(d) {}
            Item.Count(n) {}
        }
    }
    fn main()->unit{}"""
    d, = strict_case(src, 0, 1, 1)
    assert d["code"] == "unknown-alias" and d["accessOrigin"] == d["binding"]

    src = enum + """fn visit(item:Item,s:slice,test:fn(slice)->bool)->unit{
        borrow v=s;
        match item {
            Item.Data(d) if test(d) {}
            Item.Data(d) {}
            Item.Count(n) {}
        }
    }
    fn main()->unit{}"""
    d, = strict_case(src, 0, 1, 1)
    assert d["code"] == "unknown-call" and d["accessOrigin"] == d["binding"]
    assert spelling(d["parameter"], [src.encode()]) == b"test"

    # More than 64 sibling guards can share the same local slot.
    src = enum + "fn visit(item:Item)->unit{match item {" + (
        "Item.Data(d) if slice_valid(d) {}" * 70
    ) + "Item.Data(d) {} Item.Count(n) {}}} fn main()->unit{}"
    strict_case(src, 0, 0, 0)


def ranges():
    # Exhaustively compare literal subviews and single-byte stores over
    # a six-byte frame, including empty, adjacent and nested intervals.
    cases = []
    expected = []
    for start in range(7):
        for length in range(7 - start):
            for i in range(6):
                name = f"case_{start}_{length}_{i}"
                cases.append(f"""fn {name}(s:slice)->result needs{{native}}{{
                    let pre=subslice(s,1,6);
                    borrow v=subslice(pre,{start},{length});
                    slice_put(subslice(s,{i+1},1),0,42)
                }}""")
                if start <= i < start + length:
                    expected.append(name.encode())
    src = "\n".join([*cases, "fn main()->unit{}"])
    issues = program(src, len(expected), 0, len(cases))
    assert [spelling(d["owner"], [src.encode()]) for d in issues] == expected
    src = """fn main()->unit needs{native,stdin}{
        let frame=packed_slice(4,12);
        borrow v=subslice(frame,3,3);
        let a=slice_put(packed_slice(8,8),1,4);
        let b=slice_put(packed_slice(8,8),2,4);
        let c=packed_set(6,0);
        let d=packed_set(7,0);
        let e=packed_put_word(0,0);
        let f=put_cell(1,1);
        let g=put_cell(2,1);
        let neg=put_cell_i64(0,-1);
        let past=put_cell_i64(2,-1);
        let read=cell_i64(1);
        let h=packed_copy(6,36,1);
        let i=packed_copy(6,36,2);
        let j=packed_remove(8,1,100);
        let k=packed_read(9,1);
        let l=packed_copy(7,36,0);
        let m=packed_set(cell(5),0);
    }"""
    results = program(src, 8, 1, 1)
    assert all(d["evidence"] == "packed-overlap" for d in results[:-1])
    assert [spelling(d, [src.encode()]) for d in results] == [
        b"slice_put", b"packed_set", b"packed_put_word", b"put_cell", b"put_cell_i64", b"packed_copy",
        b"packed_remove", b"packed_read", b"packed_set"]
    assert results[-1]["code"] == "unknown-alias"
    program("""fn edit(start:u64, pos:u64)->unit needs{native}{
        let s=packed_slice(start,8);
        let pre=subslice(s,0,4);
        borrow right=subslice(s,4,4);
        let safe=slice_put(pre,pos,1);
        let possible=slice_put(s,pos,1);
    }
    fn main()->unit{}""", 1, 0, 1)
    # A very large decimal is never folded into a small, disjoint byte.
    report(1, 0, 1, source="fn f(s:slice)->result{borrow v=subslice(s,2,3);"
           "slice_put(s,18446744073709551616,1)}")


def workspace_writes():
    # Touch both edges and both adjacent bytes. Several packed_* calls
    # take byte paths but write cell results. Path and handle are inputs.
    writers = [
        ("read_cells((3),2)", 1, 24, 16),
        ("cwd((3),2)", 1, 24, 16),
        ('bytes_to_cells(("λ\\n"),(3),8)', 2, 24, 24),
        ('read_link("a",(3),2)', 2, 24, 16),
        ('file_read("a",(3),2)', 2, 24, 16),
        ("file_read_at(5,(3),2)", 2, 24, 16),
        ('dir_read("a",(3),5)', 2, 24, 40),
        ("dir_read_at(5,(3),5)", 2, 24, 40),
        ("local_read(5,(3),2)", 2, 24, 16),
        ('file_info("a",(3),false)', 2, 24, 128),
        ("file_info_at(5,(3),false)", 2, 24, 128),
        ("packed_file_info_at(5,(3),true)", 2, 24, 128),
        ("packed_file_info_in(5,(3),true)", 2, 24, 128),
        ("packed_usage_in(5,(3),false)", 2, 24, 48),
        ('packed_dir_read("a",(3),5)', 2, 3, 5),
        ("packed_dir_read_at(5,(3),5)", 2, 3, 5),
        ("packed_dir_scan(5,(3),5)", 2, 3, 5),
        ("local_poll((3),2,0)", 1, 40, 8),
        ("local_poll((3),2,0)", 1, 64, 8),
    ]
    functions = []
    expected = []
    for expr, pos, start, width in writers:
        for offset in (-1, 0, width - 1, width):
            name = f"span_{len(functions)}"
            functions.append(f"""fn {name}()->unit needs{{native,fs,stdin,local}}{{
                borrow v=packed_slice({start + offset},1);
                let n={expr};
            }}""")
            if 0 <= offset < width:
                expected.append((name.encode(), expr.split("(")[0].encode(), pos))
    src = "\n".join([*functions, "fn main()->unit{}"])
    results = strict_case(src, len(expected), 0, len(functions), "write overlaps borrowed slice")
    raw = src.encode()
    assert [(spelling(d["owner"], [raw]), spelling(d, [raw]), d["argument"]) for d in results] == expected
    for d in results:
        assert d["evidence"] == "packed-overlap" and raw[slice(*d["argumentSpan"])] == b"(3)"

    src = """fn f(i:u64,t:bytes)->unit needs{native,stdin,fs,local}{
        borrow v=packed_slice(16,1);
        let a=read_cells(i,1);
        let b=read_cells(1,i);
        let c=bytes_to_cells(t,1,2);
        let d=bytes_to_cells("!",i,1);
        let e=bytes_to_cells("!",2,i);
        let f=file_info_at(0,i,true);
        let g=packed_dir_scan(0,15,i);
        let h=local_poll(0,i,0);
        let j=local_poll(i,1,0);
        let k=read_cells(3,i);
        let l=read_cells(2,4097);
        let m=bytes_to_cells("!",1,2);
        let n=bytes_to_cells("",i,3);
        let o=bytes_to_cells("!!!",1,2);
        let p=bytes_to_cells(t,1,1);
        let q=bytes_to_cells(t,i,0);
        let r=local_poll(1,i,0);
        let s=file_read_at(2,3,1);
    }
    fn beyond(i:u64)->unit needs{native,stdin}{
        borrow v=packed_slice(32768,1);
        let a=read_cells(0,i);
    }
    fn main()->unit{}"""
    issues = strict_case(src, 0, 9, 2)
    assert issues == report(0, 9, 2, source=src, flags=("--deny-unknown",))
    assert all(d["code"] == "unknown-alias" for d in issues)
    assert [src[slice(*d["argumentSpan"])] for d in issues] == ["i", "1", "1", "i", "2", "i", "15", "0", "i"]

    # Even if several results intersect, select only the newest equally
    # strong loan. A later unknown does not displace a known intersection.
    src = """fn f(s:slice)->unit needs{native,local}{
        borrow first=packed_slice(40,4);
        borrow second=packed_slice(16,1);
        borrow third=s;
        let a=local_poll(0,2,0);
    } fn main()->unit{}"""
    issue, = strict_case(src, 1, 0, 3, "write overlaps borrowed slice")
    assert spelling(issue["borrow"], [src.encode()]) == b"second"

    strict_case("""fn main()->unit needs{native,stdout,fs,local}{
        borrow v=packed_slice(0,8);
        let a=write_cells(0,1);
        let b=packed_write(0,8);
        let c=file_write_new("x",0,1);
        let d=file_write_new_at(0,0,1);
        let e=file_replace_at(0,0,1);
        let f=local_write(1,0,1);
        let g=bytes_from_cells(0,1);
        let h=pixel_store(0,42);
    }""", 0, 0, 1)
    strict_case("""fn f(read_cells:fn(u64,u64)->u64,bytes_to_cells:fn(u64,u64,u64)->u64)->unit{
        borrow v=packed_slice(16,1);
        let a=read_cells(2,1);
        let b=bytes_to_cells(0,2,1);
    } fn main()->unit{}""", 0, 0, 1)


def captures():
    # The capture starts before the loan. A one-byte loan on the final
    # cell conflicts only at commit. Check the actual output width,
    # including newline, escaped bytes, multibyte UTF-8 and decimal digits.
    outputs = [
        ('write("λ\\n");', 3), ('print("");', 1), ('write(42);', 2),
        ('print(18446744073709551615);', 21), ('write1(0); print1(42);', 4),
        ('write3("a"); print3("b");', 3), ('let x=emit_byte(0);', 1),
        ('let x=write_cells(0,2);', 2), ('let x=packed_write(0,3);', 3),
        ('print("!"); let x=emit_byte(0); write(100);', 6),
    ]
    functions = []
    for output, n in outputs:
        for offset in (-1, 0):
            functions.append(f"""fn output_{len(functions)}()->unit needs{{native,stdout}}{{
                let a=capture_begin((2),64);
                {output}
                borrow v=packed_slice({16 + n * 8 + offset},1);
                let b=capture_end();
            }}""")
    src = "\n".join([*functions, "fn main()->unit{}"])
    issues = program(src, len(outputs), 0, len(functions))
    assert [spelling(d["owner"], [src.encode()]) for d in issues] == [
        f"output_{i * 2}".encode() for i in range(len(outputs))]
    for d in issues:
        assert spelling(d, [src.encode()]) == b"capture_end"
        assert d["evidence"] == "packed-overlap" and src.encode()[slice(*d["destinationSpan"])] == b"(2)"
        assert d["accessRoot"]["byte"] < d["borrow"]["byte"]
    # Check all ten commits and the intervening adjacent controls.
    expected = [(fields.spans.OVERLAP, d["byte"]) for d in issues]
    for target, runner in runners:
        fields.spans.check([*runner, tmp / f"oil-{target}"], tmp / "input.oil",
                           "--strict-borrows", "--all", expected=expected)

    strict_case("""fn main()->unit needs{native,stdout,stderr}{
        if true {
            borrow early=packed_slice(8,8);
            let a=capture_begin(1,1); write("x");
        };
        let b=capture_end();
        borrow late=packed_slice(8,8);
        let c=capture_begin(1,2); write(""); let d=write_error("!");
        let e=packed_write(33554432,1); let f=capture_end();
        let g=capture_begin(1,1); print("!"); let h=capture_end();
        let i=capture_begin(1,0); write("!"); let j=capture_end();
        let k=capture_begin(2,1); let l=packed_write(8,1); let m=capture_end();
        let n=capture_begin(1,2); write("!");
    }""", 0, 0, 2)

    src = """fn output()->unit needs{stdout}{print("a")}
    fn f(i:u64,t:bytes)->unit needs{native,stdout}{
        borrow v=packed_slice(16,1);
        let a=capture_begin(i,1); write("!"); let b=capture_end();
        let c=capture_begin(2,i); write("!"); let d=capture_end();
        let e=capture_begin(1,2); write(t); let f=capture_end();
        let g=capture_begin(1,2); output(); let h=capture_end();
        let j=capture_begin(2,1); if i==0 {write("!")}; let k=capture_end();
        let l=capture_begin(1,1); write(t); let m=capture_end();
        let n=capture_begin(1,2); let o=capture_begin(2,1); write("!"); let p=capture_end();
    }
    fn external(borrow v:slice)->result needs{native,stdout}{capture_end()}
    fn main()->unit{}"""
    # The compiler follows output() and counts the trailing newline.
    # The structural checker still classifies these effects as unknown.
    issues = strict_case(src, 0, 7, 2, fields.spans.OVERLAP,
                         strict_byte=src.index("capture_end", src.index("let h=")))
    assert report(0, 7, 2, source=src, flags=("--deny-unknown",)) == issues
    assert ["destinationSpan" in d for d in issues] == [True] * 5 + [False] * 2
    strict_case("""fn f(capture_begin:fn(u64,u64)->u64,capture_end:fn()->u64)->unit needs{stdout}{
        borrow v=packed_slice(16,1);
        let a=capture_begin(2,1); write("!"); let b=capture_end();
    } fn main()->unit{}""", 0, 0, 1)
    external, end = report(0, 2, 1, source="""fn f()->unit{
        borrow v=packed_slice(16,1);
        let a=capture_begin(2,1); external(); let b=capture_end();
    }""")
    assert external["code"] == "unknown-call" and end["code"] == "unknown-alias"

    # Read the last cell before and after committing eight output bytes.
    # The next cell is inside capacity but outside the committed prefix.
    src = """fn value(r:result)->u64 needs{native}{
        match r {ok(n){n} err(e){fault("unexpected error",e)}}
    }
    fn main()->unit needs{native,stdout}{
        let init=put_cell(0,65);
        let start=value(capture_begin(2,16));
        write("λ"); print(42);
        let byte=emit_byte(0);
        let cells=write_cells(0,1);
        let bytes=value(packed_write(0,1));
        borrow last=packed_slice(72,1);
        borrow spare=packed_slice(80,1);
        let before=value(slice_get(last,0));
        let count=value(capture_end());
        print(before); print(value(slice_get(last,0))); print(value(slice_get(spare,0))); print(count)
    }"""
    issue, = strict_case(src, 1, 0, 2, fields.spans.OVERLAP)
    assert spelling(issue, [src.encode()]) == b"capture_end"
    assert spelling(issue["borrow"], [src.encode()]) == b"last"
    # Run the ordinary image to observe the write rejected in strict mode.
    for target, runner in runners:
        image = tmp / f"capture-{target}"
        assert invoke([*runner, tmp / f"oil-{target}"], "build", "--must-use",
                      "input.oil", "-o", image, "--target", target, cwd=tmp) == (0, b"")
        assert invoke([*runner, image]) == (0, b"0\n65\n0\n8\n")


def helpers():
    # Resolve each hop by declaration, including a forward reference
    # and two file-private helpers with the same spelling.
    parts = ["""fn main()->unit needs{native}{
        borrow v=packed_slice(14,4);
        let a=clear();
        let b=change();
    }""", """private fn store()->u64 needs{native}{packed_set(18,33)}
    fn clear()->u64 needs{native}{store()}""", """fn change()->u64 needs{native}{store()}
    private fn store()->u64 needs{native}{packed_set((15),33)}"""]
    files = ["caller.oil", "clear.oil", "change.oil"]
    for path, source in zip(files, parts):
        (tmp / path).write_text(source)
    check(*files, cwd=tmp)
    issue, = report(1, 0, 1, files=files, cwd=tmp)
    assert issue["file"] == 0 and issue["byte"] == parts[0].index("change")
    assert issue["effectSite"]["file"] == 2 and issue["effectSite"]["byte"] == parts[2].index("packed_set")
    assert issue["accessRoot"] == issue["effectSite"] and "\n".join(parts)[slice(*issue["destinationSpan"])] == "(15)"

    # A callback takes precedence over both a primitive and an effectful
    # global. Only the independently resolved store in this body executes.
    src = """fn store(p:u64)->u64 needs{native}{packed_set(p,33)}
    fn pure(p:u64)->u64{p}
    fn pair(p:u64,x:u64)->u64{x}
    fn apply(store:fn(u64)->u64,packed_set:fn(u64,u64)->u64)->u64 needs{native}{
        let x=store(15);
        let y=packed_set(15,x);
        put_cell(3,y)
    }
    fn main()->unit needs{native}{
        borrow v=packed_slice(14,4);
        let a=apply(pure,pair);
    }"""
    program(src, 0, 0, 1)
    d, = program(src.replace("put_cell(3", "put_cell(2"), 1, 0, 1)
    assert d["effectSite"]["byte"] == src.index("put_cell")

    # Keep caller bindings and loan count intact, revisit a shared helper
    # at each distinct call and choose exact evidence over an unknown.
    src = """fn write_at(pos:u64)->unit needs{native}{
        let saved=(pos);
        let n=packed_set(saved,33);
    }
    fn twice(i:u64,p:u64)->unit needs{native}{
        borrow internal=packed_slice(100,0);
        write_at(i); write_at(wrap_add(p,1))
    }
    fn f(index:u64)->unit needs{native}{
        let pos=15;
        write_at(pos);
        if true {
            borrow a=packed_slice(14,4);
            borrow b=packed_slice(15,1);
            twice(index,14);
            twice(index,17);
            write_at(pos);
            write_at(18)
        };
        write_at(pos)
    }
    fn main()->unit{}"""
    a, b, c = program(src, 2, 1, 3)
    assert [d["evidence"] for d in (a, b, c)] == ["packed-overlap", "unknown", "packed-overlap"]
    assert all(d["borrow"]["byte"] == src.index("b=packed") and d["effectSite"]["byte"] == src.index("packed_set")
               for d in (a, b, c))
    assert c["byte"] == src.index("write_at(pos);", src.index("twice(index,17)"))

    # A wrapped operation has the same units, holes and overflow behavior
    # as a direct call. The last end commits the caller's capture.
    src = """fn copy(p:u64,n:u64)->unit needs{native}{let x=bytes_to_cells("!",p,n);}
    fn poll(p:u64)->unit needs{native,local}{let x=local_poll(p,2,0);}
    fn output(p:u64)->unit needs{native,stdout}{
        let x=capture_begin(p,2); write("!"); let y=capture_end();
    }
    fn finish()->unit needs{native,stdout}{let x=capture_end();}
    fn main()->unit needs{native,local,stdout}{
        borrow v=packed_slice(16,1);
        copy(1,2); copy(2,0); copy(2,1);
        poll(1); poll(0);
        output(1); output(2);
        let a=capture_begin(2,1); write("!"); finish()
    }"""
    items = program(src, 4, 0, 1)
    assert [spelling(d["effectSite"], [src.encode()]) for d in items] == [
        b"bytes_to_cells", b"local_poll", b"capture_end", b"capture_end"]
    assert items[-1]["byte"] == src.rindex("finish")
    assert items[-1]["accessRoot"]["byte"] == src.rindex("capture_begin")
    assert src[slice(*items[-1]["destinationSpan"])] == "2"

    # Static plan construction is inert. Run supplies the second parameter.
    # A multi-step plan, a partial bundle and a computed address stay unknown.
    src = """fn store(n:u64,p:u64)->result needs{native}{ok(packed_set(p,n))}
    fn main()->unit needs{native}{
        borrow v=packed_slice(16,1);
        let plan=defer(store,33);
        let a=run(plan,17);
        let b=run(plan,16);
        let c=run(and_then(plan,store),16);
        let d=run(plan,cell(0));
    }"""
    a, b, c = program(src, 1, 2, 1)
    assert [d["code"] for d in (a, b, c)] == ["write-during-borrow", "unknown-call", "unknown-alias"]
    assert all(spelling(d, [src.encode()]) == b"run" for d in (a, b, c))
    src = "fn relay()->unit{missing()} fn f()->unit{borrow v=packed_slice(0,1); relay()}"
    d, = report(0, 1, 1, source=src, flags=("--deny-unknown",))
    assert d["code"] == "unknown-call" and d["effectSite"]["byte"] == src.index("missing")
    assert d["byte"] == src.rindex("relay")
    report(0, 0, 1, source=src.replace("0,1", "0,0"))


def caller_inputs():
    # A single incoming edge can be resolved in either declaration order.
    # The caller's locals retain their identities across the file boundary.
    main = """fn main()->unit needs{native}{
        let data=packed_slice(10,12);
        let pos=wrap_add(12,2);
        edit(subslice(data,4,4),pos)
    }"""
    edit = """fn edit(borrow v:slice,i:u64)->unit needs{native}{
        let n=packed_set(i,33);
    }"""
    for parts in ([main, edit], [edit, main]):
        files = ["first.oil", "second.oil"]
        for path, part in zip(files, parts):
            (tmp / path).write_text(part)
        check(*files, cwd=tmp)
        d, = report(1, 0, 1, files=files, cwd=tmp)
        assert d["file"] == parts.index(edit) and d["byte"] == edit.index("packed_set")
        assert d["root"]["file"] == parts.index(main) and d["root"]["byte"] == main.index("data=")
        assert d["evidence"] == "packed-overlap" and d["borrow"]["byte"] == edit.index("v:")

    # Do not select one of two callers, even if the last call is disjoint.
    # An export, a missing caller or a variable destination is also opaque.
    for src in [
        edit + main.replace(",pos)", ",pos); edit(data,22)"),
        edit + main.replace(",pos)", ",cell(0))"),
        edit + "fn main()->unit{}",
        "export " + edit + main.replace(",pos)", ",18)"),
        edit + main.replace(",pos)", ",18)") + "fn again()->unit{let plan=defer(edit,0);}",
    ]:
        issue, = report(0, 1, 1, source=src, flags=("--deny-unknown",))
        assert issue["code"] == "unknown-alias" and issue["byte"] == src.index("packed_set")

    # Only the corresponding result arm inherits the actual payload.
    src = """fn edit(a:slice,b:result<u64,slice>)->unit needs{native}{
        match b {
            ok(x) {}
            err(out) { borrow v=a; let n=slice_put(out,1,33); }
        }
    }
    fn main()->unit needs{native}{
        let buf=packed_slice(14,4);
        let data=packed_slice(16,4);
        let r:result<u64,slice>=err(data);
        edit(buf,(r))
    }"""
    # Strict checking diagnoses the parameter pair at the call. The
    # single-caller analysis points to the write in the selected arm.
    for expr in ("err(data)", "if true {err(data)} else {ok(0)}"):
        changed = src.replace("err(data)", expr)
        d, = strict_case(changed, 1, 0, 1, fields.spans.OVERLAP, strict_byte=changed.rindex("edit("))
        assert d["byte"] == changed.index("slice_put")
        assert d["binding"]["byte"] == changed.index("out)") and d["accessRoot"]["byte"] == changed.index("data=")
    strict_case(src.replace("16,4", "17,4"), 0, 0, 1)
    for expr in ("ok(7)", "if cell(0)==0 {err(data)} else {ok(0)}"):
        d, = strict_case(src.replace("err(data)", expr), 0, 1, 1)
        assert d["accessOrigin"] == d["binding"]

    # A whole constructor and a direct identity arm preserve subslice
    # bounds. A guard, branch in the helper or nonidentity arm does not.
    src = """enum Packet { Data(slice), End(u64) }
    fn wrap(s:slice)->Packet{Packet.Data(subslice(s,2,3))}
    fn main()->unit needs{native}{
        let s=packed_slice(40,3);
        let buf=packed_slice(12,8);
        let part=match wrap(buf) { Packet.Data(x) { (x) } Packet.End(n) { s } };
        borrow v=part;
        let n=packed_set(16,33);
    }"""
    d, = strict_case(src, 1, 0, 1, fields.spans.OVERLAP)
    assert d["byte"] == src.index("packed_set")
    assert d["root"]["byte"] == src.index("buf=")
    strict_case(src.replace("16,33", "17,33"), 0, 0, 1)
    for changed in (
        src.replace("Data(x) { (x)", "Data(x) if slice_valid(x) {s} Packet.Data(x) { (x)"),
        src.replace("Packet.Data(subslice(s,2,3))", "if slice_valid(s){Packet.Data(s)}else{Packet.End(0)}"),
        src.replace("(x) }", "subslice(x,0,1) }"),
    ):
        d, = strict_case(changed, 0, 1, 1)
        assert d["borrowOrigin"]["byte"] == changed.index("match wrap")


def caller_captures():
    # Capture destination and capacity are resolved at begin, before
    # entering a helper with unrelated bindings of the same names.
    src = """fn finish(pos:u64)->unit needs{native,stdout}{
        let cap=0;
        let n=capture_end();
    }
    fn relay()->unit needs{native,stdout}{finish(3)}
    fn main()->unit needs{native,stdout}{
        let pos=2;
        let cap=2;
        let a=capture_begin(pos,cap);
        write("!");
        borrow v=packed_slice(23,1);
        relay()
    }"""
    d, = strict_case(src, 1, 0, 1, fields.spans.OVERLAP, strict_byte=src.rindex("relay"))
    assert d["byte"] == src.rindex("relay") and d["effectSite"]["byte"] == src.index("capture_end")
    assert d["accessRoot"]["byte"] == src.index("capture_begin") and src[slice(*d["destinationSpan"])] == "pos"
    strict_case(src.replace("23,1", "24,1"), 0, 0, 1)
    strict_case(src.replace('write("!")', 'write("!!!")'), 0, 0, 1)
    strict_case(src.replace('write("!")', 'write("")'), 0, 0, 1)
    for changed, rejection in (
        (src.replace("pos=2", "pos=cell(0)"), None),
        (src.replace('write("!")', 'if cell(0)==0 {write("!")}'), fields.spans.OVERLAP),
        (src.replace("finish(3)", "finish(emit_byte(65))"), fields.spans.OVERLAP),
        (src.replace("relay()\n", "let b=capture_begin(3,1); relay()\n"), fields.spans.OVERLAP),
        (src.replace('write("!");', "").replace("relay()\n", 'for i in range(2){ if i==1 {relay()}; write("!"); }\n'), None),
    ):
        issue, = strict_case(changed, 0, 1, 1, rejection, strict_byte=changed.rindex("relay"))
        assert issue["code"] == "unknown-alias" and issue["effectSite"]["byte"] == changed.index("capture_end")
        assert report(0, 1, 1, source=changed, flags=("--deny-unknown",)) == [issue]

    # A parameter loan can also begin between the caller's begin and
    # the end. A failed nested begin can leave that first capture active.
    src = """fn value(r:result)->u64 needs{native}{
        match r {ok(n){n} err(e){fault("unexpected error",e)}}
    }
    fn finish(borrow v:slice)->unit needs{native,stdout}{
        let before=value(slice_get(v,0));
        write("!");
        let n=value(capture_end());
        print(before); print(value(slice_get(v,0))); print(n)
    }
    fn main()->unit needs{native,stdout}{
        let init=packed_set(16,65);
        let a=value(capture_begin(2,1));
        finish(packed_slice(16,1))
    }"""
    nested = src.replace('write("!")', 'let b=match capture_begin(3,1){ok(x){x} err(e){e}}; write("!")')
    for name, program_text, conflicts, unknowns, after in (
        ("overlap", src, 1, 0, 33),
        ("adjacent", src.replace("begin(2,1)", "begin(3,1)"), 0, 0, 65),
        ("nested", nested, 0, 1, 33),
    ):
        rejection = fields.spans.OVERLAP if after != 65 else None
        findings = strict_case(program_text, conflicts, unknowns, 1, rejection,
                               strict_byte=program_text.rindex("finish"))
        if conflicts:
            d, = findings
            assert d["byte"] == src.index("capture_end") and d["accessRoot"]["byte"] == src.index("capture_begin")
        if unknowns:
            d, = findings
            assert "destinationSpan" not in d and d["code"] == "unknown-alias"
        for target, runner in runners:
            image = tmp / f"caller-capture-{name}-{target}"
            flags = [] if rejection else ["--strict-borrows"]
            assert invoke([*runner, tmp / f"oil-{target}"], "build", "--must-use", *flags,
                          "input.oil", "-o", image, "--target", target, cwd=tmp) == (0, b"")
            assert invoke([*runner, image]) == (0, f"65\n{after}\n1\n".encode())


def native_features():
    overlap = "write overlaps borrowed slice"
    loan = "borrow v=packed_slice(8,2);"
    touch = "fn touch(i:u64)->unit needs{native}{let a=packed_set(i,65);}"
    commit = "fn commit()->unit needs{native,stdout}{let _discard_x=capture_end();}"
    enums = "enum Choice<T,K>{Value(T),Code(K),Missing}"

    def source(body, extra=""):
        return extra + " fn main()->unit needs{native,stdout}{" + body + "}"

    # The second call runs first. Both use the loan that starts later.
    src = source("on_exit touch(8);on_exit touch(9);" + loan, touch)
    issues = strict_case(src, 2, 0, 1, overlap)
    assert [d["byte"] for d in issues] == [src.index("touch(9)"), src.index("touch(8)")]
    for d in issues:
        assert spelling(d["effectSite"], [src.encode()]) == b"packed_set"
        assert d["byte"] < d["borrow"]["byte"]
    strict_case(source("on_exit touch(8);if true {" + loan + "};", touch), 0, 0, 1)
    strict_case(source("on_exit later(8);" + loan, touch +
                       "fn later(i:u64)->unit needs{native}{on_exit touch(i);}"), 1, 0, 1, overlap)
    strict_case(source("let on_exit=8;on_exit on_exit(on_exit);" + loan,
                       touch.replace("touch", "on_exit")), 1, 0, 1, overlap)
    # A nested call in a registered argument runs at registration.
    before = "fn before()->u64 needs{native}{let a=packed_set(8,65);42}"
    strict_case(source("on_exit print(before());" + loan, before), 0, 0, 1)
    strict_case(source(loan + "on_exit print(before());", before), 1, 0, 1, overlap)
    pending = "let _discard_open=capture_begin(1,8);" + loan
    d, = strict_case(source('on_exit commit();on_exit write("A");' + pending, commit), 1, 0, 1, overlap)
    assert d["accessRoot"]["byte"] > d["byte"]
    strict_case(source('on_exit write("A");on_exit commit();' + pending, commit), 0, 0, 1)

    # Braces, UTF-8 and decimal output use exactly six cells. Test the
    # last committed byte and first untouched byte of both destinations.
    for at, n in [(55, 1), (56, 0)]:
        span = f"borrow v=packed_slice({at},1);"
        body = span + 'let _discard_text=format(1,8,f"{{é{42}}}");'
        strict_case(source(body), n, 0, 1, overlap if n else None)
        body = ('let _discard_open=capture_begin(1,8);write(f"{{é{42}}}");' +
                span + 'let _discard_end=capture_end();')
        strict_case(source(body), n, 0, 1, overlap if n else None)
    program(source(loan + 'let x=8;let _discard_text=format(1,8,f"{x}");'), 0, 1, 1)
    program(source(loan + 'let x=8;let _discard_text=format(2,8,f"{x}");'), 0, 0, 1)
    strict_case(source(loan + 'print(f"λ {before()}");', before), 1, 0, 1, overlap)
    strict_case(source(loan + "format(1);", "fn format(i:u64)->unit{}"), 0, 0, 1)
    src = source(loan + "show(1);", 'fn show(i:u64)->unit needs{native,stdout}{let _discard_text=format(i,8,f"a");}')
    d, = strict_case(src, 1, 0, 1, overlap)
    assert spelling(d["effectSite"], [src.encode()]) == b"format"

    write = "let a=packed_set(8,65);"
    src = source("""let e=Choice<slice,bytes>::Value(packed_slice(8,2));
        borrow v=match e {
            Choice.Missing if true {packed_slice(9,1)}
            Choice<slice,bytes>.Value(s){on_exit print(1);s}
            _ {packed_slice(20,1)}
        };""" + write, enums)
    strict_case(src, 1, 0, 1, overlap)
    empty = "let e:Choice<slice,bytes>=Choice.Missing;"
    strict_case(source(empty + """borrow v=match e {
            Choice.Value(s){s}
            Choice<slice,bytes>::Missing{packed_slice(8,2)}
            _ {packed_slice(20,1)}
        };""" + write, enums), 1, 0, 1, overlap)
    program(source(empty + """borrow v=match e {
            Choice.Missing if true {packed_slice(8,2)}
            _ {packed_slice(20,1)}
        };""" + write, enums), 0, 1, 1)
    # Keep the comma in a generic qualifier inside the first argument.
    act = "fn act(item:Choice<slice,bytes>,i:u64)->unit needs{native}{let a=packed_set(i,65);}"
    strict_case(source(loan + "act(Choice<slice,bytes>::Missing,8);", enums + act), 1, 0, 1, overlap)


def ownership_probes():
    # Use the generator's oracle and marked operations. Do not count an
    # unrelated diagnostic, or treat an unknown as a detected conflict.
    totals = {key: Counter() for key in ("mutation", "stable", "tracked")}
    for case in ownership.cases():
        marked = case.program().encode()
        sites = list(accumulate(map(len, marked.split(b"@")[:-1])))
        trace = case.trace()
        group = "tracked" if case.reject else "mutation" if trace[:4] != trace[4:8] else "stable"
        source = marked.replace(b"@", b"")
        doc = run(data=source, code=None)
        assert doc["ok"] and doc["schema"] == "oil.loan.v1", (case.name, doc)
        status = doc["status"]
        totals[group][status] += 1
        expected = "clear" if group == "stable" else "conflict"
        assert status == expected and doc["conflicts"] == int(expected == "conflict"), (case.name, doc)
        assert doc["unknowns"] == 0 and doc["count"] == int(expected != "clear"), (case.name, doc)
        assert run("--deny-unknown", data=source, code=int(expected != "clear")) == doc
        # The final marker selects the strict diagnostic. For a loan
        # inside edit, the compiler reports its caller and oloan the body.
        path = tmp / f"ownership-{case.name}.oil"
        path.write_bytes(source)
        rejection = (case.reject or fields.spans.OVERLAP, sites[-1]) if group != "stable" else None
        for target, runner in runners:
            error = loans.check([*runner, tmp / f"oil-{target}"], path, "--must-use", "--strict-borrows")
            assert error == rejection, (case.name, target, error, rejection)
        if expected != "clear":
            issue, = doc["diagnostics"]
            assert issue["byte"] in sites, (case.name, doc)
            if source.startswith(b"edit(", sites[-1]):
                assert spelling(issue["owner"], [source]) == b"edit" and issue["byte"] < sites[-1]
            else:
                assert issue["byte"] == sites[-1], (case.name, doc)
            assert issue["code"] == "write-during-borrow", (case.name, doc)
            assert issue["evidence"] == ("same-root" if case.reject else "packed-overlap")
            if case.name.startswith(("payload.enum-", "call.offset-", "call.slice-", "call.cell-",
                                     "slice.result-", "tracked.first", "tracked.last")):
                assert issue["root"]["byte"] == source.index(b"buf = packed_slice")
                assert issue["borrow"]["byte"] == source.index(b"view")
                assert spelling(issue["owner"], [source]) == (b"main" if case.name.startswith("payload.") else b"edit")
                if case.name.startswith(("call.slice-", "slice.result-", "tracked.")):
                    assert spelling(issue, [source]) == b"slice_put" and issue["argument"] == 1
                    assert spelling(issue["binding"], [source]) == (b"out" if case.name.startswith("slice.") else b"s")
                    assert (issue["accessRoot"] == issue["root"]) == bool(case.reject)
                if case.name.startswith("call.cell-"):
                    assert spelling(issue, [source]) == b"put_cell" and source[slice(*issue["argumentSpan"])] == b"i"
            if case.name.startswith(("indirect.", "payload.", "call.offset-", "call.argument-")):
                site = issue["effectSite"]
                assert site["byte"] in sites and site["byte"] != issue["byte"], (case.name, issue)
                assert spelling(site, [source]) in (b"packed_set", b"packed_put_word")
                assert issue["argument"] is None and issue["accessRoot"] == site
                assert spelling(issue, [source]) in (b"hidden", b"relay", b"store", b"run", b"poke")
    for group, counts in totals.items():
        print(f"Ownership probes, {group} ({sum(counts.values())}) "
              f"{counts['conflict']} conflicts, {counts['unknown']} unknown, {counts['clear']} clear")


def record_probes():
    # Use the independent byte oracle and each marked operation. Build
    # ordinary images so that even the strict rejections can be observed.
    changed = 0
    probes = list(loans.cases())
    for case in probes:
        prefix, suffix = case.marked.split("@")
        source = prefix + suffix
        trace = case.trace()
        n = len(case.loan)
        mutation = trace[:n] != trace[n:2*n]
        changed += mutation
        issues = report(int(mutation), 0, source.count("borrow "), source=source)
        if mutation:
            issue, = issues
            assert issue["byte"] == len(prefix) and issue["argument"] == 1, (case.name, issue)
            assert issue["borrow"]["byte"] == source.index("borrow view") + len("borrow ")
            assert issue["evidence"] == ("same-root" if case.required == loans.ORIGIN else "packed-overlap")
        for target, runner in runners:
            path = tmp / f"record-{target}-{case.name}.oil"
            path.write_text(source, encoding="ascii")
            compiler = [*runner, tmp / f"oil-{target}"]
            loans.execute(compiler, target, path, trace, False)
            error = loans.check(compiler, path, "--must-use", "--strict-borrows")
            expected = (case.required or fields.spans.OVERLAP, len(prefix)) if mutation else None
            assert error == expected, (case.name, error, expected)
    stable = len(probes) - changed
    assert (changed, stable) == (84, 90)
    print(f"Record projections matched {changed} mutations and {stable} stable controls per target")


def field_probes():
    # Three unmarked writers are provably disjoint. An accepted program
    # with an opaque or varying span must not turn into a clear report.
    clear = {"f13", "via_try1", "wide6"}
    expected = []
    source = fields.DECLS + "fn main()->unit{}\n"
    for row in fields.probes():
        name = row.split("(")[0].split()[1]
        clean = row.replace("^", "").replace("@", "")
        if name not in clear:
            op = "slice_put" if "slice_put(" in row else "packed_set"
            site = len(source) + clean.index(op)
            evidence = "same-root" if "^" in row else "packed-overlap" if "@" in row else "unknown"
            expected.append((site, evidence))
        source += clean + "\n"
    source += "fn opaque(p:Pair<slice>)->Pair<slice>{p}\n"
    for target, runner in runners:
        compiler = [*runner, tmp / f"oil-{target}"]
        path = tmp / f"fields-{target}.oil"
        assert fields.verify(compiler, path) == (29, 11)
        assert path.read_text() == source
        alias = tmp / f"escaped-{target}.oil"
        fields.escaped_alias(compiler, target, alias)
    issues = report(11, 15, source.count("borrow "), source=source)
    assert [(d["byte"], d["evidence"]) for d in issues] == expected, issues
    assert all(d["code"] == "unknown-alias" for d in issues if d["kind"] == "unknown")
    escaped = alias.read_text()
    d, = report(1, 0, 1, source=escaped)
    assert d["byte"] == escaped.index("slice_put") and d["evidence"] == "same-root"
    assert d["accessRoot"] == d["root"]
    print("Field spans matched 11 strict rejections, 3 clear controls, 15 unknowns and the escaped alias")


def record_updates():
    # The compiler admits both replacements. The same write through the
    # old field changes the new loan only when the runtime address is 16.
    for at, after in [(16, 66), (17, 65)]:
        src = f"""record Pair<T>(a:T,b:T);
        fn main()->unit needs{{native,stdout}}{{
            let addr=put_cell(42,{at});
            let init=packed_set({at},65);
            let p=Pair(packed_slice(16,1),packed_slice(30,1));
            let r=Pair(a:packed_slice(cell(42),1),..p);
            borrow v=r.a;
            let _discard_write=slice_put(p.a,0,66);
            match slice_get(v,0){{ok(n){{print(n)}} err(e){{process_exit(1)}}}}
        }}"""
        d, = strict_case(src, 0, 1, 1)
        assert d["byte"] == src.index("slice_put") and d["code"] == "unknown-alias"
        assert report(0, 1, 1, source=src, flags=("--deny-unknown",)) == [d]
        for target, runner in runners:
            image = tmp / f"replacement-{at}-{target}"
            assert invoke([*runner, tmp / f"oil-{target}"], "build", "--must-use", "--strict-borrows",
                          "input.oil", "-o", image, "--target", target, cwd=tmp) == (0, b"")
            assert invoke([*runner, image]) == (0, f"{after}\n".encode())

    # Inheriting an opaque field preserves its identity. Its siblings
    # and a fresh replacement can still overlap it at unknown addresses.
    src = """record Pair<T>(a:T,b:T);
    fn f(p:Pair<slice>)->unit needs{native}{
        let r=Pair(a:packed_slice(16,1),..p);
        borrow v=r.b;
        let a=slice_put(p.b,0,66);
        let b=slice_put(p.a,0,66);
        let c=slice_put(r.a,0,66);
    }
    fn main()->unit{}"""
    a, b, c = strict_case(src, 1, 2, 1, "cannot write to slice while borrowed")
    assert a["evidence"] == "same-root" and b["code"] == c["code"] == "unknown-alias"

    # Aliasing in just one arm does not prove a common descriptor.
    src = """record Pair<T>(a:T,b:T);
    fn f(x:slice,y:slice,flag:bool)->unit needs{native}{
        let p=if flag {Pair(x,x)} else {Pair(x,y)};
        borrow v=p.a;let w=slice_put(p.b,0,66);
    }
    fn main()->unit{}"""
    d, = program(src, 0, 1, 1)
    assert d["code"] == "unknown-alias"

    # Evaluate each call's actuals in the caller's scope. A replacement
    # passed to the first call must not leak into the second call.
    src = """record Pair<T>(a:T,b:T);
    fn store(p:Pair<slice>)->unit needs{native}{
        let r=Pair(b:p.a,..p);
        let _discard_w=slice_put(r.b,0,66);
    }
    fn main()->unit needs{native}{
        let p=Pair(packed_slice(7,1),packed_slice(19,1));
        borrow v=p.a;
        store(Pair(a:p.b,..p));
        store(p)
    }"""
    d, = strict_case(src, 1, 0, 1, "cannot pass borrowed source to mutable parameter")
    assert d["byte"] == src.rindex("store") and d["effectSite"]["byte"] == src.index("slice_put")
    assert d["root"] == d["accessRoot"] and d["root"]["byte"] == src.index("packed_slice")


def limits():
    assert "usage" in run("--help")
    assert run("--bad", code=2)["error"]["code"] == "unknown_option"
    assert run("missing.oil", cwd=tmp, code=2)["error"]["code"] == "open"
    report(0, 0, 0, source="")
    prefix = b"fn f(s:slice)->unit{borrow v=s; slice_put(s,0,1)}"
    for problem, data in [
        ("nul", b"//\0"),
        ("unclosed_body", prefix + b"fn g()->unit{"),
        ("mismatched_delimiter", b"fn g()->unit{(}"),
        ("invalid_binding", prefix + b"fn g()->unit{borrow v=;}"),
        ("expected_semicolon", prefix + b"fn g()->unit{on_exit print(1)}"),
        ("invalid_scope", b"fn g()->unit{f(let x=1;)}"),
        ("invalid_scope", b"fn g()->unit{let a=[1;2];}"),
        ("expected_array_type", b"fn g()->unit{let a:[u64;]=[1];}"),
        ("invalid_binding", b"fn g()->unit{let a:[u64;1]=[1]}"),
        ("invalid_scope", b"fn g()->unit{match x {Item.Data(d) if true}}"),
        ("invalid_loop", b"fn g()->unit{for i in range(2) extra {}}"),
        ("binding_limit", b"fn g()->unit{" + b"let x=1;" * 65 + b"}"),
        ("binding_limit", b"fn g()->unit{" + b"let x=1;" * 64 +
         b"match x {Item.Data(d) if true {}}}"),
        ("nesting_limit", b"fn g()->unit{" + b"(" * 8192),
        ("source_limit", b" " * 2097153),
        ("token_limit", b"x " * 524289),
    ]:
        err = run(data=data, code=2)
        assert err["schema"] == "oil.index.v1" and err["ok"] is False and err["error"]["code"] == problem, err
        assert "diagnostics" not in err
    report(0, 0, 0, source=" " * 2097152)
    aliases = "".join(f"let x{i}=x{i-1};" for i in range(1, 63))
    report(1, 0, 1, source="fn f(x0:slice)->result{" + aliases + "borrow v=x62; slice_put(x0,0,1)}")
    deep = "subslice(" * 8190 + "s" + ",0,1)" * 8190
    report(1, 0, 1, source=f"fn f(s:slice)->result{{borrow v=s;slice_put({deep},0,1)}}")
    # The value stack and field pool have independent bounds. When a
    # lookup no longer fits, never fall back to an earlier disjoint view.
    decl = "record Pair<T>(a:T,b:T);"
    deep = "Pair(.." * 130 + "p" + ")" * 130
    src = decl + "fn f(s:slice)->unit{let p=Pair(s,s);" + (
        f"let r={deep};borrow v=r.a;let w=packed_set(7,1);}}")
    d, = report(0, 1, 1, source=src, flags=("--deny-unknown",))
    assert d["code"] == "unknown-alias"
    capacity = 67000 // (1 + 2 * 11)
    src = decl + "fn f(s:slice)->unit{" + "if true{let r=Pair(s,s);};" * capacity + (
        "let r=Pair(packed_slice(7,1),s);borrow v=r.a;let w=packed_set(7,1);}")
    d, = report(0, 1, 1, source=src, flags=("--deny-unknown",))
    assert d["code"] == "unknown-alias"
    # Exercise the output buffer across many flushes with a repeated
    # binding name in independent scopes.
    report(512, 0, 512, source="fn f(s:slice)->unit{" +
           "if true{borrow v=s; let a=slice_put(s,0,1);};" * 512 + "}")
    # Traversal is iterative and bounded even for invalid recursive drafts.
    chain = "".join(f"fn f{i}()->u64{{f{i+1}()}}" for i in range(64))
    src = chain + "fn f64()->u64{packed_set(0,1)} fn root()->u64{borrow v=packed_slice(0,1); f0()}"
    d, = report(0, 1, 1, source=src)
    assert d["code"] == "unknown-call" and d["effectSite"]["byte"] == src.index("f64()")
    report(1, 0, 1, source=src.replace("; f0()", "; f1()"))
    report(0, 1, 1, source="fn f()->unit{f(); let a=packed_set(2,1);} fn root()->unit{borrow v=packed_slice(0,1); f()}")
    # Exhaust saved inputs. Later functions must keep their unknown
    # destination instead of borrowing an earlier call's disjoint value.
    capacity = 76304 // (4 + 11)
    names = [f"edit{i}" for i in range(capacity + 1)]
    bodies = "".join(f"fn {name}(p:u64)->unit needs{{native}}{{"
                     "borrow v=packed_slice(0,1); let n=packed_set(p,1);}" for name in names)
    calls = "".join(f"{name}(1);" for name in names[:-1]) + f"{names[-1]}(0);"
    src = bodies + "fn main()->unit needs{native}{" + calls + "}"
    d, = report(0, 1, len(names), source=src, flags=("--deny-unknown",))
    assert d["byte"] == bodies.rindex("packed_set") and d["code"] == "unknown-alias"


examples()
scopes()
calls()
arrays()
callbacks()
guards()
ranges()
workspace_writes()
captures()
helpers()
caller_inputs()
caller_captures()
native_features()
ownership_probes()
record_probes()
field_probes()
record_updates()
limits()
print(f"Verified {runs} reports on {', '.join(cpu for cpu, _ in runners)}, "
      f"{checked} compiler-checked bundles, 168 interval cases and both ELF images")
if not emulator:
    print(f"Skipped {other} execution and second-seed comparisons (no emulator configured)")
