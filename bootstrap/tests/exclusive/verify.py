"""Build temporary Linux compilers and check lexical slice loans on both targets."""
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
TARGETS = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}
STRICT = "--strict-borrows"
WRITE = "cannot write to slice while borrowed"
OVERLAP = "write overlaps borrowed slice"
PASS = "cannot pass borrowed source to mutable parameter"
FOLD = "fold would alias a borrowed slice"
LOAN = "borrow v=s;"
MUTATE = "fn mutate(x:slice)->unit needs{native}{let w=slice_put(x,0,8);}"
PAIR = "fn pair(borrow a:slice,b:slice)->unit{}"
IDENTITY = "fn keep<T>(x:T)->T{x}"
SECOND = "fn second(a:slice,b:slice)->slice{subslice(b,0,1)}"
RECORD = "record Row<A,B>(left:A,right:B);"
CALLBACK = ("fn relay(f:fn(slice)->slice, x:slice)->slice{f(x)}"
            "fn echo(s:slice)->slice{s}")
LEFT = "fn left<A,B>(p:Row<A,B>)->A{p.left}"


def program(body, helpers=""):
    return ("fn main()->unit needs{native}{let s=packed_slice(0,4);"
            "let t=packed_slice(8,4);" + body + "}" + helpers)


def accepted():
    yield program("let alias=relay(echo,s); borrow view=t; mutate(alias)", CALLBACK + MUTATE)
    # Both the source and its aliases remain readable. Nested loans end
    # independently even when the outer and inner loan share a root.
    yield program(LOAN + """
        let alias:slice=s;
        let n=slice_len(alias);
        let b=slice_get(subslice(s,0,2),0);
        let valid=slice_valid(s);
        if valid {borrow w=s; borrow other=t; read(w,other);};
        read(v,s); mutate(t)
    """, "fn read(borrow a:slice,borrow b:slice)->unit{}" + MUTATE)
    for block in ("if true {borrow b=s;} else {mutate(s)}",
                  "while false {borrow b=s; break}",
                  "for i in range(2) {borrow b=s; continue}",
                  "match ok(1) {ok(n){borrow b=s;} err(e){mutate(s)}}",
                  "let a=fold i in range(2) with n=0 {borrow b=s; n}"):
        yield program(block + "; mutate(s)", MUTATE)
    # A loan starts after its initializer. Parameter loans end at return.
    yield program("""
        read(s); mutate(s);
        borrow v=if true {mutate(s); s} else {t};
        read(v)
    """, "fn read(borrow a:slice)->unit{}" + MUTATE)
    yield program("pair(s,if true {mutate(s); t} else {t}); mutate(s)", PAIR + MUTATE)
    yield program(LOAN + "let r=fold i in range(1) with x=t {mutate(x); s};", MUTATE)
    yield program(LOAN + "let r=fold i in range(2) with x=t {mutate(x); x};", MUTATE)
    # A copied slot from a dead block must not refer to its next occupant.
    yield program("""
        let x=if true {let k=0; let a=packed_slice(16,1); a} else {t};
        let y=packed_slice(24,1);
        borrow b=x;
        mutate(y)
    """, MUTATE)
    # Forward call restart, nested calls and precise return dependencies.
    yield program("let a=keep(second(s,t)); borrow b=a; mutate(s)", IDENTITY + SECOND + MUTATE)
    yield program("let a=keep(s); let n=slice_len(a); borrow b=t; mutate(a)", IDENTITY + MUTATE)
    # The scalar field of a mixed record cannot borrow its slice sibling.
    yield RECORD + program("let row=Row(0,t); read(left(row),t)",
                           LEFT + "fn read(index:u64,borrow data:slice)->unit{}")
    yield RECORD + program("let row=Row(0,t); borrow b=subslice(s,left(row),1); mutate(t)",
                           LEFT + MUTATE)
    yield RECORD + program("let row=Row(s,0); borrow b=row.left; let w=slice_put(t,0,row.right);")
    # A call still checks origins. Its body does not inherit the caller's
    # exact spans, even when the independent descriptor covers the same bytes.
    yield program(LOAN + "let a=packed_slice(0,4); mutate(a)", MUTATE)
    yield program(LOAN + "poke()", "fn poke()->unit needs{native}{let w=packed_set(0,2);}")
    # The selected byte, word and cell all start at or beyond the end of s.
    # The independent descriptor itself overlaps the entire loan.
    yield program(LOAN + "let a=packed_slice(0,8); let w=slice_put(a,4,8);"
                  "let b=packed_set(4,2); let c=put_cell(1,3); let d=packed_put_word(4,4);")
    # Unknown loan start or write index. A shared origin still conflicts below.
    yield program("borrow v=packed_slice(cell(8),4); let w=packed_set(0,2);")
    yield program(LOAN + "let a=packed_slice(0,4); let w=slice_put(a,cell(8),8);")


