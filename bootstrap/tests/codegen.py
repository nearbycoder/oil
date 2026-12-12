"""Compare emitted programs with independently computed 64-bit results."""
import os
import platform
import random
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MASK = 2**64 - 1


def program():
    functions = []
    actions = []
    expected = []

    def check(expression, value):
        actions.append(f"print({expression});")
        expected.append(f"{value}\n")

    # Same low twelve FNV bits as print1, print3, write1, write3.
    for n in (3162, 3160, 2161, 2163):
        functions.append(f"fn collision{n}()->u64{{{n}}}")
        check(f"collision{n}()", n)
    actions.append('write("ab");write(12);print("cd");print(34);')
    expected.append("ab12cd\n34\n")
    check("1 | 6 ^ 3 & 3 + 2 * 4", 1 | (6 ^ (3 & 11)))
    check("if 3 + 4 == 7 || 6 > 7 && 1 < 0 {11} else {99}", 11)
    check("if 1 >= 1 && 2 <= 3 && 3 != 1 {91} else {0}", 91)
    # Sizes straddling all immediate, frame access and stack cleanup encodings.
    for width in (1, 7, 8, 15, 16, 17, 31, 32, 33, 47, 48, 49, 63):
        for delta in (-1, 0, 1):
            n = 2**width + delta
            check(str(n), n)
    for count in range(1, 17):
        params = ",".join(f"p{i}:u64" for i in range(count))
        args = ",".join(str(37 * (i + 1)) for i in range(count))
        result = "0"
        for i in range(count):
            result = f"wrap_add({result},wrap_mul(p{i},{i+1}))"
        functions.append(f"fn args{count}({params})->u64{{{result}}}")
        check(f"args{count}({args})", 37 * sum(i * i for i in range(1, count + 1)))
    locals_ = "".join(f"let local{i}={i*i};" for i in range(64))
    writes = "".join(f"print(local{i});" for i in range(64))
    functions.append(f"fn locals()->unit needs{{stdout}}{{{locals_}{writes}}}")
    actions.append("locals();")
    expected.extend(f"{i*i}\n" for i in range(64))
    # Loop index, bound and fold accumulator can straddle the short frame
    # displacements independently. Exercise both empty and taken back edges.
    for count in (0, 13, 14, 15, 16, 59):
        pad = "".join(f"let pad{i}={i};" for i in range(count))
        functions.append(f"fn series{count}(n:u64)->u64{{{pad}"
                         "fold i in range(n) with x=7 {wrap_add(x,i)}}")
        for n in (0, 1, 2, 17, 1000):
            check(f"series{count}({n})", 7 + n*(n-1)//2)
    functions.append("fn visit(n:u64)->u64 needs{native}{let init=put_cell(5,111);"
                     "for i in range(n){let x=put_cell(5,i);};cell(5)}")
    for n in (0, 1, 20):
        check(f"visit({n})", n-1 if n else 111)

    # Keep operands dynamic and distinguish argument order for subtraction.
    rng = random.Random(131)
    operations = {
        "wrap_add": lambda a, b: (a + b) & MASK,
        "wrap_sub": lambda a, b: (a - b) & MASK,
        "wrap_mul": lambda a, b: a * b & MASK,
        "sat_add": lambda a, b: min(a + b, MASK),
        "sat_sub": lambda a, b: max(a - b, 0),
    }
    for op, oracle in operations.items():
        functions.append(f"fn do_{op}(a:u64,b:u64)->u64{{{op}(a,b)}}")
        for a, b in [(0, 0), (0, 1), (1, 0), (MASK, 1), (MASK, MASK),
                     (1, MASK), (1 << 63, 1 << 63)] + [
                         (rng.getrandbits(64), rng.getrandbits(64)) for _ in range(64)]:
            check(f"do_{op}({a},{b})", oracle(a, b))
    # Single-token right operands use immediates or direct frame accesses.
    # Exercise high bits and long displacements in both instruction sets.
    for i, n in enumerate(sorted({0, 3, 5, 9, 4095, 4096, 0x87654321abfedcba, MASK} |
                                 {2**bit + delta for bit in (1, 7, 16, 31, 32, 48, 63)
                                  for delta in (-1, 0, 1)})):
        x = rng.getrandbits(64)
        lines = []
        for expr, number in [
            (f"wrap_add(x,{n})", (x+n)&MASK), (f"wrap_sub(x,{n})", (x-n)&MASK),
            (f"wrap_mul(x,{n})", (x*n)&MASK), (f"x & {n}", x&n),
            (f"x | {n}", x|n), (f"x ^ {n}", x^n),
        ]:
            lines.append(f"print({expr});")
            expected.append(f"{number}\n")
        functions.append(f"fn bits{i}(x:u64)->unit needs{{stdout}}{{" + "".join(lines) + "}")
        actions.append(f"bits{i}({x});")
    for count in (2, 16, 17, 61):
        pad = "".join(f"let v{i}=wrap_add(a,{i});" for i in range(count))
        rhs = f"v{count-1}"
        functions.append(f"fn slot{count}(a:u64)->unit needs{{stdout}}{{{pad}"
                         f"print(wrap_mul(a,{rhs}));print(wrap_sub(a,{rhs}));"
                         f"print(a|{rhs});print(a&{rhs});print(a^{rhs})}}")
        a = 0x8123456789abcdef
        b = a+count-1
        actions.append(f"slot{count}({a});")
        expected.extend(f"{n}\n" for n in ((a*b)&MASK, (a-b)&MASK, a|b, a&b, a^b))
    check("wrap_mul(put_cell(5,8),if true{let v=put_cell(5,7);2}else{2})", 16)
    check("cell(5)", 7)
    functions.append("fn nearby(a:u64)->u64 needs{native}{let x=a;let y:u64=x;"
                     "let old=put_cell(11,0);let n=y;"
                     "while n>cell(11){let saved=put_cell(11,wrap_add(cell(11),1));};cell(11)}")
    check("nearby(12)", 12)
    # Every power, adjacent nonpowers and all register-width boundaries.
    for shift in range(64):
        divisor = 1 << shift
        functions.append(f"fn q{shift}(n:u64)->u64{{n/{divisor}}}")
        functions.append(f"fn r{shift}(n:u64)->u64{{n%{divisor}}}")
        for n in (0, divisor-1, divisor, divisor+1, MASK, rng.getrandbits(64)):
            check(f"q{shift}({n})", n // divisor)
            check(f"r{shift}({n})", n % divisor)
        check(f"{MASK}/{divisor+1}", MASK // (divisor+1))
        check(f"{MASK}%{divisor+1}", MASK % (divisor+1))
    # Both reciprocal encodings, powers of ten, each power-of-two boundary,
    # the largest representable multiple of d, and arbitrary high numerators.
    divisors = {2**k + delta for k in range(1, 64) for delta in (-1, 1)}
    divisors.update(10**k for k in range(1, 20))
    divisors.update(rng.randrange(1, MASK + 1) for _ in range(96))
    divisors.update((3, 7, 14, 21, 63, 101, MASK, MASK - 1))
    for i, d in enumerate(sorted(divisors)):
        functions.append(f"fn divide{i}(n:u64)->unit needs{{stdout}}{{print(n/{d});print(n%{d})}}")
        top = MASK - (MASK % d)
        for n in (0, d-1, d, (d+1)&MASK, top-1, top, min(top+1, MASK), MASK,
                  rng.getrandbits(64), rng.getrandbits(64)):
            actions.append(f"divide{i}({n});")
            expected.extend((f"{n // d}\n", f"{n % d}\n"))
    check("put_cell(13,999999999999)/100%7", 999999999999 // 100 % 7)
    check("cell(13)", 999999999999)
    # Constant-valued blocks can still have effects. Preserve both operands.
    check("put_cell(3,1024)/(if true {let side=put_cell(3,5); 8} else {8})", 128)
    check("cell(3)", 5)
    check("put_cell(2,8192)/8%31", 1024 % 31)
    check("cell(2)", 8192)
    functions.append("fn roundtrip(i:u64,v:u64)->u64 needs{native}{"
                     "let result=put_cell(i,v);wrap_add(cell(i),result)}")
    check("roundtrip(4194303,313)", 626)
    check("put_cell(0,put_cell(1,27))", 27)
    check("wrap_sub(cell(0),wrap_mul(cell(1),2))", MASK - 26)
    check("argc()", 3)
    # Successful results retain all 64 bits, including the former tag boundary.
    functions.append("fn unwrap(r:result)->u64{match r{ok(n){n} err(e){e}}}")
    for i, (expr, oracle) in enumerate([
        ("n/1", lambda n: n),
        ("n%18446744073709551615", lambda n: n % MASK),
        ("(n/2)|9223372036854775808", lambda n: n//2 | 1 << 63),
        ("(n/2)^9223372036854775808", lambda n: n//2 ^ 1 << 63),
        ("n/2", lambda n: n//2),
        ("(n/3)*1", lambda n: n//3),
        ("(n/2)|(n%31)", lambda n: (n//2)|(n%31)),
        ("(n/2)^(n%7)", lambda n: (n//2)^(n%7)),
        ("(n & 255) % 18446744073709551615", lambda n: n & 255),
        ("120 / ((n & 3) | 1)", lambda n: 120//((n & 3)|1)),
        ("63 / ((if n==0 {9} else {12}) / 3)", lambda n: 21 if n==0 else 15),
        ("25 / ((if n==0 {5} else {7}) % 100)", lambda n: 5 if n==0 else 3),
    ]):
        functions.append(f"fn safe{i}(n:u64)->result{{ok({expr})}}")
        for n in (0, 1, 2, 3, 1 << 63, MASK):
            check(f"unwrap(safe{i}({n}))", oracle(n))
    check("18446744073709551615*1", MASK)
    check("6148914691236517205*3", MASK)
    check("4294967296*4294967295", (1 << 32) * ((1 << 32) - 1))
    functions.append("fn main()->unit needs{args,native,stdout}{" + "".join(actions) + "}")
    return "\n".join(functions), "".join(expected).encode()


def main():
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    runners = {host: []}
    if host == "x64" and os.environ.get("QEMU_AARCH64"):
        runners["arm64"] = [os.environ["QEMU_AARCH64"]]
    text, expected = program()
    cases = [(text, expected, 0)]
    for expr in ("cell(i)", "put_cell(i,123)"):
        for index in (4194304, MASK):
            source = (f"fn test(i:u64)->unit needs{{native,stdout}}{{print({expr})}}"
                      f"fn main()->unit needs{{native,stdout}}{{test({index})}}")
            cases.append((source, b"", 2))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        source = folder / "test.oil"
        for expr, error in [
            ("4294967296*4294967296", "multiplication overflow"),
            ("(n/2)*3", "multiplication overflow"),
            ("10/(n/2)", "division by zero"),
            ("10/((n%3)^1)", "division by zero"),
            ("10/((if n==0 {2} else {5})%5)", "division by zero"),
        ]:
            source.write_text(f"fn test(n:u64)->result{{ok({expr})}} fn main()->unit{{}}")
            for arch, runner in runners.items():
                compiler = [*runner, ROOT / "seeds" / f"oil-linux-{arch}"]
                result = subprocess.run([*compiler, "check", source], capture_output=True, timeout=5)
                assert result.returncode == 2 and error.encode() in result.stderr, (expr, result)
        for index, (text, output, status) in enumerate(cases):
            source.write_text(text)
            images = {}
            for arch, runner in runners.items():
                compiler = [*runner, ROOT / "seeds" / f"oil-linux-{arch}"]
                for target in ("x64", "arm64"):
                    exe = folder / f"app-{index}-{arch}-{target}"
                    subprocess.run([*compiler, "build", source, "-o", exe,
                                    "--target", f"linux-{target}"], check=True, timeout=20)
                    assert images.setdefault(target, exe.read_bytes()) == exe.read_bytes()
                    if arch == target:
                        result = subprocess.run([*runner, exe, "a", "b", "c"],
                                                capture_output=True, timeout=10)
                        assert (result.returncode, result.stdout, result.stderr) == (status, output, b""), result
        print(f"Verified {expected.count(bytes([10]))} results and {len(cases)-1} faults on {', '.join(runners)}")


if __name__ == "__main__":
    main()
