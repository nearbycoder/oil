"""Check scoped slice borrows with temporary, self-reproducing Linux compilers."""
import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
TARGETS = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}


def main(body=""):
    return "fn main()->unit needs{native}{" + body + "}"


LOAN = "let s=packed_slice(1,4); borrow v=s; "
ESCAPE = "borrowed slice escapes block"
UNMARKED = "borrowed slice requires borrow parameter"
WRITE = "cannot write through borrowed slice"
READ = "fn read(borrow p:slice)->u64[0..=33554432]{slice_len(p)}"


def accepted():
    # The contextual keyword must not change existing calls or tail expressions.
    yield main("borrow(1); let borrow=packed_slice(0,1); let x=keep(borrow);") + """
        fn borrow(borrow:u64)->unit{}
        fn keep(borrow:slice)->slice{borrow}
    """
    yield main("""
        let s=packed_slice(1,4);
        if true { borrow v:slice=s; let a=v; let n=slice_len(a); };
        let v=s;
        let r=slice_put(v,0,13);
    """)
    yield main(LOAN + """
        let a:slice=(v);
        let n=fold i in range(4) with acc=0 {
            borrow head=subslice(a,i,1);
            if slice_valid(head) {wrap_add(acc,read(head))} else {acc}
        };
        let total=read(s);
        let tail=read(subslice(v,1,3));
    """) + READ
    # Forward calls, mixed signatures and a normal return independent of the loan.
    yield main(LOAN + "let t=choose(s,v,s,true); let r=slice_put(t,0,1);") + """
        fn choose(borrow a:slice,borrow b:slice,c:slice,k:bool)->slice {
            let n=read(a);
            let m=read(b);
            c
        }
    """ + READ
    yield READ + """
        fn inspect(borrow v:slice)->result needs{native} {
            let b=try slice_get(v,0);
            ok(wrap_add(b,read(v)))
        }
    """ + main(LOAN + "let r=inspect(v);")
    # A loan takes neither a nominal parameter entry nor a hidden result tag.
    yield """
        record Pair(lo:u64,hi:u64);
        fn check(p:Pair,borrow view:slice,r:result,n:u64[0..=4])->bool {
            slice_len(view)==n && p.lo<=p.hi
        }
    """ + main(LOAN + "let a=check(Pair(1,2),v,ok(3),4); let b=check(Pair(1,2),s,err(3),0);")
    # A borrow occupies one signature digit, even at the argument limit.
    params = ",".join(f"borrow p{i}:slice" for i in range(16))
    args = ",".join(["v", "s"] * 8)
    yield f"fn all({params})->unit{{}}" + main(LOAN + f"all({args})")


def rejected():
    yield main("borrow v=7;"), "borrow requires slice"
    yield main("borrow v:u64=7;"), "borrow requires slice"
    yield main("borrow v=try ok(1);"), "borrow requires slice"
    yield "fn f(borrow v:bytes)->unit{}" + main(), "borrow requires slice"
    yield "export fn f(borrow v:slice)->unit{}" + main(), "export cannot borrow"
    yield main(LOAN + "borrow v=s;"), "shadowed binding"
    yield main(LOAN + "let x:u64=v;"), "binding type mismatch"
    yield main(LOAN + "let x=ok(v);"), "result requires a u64 payload"
    yield main(LOAN + "let x=try v;"), "try expects result"
    yield main(LOAN + "let x=v==v;"), "invalid comparison"
    for call in ["put_cell(0,v)", "slice_get(s,v)", "slice_put(s,v,1)", "slice_put(s,0,v)",
                 "subslice(v,0,v)", "subslice(v,true,1)"]:
        yield main(LOAN + "let x=" + call + ";"), "invalid arguments"
    handler = "fn fetch(n:u64,enabled:bool)->result{ok(n)}"
    yield handler + main(LOAN + "let job=defer(fetch,v);"), "expected u64 input"
    yield handler + main(LOAN + "let x=run(defer(fetch,0),v);"), "wrong service type"
    yield "fn f(borrow v:slice)->result{slice_get(v,0)}" + main(), "missing effect"
    yield "fn f(borrow v:slice)->slice{v}" + main(), ESCAPE
    for tail in ["v", "let a=v; a", "let a:slice=(v); a",
                 "borrow a=v; a", "subslice(v,4,0)", "subslice(subslice(v,0,2),1,1)"]:
        yield "fn f()->slice{" + LOAN + tail + "}" + main(), ESCAPE

    # A borrowed block result is forbidden even if another arm is unborrowed
    # or the resulting view would be consumed immediately.
    for expr in [
        "if true {borrow b=s; b} else {s}",
        "if false {s} else {subslice(v,0,1)}",
        "match ok(1) {ok(n){s} err(e){let a=v; a}}",
        "fold i in range(1) with a=s {borrow b=a; b}",
    ]:
        yield main(LOAN + "let x=slice_len(" + expr + ");"), ESCAPE
    yield main(LOAN + "let x=fold i in range(0) with a=v {s};"), "cannot fold borrowed slice"
    for scope in ["if true", "for i in range(1)", "while false"]:
        yield main(scope + " {borrow b=packed_slice(0,1);}; let n=slice_len(b);"), "unknown binding"
    yield main(LOAN + "if true {let a=v;} else {let n=slice_len(a);}"), "unknown binding"

    for body in [
        "let x=slice_put(v,0,1);",
        "let a:slice=v; let x=slice_put(a,0,1);",
        "let a=subslice(v,0,2); let x=slice_put(subslice(a,0,1),0,1);",
    ]:
        yield main(LOAN + body), WRITE
    yield "fn f(borrow p:slice)->result needs{native}{slice_put(p,0,1)}" + main(), WRITE

    # Rechecking after dependency ordering must enforce the same call rules.
    identity = "fn keep(x:slice)->slice{x}"
    caller = main(LOAN + "let t=keep(subslice(v,1,1));")
    yield identity + caller, UNMARKED
    yield caller + identity, UNMARKED
    yield main(LOAN + "let a=v; let n=f(a);") + "fn f(x:slice)->u64{slice_len(x)}", UNMARKED
    yield "fn f(borrow x:slice)->slice{keep(x)}" + identity + main(), UNMARKED
    mixed = "fn pair(borrow x:slice,y:slice)->unit{}"
    yield mixed + main(LOAN + "pair(v,v)"), UNMARKED
    yield mixed + main(LOAN + "pair(s,true)"), "invalid arguments"
    bounded = "fn at(borrow view:slice,n:u64[0..=3])->unit{}"
    yield bounded + main(LOAN + "at(v,4)"), "argument outside declared range"
    yield READ + main("let n=read(0);"), "invalid arguments"
    yield READ + main(LOAN + "let n=read(v,1);"), "invalid arguments"


