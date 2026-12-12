"""Exercise unsigned comparisons, literal operands and control flow on Linux."""
import argparse
import operator
import os
import platform
import random
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
EMULATORS = {"x64": "QEMU_X86_64", "arm64": "QEMU_AARCH64"}
MASK = 2**64 - 1
COMPARE = {
    "==": operator.eq, "!=": operator.ne, "<": operator.lt,
    ">": operator.gt, "<=": operator.le, ">=": operator.ge,
}


def properties():
    rng = random.Random(713)
    values = {0, 1, MASK, 0xFFF000, 0x1000000, 1 << 63}
    for boundary in (128, 4096, 2**31, 2**32, 2**64 - 2**31, 2**64 - 128):
        values.update((boundary - 1, boundary, boundary + 1))
    values.update(rng.getrandbits(64) for _ in range(12))
    functions = ["fn bit(b:bool)->u64{if b{1}else{0}}"]
    actions = []
    expected = []

    # Execute both a direct branch and a comparison passed as a bool.
    # The parameter and the last local need different frame displacements.
    for i, n in enumerate(sorted(values)):
        lines = [f"let v{j}=wrap_add(y,{j});" for j in range(17)]
        for rhs in (str(n), "y", "v16"):
            for op in COMPARE:
                lines.append(f"print(if x{op}{rhs}{{1}}else{{0}});")
                lines.append(f"print(bit(x{op}{rhs}));")
        for expr in ("wrap_add(x,{})", "wrap_sub(x,{})", "wrap_mul(x,{})", "x&{}", "x|{}", "x^{}"):
            lines.append(f"print({expr.format(n)});")
        functions.append(f"fn p{i}(x:u64,y:u64)->unit needs{{stdout}}{{" + "".join(lines) + "}")
        for x in (n, (n - 1) & MASK, (n + 1) & MASK, (n + 16) & MASK, rng.getrandbits(64)):
            actions.append(f"p{i}({x},{n});")
            for rhs in (n, n, (n + 16) & MASK):
                for compare in COMPARE.values():
                    expected.extend([int(compare(x, rhs))] * 2)
            expected.extend(((x + n) & MASK, (x - n) & MASK, (x * n) & MASK, x & n, x | n, x ^ n))
    functions.append("fn main()->unit needs{stdout}{" + "".join(actions) + "}")
    return "\n".join(functions), "".join(f"{x}\n" for x in expected).encode()


def cases():
    source, expected = properties()
    yield "properties", source, expected, 0
    # Both actual arguments must run once, in order, even when their
    # ranges are exact. Keep ordinary calls for near matches.
    yield "forwarded", """
        fn main()->unit needs{stdout}{
            let high=18446744073709551615;
            print(diff(left(),right()));
            print(sum(high,1));
            print(product(high,high));
            print(up(high,1));
            print(down(0,1));
            print(reverse(3,9));
            print(twice(4,5));
            print(noisy(2,3))
        }
        fn left()->u64[9..=9] needs{stdout}{print("left");9}
        fn right()->u64[3..=3] needs{stdout}{print("right");3}
        fn diff(a:u64,b:u64)->u64{wrap_sub(a,b)}
        fn sum(a:u64,b:u64)->u64{wrap_add(a,b)}
        fn product(a:u64,b:u64)->u64{wrap_mul(a,b)}
        fn up(a:u64,b:u64)->u64{sat_add(a,b)}
        fn down(a:u64,b:u64)->u64{sat_sub(a,b)}
        fn reverse(a:u64,b:u64)->u64{wrap_sub(b,a)}
        fn twice(a:u64,b:u64)->u64{wrap_add(a,a)}
        fn noisy(a:u64,b:u64)->u64 needs{stdout}{print("body");wrap_add(a,b)}
    """, f"left\nright\n6\n0\n1\n{MASK}\n0\n6\n8\nbody\n5\n".encode(), 0
    yield "branches", (HERE / "branches.oil").read_text(), (
        b"10\n20\n30\n40\n50\n60\n123456789\n70\n80\n90\n100\n110\n400\n7\n41\n42\n43\n44\n"
    ), 0
    # The false branch must clear a body larger than the AArch64 B.cond range.
    far = ('fn skip(n:u64)->u64{if n==0{let s="' + "a" * (1 << 20) +
           '";7}else{9}}fn main()->unit needs{stdout}{print(skip(0));print(skip(1))}')
    yield "far", far, b"7\n9\n", 0
    for index in (4194304, MASK):
        yield f"trap{index}", f"fn main()->unit needs{{native,stdout}}{{print(cell({index}))}}", b"", 2
    yield "loop", (HERE / "loop.oil").read_text(), f"{32768 * (137 * 3 + 119)}\n".encode(), 0


