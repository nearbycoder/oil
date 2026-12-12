"""Compare narrow types with Python values and explicit u64 ranges on both Linux targets."""
import json
import os
from pathlib import Path
import platform
import random
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
TARGETS = ("linux-x64", "linux-arm64")
WIDTHS = (8, 16, 32)


def generated():
    definitions, calls, expected = [], [], []
    rng = random.Random(83061)
    for width in WIDTHS:
        ty = f"u{width}"
        maximum = (1 << width) - 1
        definitions.extend([
            f"fn cap{width}(x:u64)->{ty}{{if {maximum}<x{{0}}else{{x}}}}",
            f"fn low{width}(x:u64)->{ty}{{x & {maximum}}}",
            f"fn one{width}(x:{ty})->{ty}{{if x<{maximum}{{x+1}}else{{0}}}}",
            f"fn mul{width}(x:{ty},y:{ty})->u{width*2}{{x*y}}",
        ])
        values = [0, 1, maximum-1, maximum, maximum+1, (1 << 64)-1]
        values += list(range(256)) if width == 8 else [rng.getrandbits(64) for _ in range(128)]
        for n in values:
            low = n & maximum
            other = rng.getrandbits(width)
            calls.extend([
                f"print(cap{width}({n}));",
                f"print(one{width}(low{width}({n})));",
                f"print(mul{width}(low{width}({n}),{other}));",
            ])
            expected.extend([n if n <= maximum else 0, (low + 1) & maximum, low * other])
    return "\n".join(["fn main()->unit needs{stdout}{", *calls, "}", *definitions]), expected


def failures():
    # @ marks the expected byte in the source after removing the marker.
    for width in WIDTHS:
        ty = f"u{width}"
        past = 1 << width
        maximum = past - 1
        yield f"fn f()->unit{{let @n:{ty}={past};}}", "binding outside declared range"
        yield f"fn f(x:u64)->unit{{let @n:{ty}=x;}}", "binding outside declared range"
        yield f"fn f(x:{ty})->unit{{let @n:{ty}=x+1;}}", "binding outside declared range"
        yield f"fn @f(x:{ty})->{ty}{{x*2}}", "return outside declared range"
        yield f"fn @f(b:bool)->{ty}{{if b{{0}}else{{{past}}}}}", "return outside declared range"
        yield f"fn @f(x:u64)->{ty}{{if x<={past}{{x}}else{{0}}}}", "return outside declared range"
        yield f"fn @f()->{ty}{{{past}}}", "return outside declared range"
        yield f"fn f(x:{ty})->{ty}{{x@-1}}", "possible underflow"
        yield f"fn f(x:{ty})->{ty}{{1@/x}}", "possible division by zero"
        yield f"fn f()->{ty}[0..=@{past}]{{1}}", "integer bound exceeds type"
        yield f"fn f(x:{ty}[@{past}..={past}])->{ty}{{x}}", "integer bound exceeds type"
        yield f"fn f(x:{ty}[{maximum}..=@0])->{ty}{{x}}", "empty integer range"
        yield f"record P(a:{ty});fn f()->P{{P(@{past})}}", "field outside declared range"
        yield f"record P(a:{ty});fn f(p:P)->P{{P(a:@{past},..p)}}", "field outside declared range"
        yield f"fn f()->result<@{ty},u64>{{ok(0)}}", "invalid result payload type"
        yield f"fn f()->result<u64,@{ty}>{{err(0)}}", "invalid result payload type"
        yield f"enum T{{V(@{ty})}}", "invalid variant payload type"
        yield f"export fn f(x:{ty})->u64@{{x}}", "export requires unrestricted parameters"
        yield (f"fn h(x:{ty},s:u64)->result{{ok(x)}}fn f()->unit{{let p=defer(h@,1);}}",
               "handler requires unrestricted parameters")
        for argument in [str(past), "n", "give()+1", "plain()", "wrap_add(1,1)", "if true{0}else{n}"]:
            # A plain return loses the callee's stronger knowledge. Include
            # other constrained positions and forward calls before the error.
            yield (f"fn f(n:u64)->{ty}{{take(give(),true,@{argument})}}"
                   f"fn take(a:{ty},b:bool,c:{ty})->{ty}{{c}}"
                   f"fn give()->{ty}{{{maximum}}} fn plain()->u64{{1}}", "argument outside declared range")
    for wider, narrower in [(16, 8), (32, 8), (32, 16)]:
        yield f"fn @f(x:u{wider})->u{narrower}{{x}}", "return outside declared range"
        yield (f"fn f()->unit{{take(@give())}} fn give()->u{wider}{{1}} fn take(x:u{narrower})->unit{{}}",
               "argument outside declared range")
    yield "fn f(x:u32)->u64{x*x@*2}", "possible multiplication overflow"
    yield "fn f(x:u64)->u8{let n=x@+1;n&255}", "possible addition overflow"
    yield "fn f()->unit{let x:u8=true@;}", "binding type mismatch"
    yield "fn @f()->u8{true}", "return type mismatch"
    yield "fn f(x:@u9)->u64{x}", "unknown type"
    yield "fn id<T>(x:T)->T{x} fn @f(x:u8)->u8{id(x)}", "return outside declared range"
    yield "fn @f()->u8{fold i in range(0) with x=256{1}}", "return outside declared range"