def verify_cases(compiler, tmp):
    src = tmp / "case.oil"
    good, bad = list(accepted()), list(rejected())
    for source, message in [(s, None) for s in good] + bad:
        src.write_text(source)
        proc = subprocess.run([*compiler, "check", "--json", src], capture_output=True, timeout=10)
        assert proc.returncode == (2 if message else 0) and not proc.stderr, (source, proc)
        report = json.loads(proc.stdout)
        assert report["ok"] is (message is None), (source, report)
        if message:
            issue, = report["diagnostics"]
            assert issue["message"] == message and issue["file"] == str(src), (source, issue)
            assert 0 <= issue["byte"] < len(source), (source, issue)
        else:
            assert report["diagnostics"] == [], report

    src.write_text("fn f(borrow x:slice)->slice{x}" + main())
    out = tmp / "escaped"
    proc = subprocess.run([*compiler, "build", src, "-o", out], capture_output=True, timeout=10)
    assert proc.returncode == 2 and ESCAPE.encode() in proc.stderr and not out.exists(), proc
    return len(good), len(bad)


def build(compiler, source, out, target):
    subprocess.run([*compiler, "build", source, "-o", out, "--target", target],
                   check=True, timeout=30)
    return out


def verify(tmp):
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]
    runners = {host: []}
    for cpu, key in TARGETS.items():
        if cpu != host and os.environ.get(key):
            runners[cpu] = [os.environ[key]]

    seed = [BOOT / "seeds" / f"oil-{host}"]
    source = BOOT / "oil.oil"
    packet = HERE / "packet.oil"
    # Erase just this fixture's parameter and local markers. The original
    # compiler should emit the same calls, slice operations and stack slots.
    plain = tmp / "plain.oil"
    plain.write_text(packet.read_text().replace("(borrow ", "(").replace("borrow ", "let "))
    images = {}
    for target in TARGETS:
        for name, path in [("oil", source), ("packet", plain), ("slices", BOOT / "slices.oil")]:
            images[name, target] = build(seed, path, tmp / f"{name}-{target}", target)

    for cpu, runner in runners.items():
        compiler = [*runner, images["oil", cpu]]
        good, bad = verify_cases(compiler, tmp)
        for target in TARGETS:
            for name, path, expected in [
                ("oil", source, None),
                ("packet", packet, b"payload bytes 4\ntruncated\nbad checksum\n"),
                ("slices", BOOT / "slices.oil", b"255\n255\nerror 34\n0\n"),
            ]:
                exe = build(compiler, path, tmp / f"{name}-{cpu}-{target}", target)
                assert exe.read_bytes() == images[name, target].read_bytes(), (name, cpu, target)
                if expected is not None and target == cpu:
                    result = subprocess.run([*runner, exe], capture_output=True, check=True, timeout=10)
                    assert result.stdout == expected and not result.stderr, result
        print(f"Verified {cpu} compiler, both target rebuilds, {good} accepted cases, "
              f"{bad} rejections, packet and legacy slice output")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder))