def rejected():
    # @ marks the first byte of the conflicting call.
    yield program(LOAN + "let a=packed_slice(0,4); let w=@slice_put(a,0,8);"), OVERLAP
    for call in ("packed_set(0,2)", "put_cell(0,3)", "packed_put_word(0,4)"):
        yield program(LOAN + f"let w=@{call};"), OVERLAP
    # Only the final byte of the word reaches the loan at byte eight.
    yield program("borrow v=t; let w=@packed_put_word(1,4);"), OVERLAP
    yield program(LOAN + "let alias=s; let w=@slice_put(alias,cell(8),8);"), WRITE
    yield program("let alias=relay(echo,s); borrow view=s; @mutate(alias)", CALLBACK + MUTATE), PASS
    yield program("let alias=relay(echo,s); borrow view=alias; @mutate(s)", CALLBACK + MUTATE), PASS
    yield program("let alias=relay(echo,relay(echo,s)); borrow view=s; @mutate(alias)",
                  CALLBACK + MUTATE), PASS
    yield ("fn apply(f:fn(slice)->slice,x:slice)->slice{borrow view=x; @f(x)}"
           "fn main()->unit{}"), PASS
    for root in ("s", "t"):
        yield program(f"let out=run2(second,s,t); borrow view={root}; @mutate(out)",
                      "fn run2(f:fn(slice,slice)->slice,x:slice,y:slice)->slice{f(x,y)}"
                      "fn second(x:slice,y:slice)->slice{y}" + MUTATE), PASS
    yield program(LOAN + "let before=slice_get(v,0); let w=@slice_put(s,0,42);"
                  "let after=slice_get(v,0);"), WRITE
    for setup, target in [
        (LOAN, "s"),
        ("let a:slice=(s); borrow b=a;", "s"),
        ("let a=s;" + LOAN, "a"),
        (LOAN + "let a=s; let b:slice=a;", "b"),
        ("borrow b=subslice((s),1,2);", "s"),
        (LOAN, "subslice(subslice(s,0,4),0,1)"),
        ("let a=subslice(s,0,1); borrow b=subslice(s,3,1);", "a"),
        ("let a=if true {s} else {t}; borrow b=a;", "s"),
        ("let a=if true {s} else {t}; borrow b=a;", "t"),
        (LOAN, "match ok(0){ok(x){t}err(e){s}}"),
        ("let a=fold i in range(0) with x=s {t}; borrow b=a;", "s"),
        ("let a=fold i in range(1) with x=t {s}; borrow b=a;", "s"),
        (LOAN + "if true {borrow inner=s;};", "s"),
        ("let a=keep(second(t,s)); borrow b=a;", "s"),
        ("let a=keep(second(t,s));" + LOAN, "a"),
    ]:
        yield program(setup + f"let r=@slice_put({target},0,3);", IDENTITY + SECOND), WRITE
    yield program(LOAN + "while false {let r=@slice_put(s,0,2); break}"), WRITE
    yield program(LOAN + "let a=fold i in range(2) with x=s {let w=@slice_put(x,0,2); x};"), WRITE
    # The first iteration is safe. A later iteration would use the source
    # of a live loan for a write, or borrow the target of a write.
    yield program(LOAN + "let a=fold i in range(2) with @x=t {mutate(x); s};", MUTATE), FOLD
    yield program("let a=fold i in range(2) with @x=t {borrow b=x; mutate(s); s};", MUTATE), FOLD
    yield program(LOAN + """
        let a=fold i in range(2) with @x=t {
            let r=fold j in range(2) with y=packed_slice(32,1) {mutate(y); x};
            s
        };
    """, MUTATE), FOLD
    yield program("let a:slice=s; borrow view=a; @mutate(subslice(s,0,1))", MUTATE), PASS
    yield program(LOAN + "let x=@keep(s);", IDENTITY), PASS
    yield program(LOAN + "@pair(v,s)", PAIR), PASS
    yield program("@pair(s,subslice(s,1,1))", PAIR), PASS
    yield program("@rev(subslice(s,1,1),s)", "fn rev(a:slice,borrow b:slice)->unit{}"), PASS
    yield program("let a=s; @pair(a,second(t,s))", PAIR + SECOND), PASS
    yield program(LOAN + "@use_it(1,ok(true),s)", "fn use_it(n:u8,r:result<bool,u64>,p:slice)->unit{}"), PASS
    yield program(LOAN + "@wrapped(ok(s))", "fn wrapped(r:result<slice,u64>)->unit{}"), PASS
    yield program("let p:result<slice,u64>=ok(s);" + LOAN +
                  "match p {ok(x){let w=@slice_put(x,0,3);}err(e){}}"), WRITE
    yield ("enum E{Data(slice),End(u64)}" +
           program("let p=E.Data(s);" + LOAN +
                   "match p {E.Data(x){let w=@slice_put(x,0,1);} E.End(n){}}")), WRITE
    yield """fn test(s:slice)->result needs{native}{
        let r:result<slice,u64>=ok(s);
        let x=try r;
        borrow b=s;
        @slice_put(x,0,2)
    } fn main()->unit{}""", WRITE
    yield """fn first(s:slice)->result<u64,slice>{err(s)}
        fn next(s:slice)->result<u64,slice>{let n=try first(s); ok(n)}
    """ + program("let r=next(s);" + LOAN + "match r {ok(n){} err(a){@mutate(a)}}", MUTATE), PASS
    # A scalar returned by a generic projection must never overwrite the
    # origin of an earlier argument to slice_put or subslice.
    for call in ("@slice_put(s,0,left(row))", "@slice_put(s,left(row),0)",
                 "@slice_put(subslice(s,left(row),1),0,3)"):
        yield RECORD + program("let row=Row(0,t);" + LOAN + f"let w={call};", LEFT), WRITE
    for row in ("Row(s,0)", "Row(right:0,left:s)", "Row(left:s,..Row(t,0))",
                "Row(right:1,..Row(s,0))"):
        yield RECORD + program(f"let p={row};" + LOAN + "let w=@slice_put(p.left,0,3);"), WRITE
    yield RECORD + program("let a=left(Row(s,0)); borrow b=a; @mutate(s)", LEFT + MUTATE), PASS
    yield RECORD + program(LOAN + "let r=fold i in range(2) with @p=Row(t,0) {"
                           "mutate(p.left); Row(s,i)};", MUTATE), FOLD
    # Reuse a guarded enum payload after a failed guard. The option match
    # and the narrow local both use their own independent type context.
    yield ("const Limit:u64=1+2; enum Event{Data(slice),End(u64)}" + program("""
        let event=Event.Data(s);
        let n:u8[1..=Limit]=1;
        borrow b=s;
        match event {
            Event.Data(x) if match some(false){some(flag){flag} none{false}} {}
            Event.Data(x) if slice_len(x)>n { @mutate(x) }
            Event.End(none) {}
            Event.Data(x) {}
        }
    """, MUTATE)), PASS
    # Exercise the high bits of the local and returned-parameter masks.
    pad = "".join(f"let x{i}=0;" for i in range(62))
    yield ("fn limit()->result needs{native}{" + pad +
           "let s=packed_slice(0,1);borrow b=s;@slice_put(s,0,1)}fn main()->unit{}"), WRITE
    yield ("fn main()->unit{" + pad + "let n=0;let s=packed_slice(0,1);"
           "@pair(if true {s} else {s},s)}" + PAIR), PASS
    params = ",".join(f"p{i}:slice" for i in range(16))
    args = ",".join(["t"] * 15 + ["s"])
    yield program(f"let a=last({args}); borrow b=a; @mutate(s)",
                  f"fn last({params})->slice{{p15}}" + MUTATE), PASS