def run(args, status=0):
    p = subprocess.run(args, capture_output=True, timeout=30)
    assert p.returncode == status, p
    return p


def verify(compilers, folder):
    source, expected = generated()
    packet = (HERE / "widths.oil").read_text()
    maximum = (1 << 32) - 1
    sample = [255 + 65535 + maximum, 65535 + maximum, maximum // 7, maximum**2, 255, 250, maximum]
    path = folder / "test.oil"
    images = {}
    for cpu, (compiler, _) in compilers.items():
        for label, program, numbers in [("packet", packet, sample), ("generated", source, expected)]:
            # Desugaring to the equivalent proven range must preserve code generation.
            explicit = re.sub(r"\bu(8|16|32)\b(?!\[)", lambda m: f"u64[0..={(1 << int(m[1])) - 1}]", program)
            explicit = re.sub(r"\bu(8|16|32)\[", "u64[", explicit)
            for i, text in enumerate((program, explicit)):
                path.write_text(text)
                for target in TARGETS:
                    dest = folder / f"{label}-{cpu}-{target}-{i}"
                    run([*compiler, "build", path, "-o", dest, "--target", target])
                    data = dest.read_bytes()
                    assert images.setdefault((label, target), data) == data, dest
                    if target in compilers and i == 0:
                        p = run([*compilers[target][1], dest])
                        assert not p.stderr and p.stdout == "".join(f"{n}\n" for n in numbers).encode(), p
        dest = folder / "invalid"
        for count, (marked, message) in enumerate(failures(), 1):
            path.write_text(marked.replace("@", "") + " fn main()->unit{}")
            p = run([*compiler, "check", "--json", path], 2)
            issue, = json.loads(p.stdout)["diagnostics"]
            assert issue["message"] == message and issue["byte"] == marked.index("@"), (marked, issue)
            if "range" in message or "bound" in message or "possible" in message:
                assert issue["code"] == "range", issue
            p = run([*compiler, "build", path, "-o", dest], 2)
            assert not dest.exists() and p.stderr == f"{message} {marked.index('@')}\n".encode(), p
        for width in WIDTHS:
            for arg in ("", "true"):
                path.write_text(f"fn main()->unit{{f(1,{arg})}} fn f(a:u8,x:u{width})->unit{{}}")
                p = run([*compiler, "check", "--json", "--detail", path], 2)
                issue, = json.loads(p.stdout)["diagnostics"]
                assert issue["code"] == ("call.type" if arg else "call.missing"), issue
                assert issue["expectedType"] == f"u{width}" and issue["parameter"] == "x", issue
        print(f"{cpu} passed {len(sample)+len(expected)} values, {count} rejected builds and 6 call diagnostics")


if __name__ == "__main__":
    seeds = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE.parents[1] / "seeds"
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]
    compilers = {}
    for cpu, key in zip(TARGETS, ("QEMU_X86_64", "QEMU_AARCH64")):
        if cpu == host or os.environ.get(key):
            runner = [] if cpu == host else [os.environ[key]]
            compilers[cpu] = ([*runner, seeds / f"oil-{cpu}"], runner)
    with tempfile.TemporaryDirectory() as folder:
        verify(compilers, Path(folder))