def invalid(directory, compiler):
    for text, reason in [
        (f"let x={MASK}+1;", b"addition overflow"),
        ("let x=0-1;", b"underflow"),
        (f"let x={MASK}*2;", b"multiplication overflow"),
        ("let x=fold i in range(3) with x=0{x+1};", b"addition overflow"),
        ("if 1==true{};", b"operator type mismatch"),
        ("if cell(0)==0{};", b"missing effect"),
        ("let n=sum(1,2);", b"missing effect"),
        ("let n=diff(2,0);", b"argument outside declared range"),
    ]:
        source = directory / "invalid.oil"
        source.write_text(
            "fn sum(a:u64,b:u64)->u64 needs{stdout}{wrap_add(a,b)}"
            "fn diff(a:u64,b:u64[1..=9])->u64{wrap_sub(a,b)}"
            "fn main()->unit{" + text + "}"
        )
        proc = subprocess.run([compiler, "check", source], capture_output=True, timeout=5)
        assert proc.returncode == 2 and reason in proc.stderr, (text, proc)


def build(command, source, arch, output):
    subprocess.run([*command, "build", source, "-o", output, "--target", f"linux-{arch}"],
                   check=True, timeout=30)


def check_sizes(directory, compiler, arch):
    # Subtract a function with the same signature and frame so changes to the
    # runtime and ELF headers do not decide the instruction budget.
    def size(name, body):
        source = directory / f"{name}.oil"
        source.write_text(
            "fn sum(x:u64,y:u64)->u64{wrap_add(x,y)}"
            "fn f(a:u64)->u64 needs{native}{" + body + "}fn main()->unit{}"
        )
        image = directory / f"{name}-{arch}"
        build([compiler], source, arch, image)
        return image.stat().st_size

    base = size("base", "a")
    for name, expression, limit in [
        ("branch", "if a<127{1}else{2}", 25 if arch == "x64" else 24),
        ("add", "wrap_add(a,11)", 4),
        ("forwarded-add", "sum(a,11)", 4),
        ("load", "cell(4095)", 4),
    ]:
        delta = size(name, expression) - base
        assert delta <= limit, (arch, expression, delta, limit)


def execute(command, expected, status):
    proc = subprocess.run(command, capture_output=True, timeout=15)
    if (proc.returncode, proc.stderr, proc.stdout) != (status, b"", expected):
        index = next((i for i, pair in enumerate(zip(expected, proc.stdout))
                      if pair[0] != pair[1]), min(len(expected), len(proc.stdout)))
        raise AssertionError((command, proc.returncode, proc.stderr, index,
                              expected[index:index+48], proc.stdout[index:index+48]))


def time_loop(before, after, expected):
    # Alternate the launch order. Do not apply a speed threshold on shared hosts.
    samples = {before: [], after: []}
    for i in range(33):
        for image in ((before, after) if i % 2 == 0 else (after, before)):
            start = time.perf_counter_ns()
            result = subprocess.run([image], capture_output=True, check=True)
            elapsed = time.perf_counter_ns() - start
            assert result.stdout == expected and not result.stderr
            if i >= 2:
                samples[image].append(elapsed)
    medians = [statistics.median(times) / 1e6 for times in samples.values()]
    print(f"{HOST} loop, median of 31 native runs in ms (before, after) "
          f"{medians[0]:.3f}, {medians[1]:.3f}")


def verify(directory, seeds, before):
    compiler = seeds / f"oil-linux-{HOST}"
    runners = {HOST: []}
    for arch, variable in EMULATORS.items():
        if arch != HOST and os.environ.get(variable):
            runners[arch] = [os.environ[variable]]
        check_sizes(directory, compiler, arch)
    invalid(directory, compiler)
    for name, text, expected, status in cases():
        source = directory / f"{name}.oil"
        source.write_text(text)
        for arch in EMULATORS:
            image = directory / f"{name}-{arch}"

            build([compiler], source, arch, image)
            for guest, runner in runners.items():
                if guest != HOST:
                    other = image.with_suffix(".cross")
                    build([*runner, seeds / f"oil-linux-{guest}"], source, arch, other)
                    assert image.read_bytes() == other.read_bytes(), (name, arch, guest)
            if arch in runners:
                execute([*runners[arch], image], expected, status)
            sizes = str(image.stat().st_size)
            if before:
                old = image.with_suffix(".before")
                build([before], source, arch, old)
                if arch in runners:
                    execute([*runners[arch], old], expected, status)
                sizes = f"{old.stat().st_size} -> {sizes}"
                if name == "loop" and arch == HOST:
                    time_loop(old, image, expected)
            print(f"{arch:5} {name:25} {sizes} bytes")
    print("Executed on " + ", ".join(runners) + ". Both targets built.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=Path, default=HERE.parents[1] / "seeds")
    parser.add_argument("--before", type=Path, help="also compare with a trusted earlier host compiler")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp), args.seeds.resolve(), args.before and args.before.resolve())
