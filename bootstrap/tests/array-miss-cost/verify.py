"""Check Linux array hits and misses and measure the generated bounds checks."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from const.verify import run
from generics.verify import hosts

STRICT = ["--must-use", "--strict-borrows"]
MAX = 2**64 - 1
TRACE = (f"IhRJVH17!ImRJVM17 L {MAX} 7 r {MAX} 17\n"
         "IhRJVH17ImRJVM17! l 7 R 1 42 17\nIV.\n1200001\n8400007\n").encode()


def bounded(op, n):
    """The arguments, including the replacement, have already been evaluated."""
    def hit(j):
        return f"a[{j}]" if op == "get" else f"array_with(a,{j},x)"

    value = hit(n - 1)
    for j in reversed(range(n - 1)):
        value = f"if i=={j}{{{hit(j)}}}else{{{value}}}"
    return f"if i<{n}{{ok({value})}}else{{err(i)}}"


def matrix(path):
    functions = ["""
fn index()->u64 needs{native}{let tick=put_cell(2,wrap_add(cell(2),1));cell(0)}
fn value()->u64 needs{native}{let tick=put_cell(3,wrap_add(cell(3),1));cell(1)}
fn read(r:result)->unit needs{stdout}{
    match r{ok(x){write("ok ");print(x)}err(e){write("err ");print(e)}}
}"""]
    main, output, probes = [], [], {}
    indexes = replacements = 0
    for n in range(1, 9):
        row = [2**63 + 10 * n + j for j in range(n - 1)] + [MAX]
        ty = f"[u64;{n}]"
        calls = ["let ii=put_cell(0,i);let xx=put_cell(1,x);"]
        operations = []
        for op in (["get", "set"] if n < 8 else ["get"]):
            put = op == "set"
            result = f"result<{ty},u64>" if put else "result"
            show = f"show{n}" if put else "read"
            if put:
                fields = "".join(f"print(a[{j}]);" for j in range(n))
                functions.append(f'fn {show}(r:{result})->unit needs{{stdout}}{{'
                                 f'match r{{ok(a){{write("ok ");{fields}}}err(e){{write("err ");print(e)}}}}}}')
            # Same signature, argument order and tagged result in all three bodies.
            params = f"a:{ty},i:u64" + (",x:u64" if put else "")
            args = "a,i" + (",x" if put else "")
            tail = ",i,x" if put else ",i"
            for kind, body in [
                ("bare", f"array_{op}(a{tail})"),
                ("copy", f"array_{op}((a){tail})"),
                ("bound", bounded(op, n)),
            ]:
                name = f"{kind}_{op}{n}"
                probes[name] = op, n, kind
                functions.append(f"fn {name}({params})->{result}{{{body}}}")
                calls.append(f"{show}({name}({args}));")
                operations.append((put, False))

            # No parameters for locals, so the receiver can reach slot 63.
            # The zero-argument calls count evaluation even on a miss.
            for kind, slots in [("local", [n - 1, 15, 16, 63]), ("param", [13, 14, 15])]:
                for slot in slots:
                    name = f"{kind}_{op}{n}_{slot}"
                    padding = range(slot + 1 - n)
                    if kind == "local":
                        params = args = ""
                        init = "".join(f"let p{j}={j};" for j in padding) + f"let a={row};"
                    else:
                        params = f"a:{ty}" + "".join(f",p{j}:u64" for j in padding)
                        args = "a" + "".join(f",{j}" for j in padding)
                        init = ""
                    tail = ",value()" if put else ""
                    functions.append(f"fn {name}({params})->{result} needs{{native}}{{{init}"
                                     f"array_{op}(a,index(){tail})}}")
                    calls.append(f"{show}({name}({args}));")
                    operations.append((put, True))
        functions.append(f"fn test{n}(a:{ty},i:u64,x:u64)->unit needs{{native,stdout}}{{"
                         + "".join(calls) + "}")
        # Truncation to 32 bits or scaling before the check can turn misses into hits.
        for i in [*range(n), n, 2**32, 2**60, 2**61, 2**63 + n - 1, MAX]:
            x = 0 if i % 2 == 0 else MAX - i
            main.append(f"test{n}({row},{i},{x});")
            for put, counted in operations:
                if counted:
                    indexes += 1
                    replacements += int(put)
                if i >= n:
                    output.append(f"err {i}")
                elif put:
                    copy = row.copy()
                    copy[i] = x
                    output.append("ok " + "\n".join(map(str, copy)))
                else:
                    output.append(f"ok {row[i]}")
    functions.append("fn main()->unit needs{native,stdout}{" + "".join(main) + "print(cell(2));print(cell(3))}")
    path.write_text("\n".join(functions))
    return probes, "\n".join([*output, str(indexes), str(replacements), ""]).encode()


def skipped(code, x64, n, bound):
    """The outer unsigned check skips a contiguous interval on each miss."""
    if x64:
        if bound:
            # mov rax,[rbp+disp8]; cmp rax,n; jae err
            assert code[4:10] == bytes.fromhex(f"4883f8{n:02x}0f83")
            skip = int.from_bytes(code[10:14], "little", signed=True)
            assert code[14+skip:] == code[:4] + bytes.fromhex("b901000000")
        else:
            # setae cl; jae rel8
            tag = bytes.fromhex("0f93c173")
            assert code.count(tag) == 1
            at = code.index(tag)
            assert code[at-4:at] in (bytes.fromhex(f"4883f8{n:02x}"), bytes.fromhex(f"4983fb{n:02x}"))
            skip = code[at+4]
            assert skip < 128 and at + 5 + skip <= len(code)
    else:
        words = [int.from_bytes(code[i:i+4], "little") for i in range(0, len(code), 4)]
        if bound:
            # b.lo over an unconditional branch to err.
            assert words[1:3] == [0xf100001f | n << 10, 0x54000043]
            skip = 4 * (words[3] - 0x14000000 - 1)
            assert words[4+skip//4:] == [words[0], 0xd2800021]
        else:
            # cset x1,hs; b.hs rel19 (relative to the branch itself)
            assert words.count(0x9a9f37e1) == 1
            at = words.index(0x9a9f37e1)
            assert words[at-1] in (0xf100001f | n << 10, 0xf100011f | n << 10)
            branch = words[at+1]
            assert branch & 0xff00001f == 0x54000002
            skip = 4 * (((branch >> 5) & 0x7ffff) - 1)
            assert (at + 2) * 4 + skip <= len(code)
    assert 0 < skip < len(code)
    return skip


def measure(reader, exe, side, target, probes):
    x64 = target == "linux-x64"
    if x64:
        head, tail = bytes.fromhex("554889e54881ec00020000"), bytes.fromhex("c9c3")
    else:
        head, tail = bytes.fromhex("fd7bbfa9fd030091ff0310d1"), bytes.fromhex("bf030091fd7bc1a8c0035fd6")
    data = exe.read_bytes()
    listing = run([reader, "--image", exe, "--functions", side]).stdout
    bodies = {}
    for line in listing.decode().splitlines():
        first, end, name, _ = line.split("\t")
        if name in probes:
            fn = data[int(first, 16)-0x400000:int(end, 16)-0x400000]
            assert fn.startswith(head) and fn.endswith(tail)
            bodies[probes[name]] = fn[len(head):-len(tail)]
    assert len(bodies) == len(probes)
    print(f"{target} body/miss bytes")
    print("operation       bare        copy       bound")
    costs = {}
    for (op, n, kind), code in bodies.items():
        miss = len(code) - skipped(code, x64, n, kind == "bound")
        costs[op, n, kind] = len(code), miss
    for op, n, kind in probes.values():
        if kind == "bare":
            bare, copy, bound = [costs[op, n, k] for k in ("bare", "copy", "bound")]
            cells = [f"{size}/{miss}" for size, miss in (bare, copy, bound)]
            print(f"{op}{n}    " + "".join(cell.rjust(12) for cell in cells))
            assert bare[0] <= copy[0] and bare[1] <= copy[1], (op, n, bare, copy)
    return bodies, costs


def verify(folder, source, runners, targets, reader, matrix_path, probes, output):
    folder.mkdir()
    host = next(t for t in runners if not runners[t])
    compiler = folder / "oil"
    seed = BOOT / "seeds" / f"oil-{host}"
    run([seed, "build", *STRICT, source, "-o", compiler, "--target", host])
    print(f"Compiler from {source}")
    measured = {}
    for path, expected in [(matrix_path, output), (HERE / "nested.oil", TRACE)]:
        check = run([compiler, "check", "--json", "--all", *STRICT, path])
        assert json.loads(check.stdout)["ok"] and not check.stderr, check
        for target in targets:
            exe = folder / f"{path.stem}-{target}"
            side = exe.with_suffix(".map")
            run([compiler, "build", *STRICT, "--reachable", "--map", side, path, "-o", exe, "--target", target])
            if target in runners:
                p = run([*runners[target], exe])
                assert not p.stderr, p.stderr
                if p.stdout != expected:
                    at = next((i for i, (a, b) in enumerate(zip(p.stdout, expected)) if a != b),
                              min(len(p.stdout), len(expected)))
                    raise AssertionError(f"{target} {path} at byte {at}: expected {expected[at:at+64]!r}, "
                                         f"got {p.stdout[at:at+64]!r}")
            if path == matrix_path:
                measured[target] = measure(reader, exe, side, target, probes)
    print("Ran matrix and nested calls on", ", ".join(runners))
    return measured


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", type=Path, help="compare the current compiler against an earlier Oil source")
    parser.add_argument("--require-both", action="store_true", help="require both Linux targets to execute")
    args = parser.parse_args()
    runners, targets = hosts()
    if "linux-x64" not in targets or (args.require_both and len(runners) != 2):
        parser.error("run on Linux and set QEMU_AARCH64 or QEMU_X86_64 for the other CPU")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        reader = root / "oaddr"
        run([BOOT / "tools/oaddr/build.sh", reader, next(t for t in runners if not runners[t])])
        path = root / "matrix.oil"
        probes, output = matrix(path)
        inputs = runners, targets, reader, path, probes, output
        trial = verify(root / "current", BOOT / "oil.oil", *inputs)
        for target in targets:
            _, sizes = trial[target]
            for n in range(1, 8):
                bare = sizes["set", n, "bare"]
                copy = sizes["set", n, "copy"]
                assert bare[0] < copy[0] and bare[1] < copy[1], (target, n, bare, copy)
                assert bare[1] == sizes["set", 1, "bare"][1], (target, n, bare)
        if args.compare:
            baseline = verify(root / "base", args.compare, *inputs)
            for target in targets:
                before, old = baseline[target]
                after, new = trial[target]
                for key in before:
                    op, _, kind = key
                    if op == "set" and kind == "bare":
                        assert new[key][0] < old[key][0] and new[key][1] < old[key][1], (target, key)
                    else:
                        assert after[key] == before[key], (target, key)
                print(f"{target} all seven bare updates shrank on both paths, all controls unchanged")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so all checks are active")
    main()