def check(compiler, *args, ok=True):
    p = subprocess.run([*compiler, "check", *args], capture_output=True, timeout=15)
    assert p.returncode == (0 if ok else 2) and not p.stderr, p
    report = json.loads(p.stdout)
    assert report["schema"] == "oil.check.v1" and report["ok"] is ok, report
    assert bool(report["diagnostics"]) != ok, report
    return report


def cases(compiler, folder):
    src = folder / "case.oil"
    good, bad = list(accepted()), list(rejected())
    for text in good:
        src.write_text(text)
        legacy = check(compiler, "--json", src)
        assert check(compiler, STRICT, "--json", src) == legacy, text

    for marked, message in bad:
        before, after = marked.split("@")
        src.write_text(before + after)
        check(compiler, "--json", src)
        report = check(compiler, STRICT, "--json", src, ok=False)
        issue, = report["diagnostics"]
        assert issue["message"] == message and issue["code"] == "check", (marked, issue)
        assert issue["file"] == str(src) and issue["byte"] == len(before.encode()), (marked, issue)
        assert check(compiler, "--json", "--detail", STRICT, src, ok=False) == report

    # The original loan itself keeps all its previous restrictions.
    for statement, message in [
        ("let r=slice_put(v,0,1);", "cannot write through borrowed slice"),
        ("mutate(v)", "borrowed slice requires borrow parameter"),
        ("let x=if true {v} else {t};", "borrowed slice escapes block"),
        ("let r=slice_put(s,true,1);", "invalid arguments"),
    ]:
        src.write_text(program(LOAN + statement, MUTATE))
        legacy = check(compiler, "--json", src, ok=False)
        assert legacy["diagnostics"][0]["message"] == message, legacy
        assert check(compiler, STRICT, src, "--json", ok=False) == legacy
    return len(good), len(bad)


