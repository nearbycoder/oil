"""Replay boundary cases against the current seed and staged compiler on both hosts."""
import subprocess

from . import run


def programs():
    # Every byte of a long field name matters, including at word boundaries.
    # Reorder the constructor and read back both values. A false match would
    # reject a declaration as a duplicate or change an emitted field move.
    rows = []
    for length in (1, 7, 8, 9, 15, 16, 17, 24, 25, 129):
        for k in sorted({0, length // 2, length - 1, min(7, length - 1), min(8, length - 1)}):
            a = "a" * length
            b = a[:k] + "b" + a[k + 1:]
            rows.append((f"Box{len(rows)}", a, b))
    declarations = [f"record {r}({a}:u8,{b}:u16);" for r, a, b in rows]
    calls = [f"if true{{let p={r}({b}:65535,{a}:255);print(p.{a});print(p.{b});}};" for r, a, b in rows]
    yield "\n".join([*declarations, "fn main()->unit needs{stdout}{", *calls, "}"]), True

    # Nested signed and unsigned fields share call frames with positional,
    # labeled and base-only constructors. Use guards in both operand orders.
    yield """
    const LIMIT:u64=255;
    record Packet<T>(seq:u8,tag:T,delta:i64[-3..=3]);
    fn main()->unit needs{stdout}{
        let p=Packet(4,"tag",-3,);
        let q=Packet(tag:p.tag,delta:step(p.delta,),..Packet(seq:next(p),..p,),);
        print(q.seq); print(q.delta); print(Packet(..q).tag)
    }
    fn step(n:i64[-3..=3])->i64[-3..=3]{if n<3{n+1}else{n}}
    fn next<T>(p:Packet<T>)->u8{
        if LIMIT>p.seq{if p.delta>=0{p.seq}else{p.seq+1}}else{LIMIT}
    }
    """, True
    yield """
    record Duo(a:u8,b:u8);
    fn f(p:Duo)->u64{
        if 0<p.a { if p.b!=0 { wrap_add(16/p.b,16/p.a) } else { 16/p.a } } else { 0 }
    }
    fn main()->unit needs{stdout}{print(f(Duo(8,2)))}
    """, True

    # Reusing a slot for product storage must hide the previous name.
    yield ("record Duo(a:u8,b:u8);fn first(x:u8,retired:u8)->u8{retired}"
           "fn second(p:Duo)->u8{retired}fn main()->unit{}"), False
    yield ("record Duo(a:u8,b:u8);fn main()->unit{if true{let x=0;let old=1;};"
           "let r=Duo(2,3);let y=old;}"), False
    prefix = "record R(x:u8,y:i64[-1..=2]);fn id(v:u8)->u8{v}fn main()->unit{let r=R(1,-1);let s="
    for expr in (
        "R()", "R(1)", "R(1,0,5)", "R(1,0,unknown)", "R(1,0,id(256))", "R(1,y:0)",
        "R(y:0,1)", "R(y:0,y:1)", "R(z:0)", "R(y:1)", "R(y:-2,x:0)", "R(x:256,..r)",
        "R(x:true,..r)", "R(x:id(1),..1)", "R(x:2,..r,x:1)", "R(1 0)", "R(x:0 y:0)",
        "R(1,,0)", "R(1,0,,)", "R(1,0", "id(1 2)", "id(1,,)", "id(1,", "id(256,)",
        "R(1,0).missing", "R(..r).x.missing", "R(x:R(y:2,x:256).x,..r)",
    ):
        yield prefix + expr + ";}", False


def verify(work):
    path = work / "edge.oil"
    image, sidecar = work / "edge", work / "edge.map"
    for source, valid in programs():
        path.write_text(source)
        expected = {}
        for host, seed in run.recovery.integrated.SEEDS.items():
            runner = run.language.runner(host, run.original.HOST)
            for compiler in (work / run.CURRENT / seed, work / f"oil-{host}"):
                for mode in ("--detail", "--all"):
                    p = subprocess.run([*runner, compiler, "check", "--json", mode, path.name],
                                       cwd=work, capture_output=True, timeout=15)
                    result = p.returncode, p.stdout, p.stderr
                    if (p.returncode != (0 if valid else 2) or not p.stdout or p.stderr or
                            expected.setdefault((host, mode), result) != result):
                        raise ValueError(f"{host}/{mode}: check changed for {source}: {p}")
                if valid:
                    for target in run.compare.TARGETS:
                        for flags in ([], ["--must-use", "--strict-borrows", "--reachable"]):
                            run.build([*runner, compiler, "build", *flags, "--map", sidecar.name,
                                       path.name, "-o", image.name, "--target", target], work)
                            data = image.read_bytes(), sidecar.read_bytes()
                            if expected.setdefault((target, tuple(flags)), data) != data:
                                raise ValueError(f"{host}/{target}/{flags}: image or map changed for {source}")
                            image.unlink()
                            sidecar.unlink()
