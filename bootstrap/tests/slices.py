"""Cross-build opaque slices and compare reads, writes and failures with a byte oracle."""
import os
import platform
import random
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIZE = 1 << 25
MAX = (1 << 64) - 1


def program():
    # Parameters keep dynamic invalid spans distinct from static errors.
    source = ["""
fn region(start:u64,n:u64)->slice { packed_slice(start,n) }
fn num(b:bool)->u64 { if b {1} else {0} }
fn report(r:result)->unit needs{stdout} {
    match r {ok(n){print(n)} err(e){write("E");print(e)}}
}
fn probe(a:u64,b:u64,c:u64,d:u64,i:u64,v:u64)->unit needs{native,stdout} {
    let area = region(a,b);
    let child = subslice(area,c,d);
    print(num(slice_valid(area)));
    print(num(slice_valid(child)));
    print(slice_len(child));
    report(slice_get(child,i));
    report(slice_put(child,i,v));
    report(slice_get(child,i))
}
fn main()->unit needs{native,stdout} {
    let s = fold i in range(3) with view = region(0,5) {subslice(view,1,wrap_sub(4,i))};
    print(slice_len(s));
"""]
    out = ["2"]
    rng = random.Random(197)
    memory = {}

    def probe(a, b, c, d, i, v):
        source.append(f"probe({a},{b},{c},{d},{i},{v});")
        valid = a + b <= SIZE
        child = valid and c + d <= b
        out.extend([str(int(valid)), str(int(child)), str(d if child else 0)])
        if not child or i >= d:
            out.extend(["E34" if child else "E22"] * 3)
            return
        address = a+c+i
        out.append(str(memory.get(address, 0)))
        if v <= 255:
            memory[address] = v
            out.append(str(v))
        else:
            out.append("E34")
        out.append(str(memory.get(address, 0)))

    for a, b in [(0, SIZE), (SIZE, 0), (SIZE, 1), (MAX, 2), (1, MAX),
                 (SIZE-1, 1), (0, 0), (7, 34), (9, 10)]:
        for c, d in [(0, b), (0, 0), (b, 0), (MAX, 2), (2, MAX),
                     (1, b), (0, 1), (max(b-1,0), 1)]:
            for i, v in [(0, 255), (0, 256), (max(d-1,0), 0), (d, 1), (MAX, 255)]:
                probe(a,b,c,d,i,v)
    for _ in range(350):
        a = rng.choice([0, 5, SIZE - 128])
        b = rng.randrange(1, 129)
        c = rng.randrange(b+1)
        d = rng.randrange(b-c+2)
        probe(a,b,c,d,rng.randrange(d+1),rng.randrange(300))
    # Detect adjacent writes even when the next probe never reads the sentinel.
    for start in (0, SIZE-128):
        for i in range(128):
            source.append(f"print(packed_get({start+i}));")
            out.append(str(memory.get(start+i, 0)))
    return "\n".join(source)+"}", ("\n".join(out)+"\n").encode()


def verify():
    arch = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    runners = {arch: []}
    for target, key in (("x64","QEMU_X86_64"),("arm64","QEMU_AARCH64")):
        if target != arch and os.environ.get(key):
            runners[target] = [os.environ[key]]
    source, expected = program()
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        generated = base / "probe.oil"
        generated.write_text(source)
        images = {}
        for cpu, runner in runners.items():
            compiler = [*runner, ROOT / "seeds" / f"oil-linux-{cpu}"]
            for index, (src, wanted) in enumerate([(generated, expected),
                                                   (ROOT/"slices.oil", b"255\n255\nerror 34\n0\n")]):
                for target in ("x64", "arm64"):
                    exe = base / f"probe-{index}-{cpu}-{target}"
                    subprocess.run([*compiler, "build", src, "-o", exe,
                                    "--target", "linux-"+target], check=True, timeout=15)
                    assert images.setdefault((index,target),exe.read_bytes()) == exe.read_bytes()
                    if cpu == target:
                        result = subprocess.run([*runner,exe], capture_output=True, timeout=10)
                        assert result.returncode == 0 and result.stdout == wanted and not result.stderr, result
            for body, reason in [
                ("let a=packed_slice(33554432,1);", "slice outside workspace"),
                (f"let a=packed_slice({MAX},2);", "slice outside workspace"),
                ("let a=packed_slice(12,33554421);", "slice outside workspace"),
                ("let x:slice=3;", "binding type mismatch"),
                ("let x:u64=packed_slice(0,0);", "binding type mismatch"),
                ("let x=slice_get(0,0);", "invalid arguments"),
                ("let x=subslice(1,2,3);", "invalid arguments"),
                ("let x=slice_put(packed_slice(0,1),0,0);", "missing effect"),
                ("let x=slice_get(packed_slice(0,1),0);", "missing effect"),
                ("let x=packed_slice(0,1)+1;", "operator type mismatch"),
                ("let x=packed_slice(0,1);let y=x==x;", "invalid comparison"),
                ("let x=packed_slice(0,1);let y=ok(x);", "result requires"),
            ]:
                bad = base / "bad.oil"
                bad.write_text(f"fn main()->unit{{{body}}}")
                r = subprocess.run([*compiler, "check", bad], capture_output=True, timeout=5)
                assert r.returncode == 2 and reason.encode() in r.stderr, (body, r)
            print(f"Verified {len(expected.splitlines())} slice observations and 12 rejections on linux-{cpu}")


if __name__ == "__main__":
    verify()