def diagnostics(compiler, folder):
    lib, app = folder / "lib.oil", folder / "app.oil"
    lib.write_text("fn fail(s:slice)->result needs{native}{borrow v=s; slice_put(s,0,3)}\n"
                   "fn safe(s:slice)->result needs{native}{slice_put(s,0,2)}\n" + MUTATE)
    body = program(LOAN + "mutate(s)")
    app.write_text(body)
    report = check(compiler, STRICT, "--json", "--all", lib, app, ok=False)
    assert check(compiler, STRICT, lib, app, "--json", "--all", ok=False) == report
    first, second = report["diagnostics"]
    assert first["message"] == WRITE and first["file"] == str(lib), first
    assert second["message"] == PASS and second["file"] == str(app), second
    offset = body.index("mutate")
    assert second["byte"] == offset and second["combinedByte"] == lib.stat().st_size + 1 + offset
    app.write_text("use lib;\nfn main()->unit{}")
    error, = check(compiler, "--json", STRICT, app, ok=False)["diagnostics"]
    assert error["file"] == str(lib) and error["byte"] == lib.read_text().index("slice_put"), error

    # Plain errors and rejected builds share a byte offset. Neither build
    # command may create an output before strict checking completes.
    out = folder / "invalid"
    app.write_text(program(LOAN + "let w=slice_put(s,0,1);"))
    for command in ("check", "build", "model"):
        args = [] if command == "check" else ["-o", out]
        p = subprocess.run([*compiler, command, STRICT, app, *args], capture_output=True, timeout=15)
        assert p.returncode == 2 and not p.stdout and not out.exists(), p
        assert p.stderr == f"{WRITE} {app.read_text().index('slice_put')}\n".encode(), p

    # Strictness changes only admission, including when writing a map.
    baseline_map = folder / "baseline.map"
    baseline_image = folder / "baseline"
    subprocess.run([*compiler, "build", "--map", baseline_map, HERE / "scoped.oil",
                    "-o", baseline_image], check=True, timeout=15)
    expected = baseline_image.read_bytes(), baseline_map.read_bytes()
    baseline_image.unlink()
    baseline_map.unlink()
    for i in range(2):
        mapping = folder / f"scoped-{i}.map"
        flags = [STRICT, "--map", mapping] if i == 0 else ["--map", mapping, STRICT]
        p = subprocess.run([*compiler, "build", *flags, app, "-o", out],
                           capture_output=True, timeout=15)
        assert p.returncode == 2 and WRITE.encode() in p.stderr, p
        assert not mapping.exists() and not out.exists()
        image = folder / f"scoped-{i}"
        subprocess.run([*compiler, "build", *flags, HERE / "scoped.oil", "-o", image],
                       check=True, timeout=15)
        actual = image.read_bytes(), mapping.read_bytes()
        assert actual == expected
        image.unlink()
        mapping.unlink()


def build(compiler, sources, out, target, strict=False, command="build"):
    flags = [STRICT] if strict else []
    subprocess.run([*compiler, command, *flags, *sources, "-o", out, "--target", target],
                   check=True, timeout=30)
    return out


def verify(folder):
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]
    seed = [BOOT / "seeds" / f"oil-{host}"]
    examples = {
        "oil": [BOOT / "oil.oil"],
        "scoped": [HERE / "scoped.oil"],
        "model": [BOOT / "models" / "bug.oil", BOOT / "models" / "counter.oil"],
    }
    images = {}
    for target in TARGETS:
        for name, paths in examples.items():
            command = "model" if name == "model" else "build"
            images[name, target] = build(seed, paths, folder / f"{name}-{target}", target, command=command)

    for cpu, key in TARGETS.items():
        if cpu != host and not os.environ.get(key):
            continue
        runner = [] if cpu == host else [os.environ[key]]
        compiler = [*runner, images["oil", cpu]]
        good, bad = cases(compiler, folder)
        diagnostics(compiler, folder)
        for target in TARGETS:
            for name, paths in examples.items():
                command = "model" if name == "model" else "build"
                out = build(compiler, paths, folder / f"{name}-{cpu}-{target}", target,
                            strict=True, command=command)
                assert out.read_bytes() == images[name, target].read_bytes(), (name, cpu, target)
                if name == "scoped" and target == cpu:
                    p = subprocess.run([*runner, out], capture_output=True, check=True, timeout=10)
                    assert p.stdout == b"17\n17\n42\n" and not p.stderr, p
        print(f"{cpu} verified {good} accepted, {bad} strict-only rejections, legacy diagnostics, "
              "both target rebuilds and scoped output")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        verify(Path(temp))
