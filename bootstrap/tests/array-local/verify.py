"""Check direct Linux array_get loads against the expression-stack path."""
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from const.verify import run
from generics.verify import build, hosts

STRICT = ["--must-use", "--strict-borrows"]
MAX = 2**64 - 1
FLOW = (f"index 0\n30\nok 21\nindex {MAX-1}\n10\nerr {MAX}\n"
        f"index 0\n0\nok 30\nindex 1\n1\nok 10\nindex 2\n2\nerr {MAX}\n"
        "99\nindex 1\n1\nok 42\n99\nindex 2\n2\nok 30\n10\nok 16200010\n").encode()


def matrix(path):
    # A zero-argument call returns directly into the bounds check. Count
    # invocations separately so a repeated index cannot hide behind its value.
    functions = ["""fn index()->u64 needs{native}{
        let count=put_cell(1,wrap_add(cell(1),1));cell(0)
    }
    fn show(r:result)->unit needs{stdout}{
        match r{ok(x){write("ok ");print(x)}err(i){write("err ");print(i)}}
    }"""]
    names, body, output = {}, [], []
    for n in range(1, 9):
        values = [2**63 + n * 10 + i for i in range(n-1)] + [MAX]
        calls = []
        # Slot of element zero, counting from the first local or parameter.
        # Straddle signed eight-bit x64 displacements and ARM64 LDUR's limit.
        for kind, slots in [("local", (n-1, 15, 16, 63)), ("param", (n-1, 13, 14, 15))]:
            for slot in slots:
                padding = range(slot + 1 - n)
                if kind == "local":
                    params = args = ""
                    init = "".join(f"let p{i}={i};" for i in padding) + f"let a={values};"
                else:
                    params = f"a:[u64;{n}]" + "".join(f",p{i}:u64" for i in padding)
                    args = str(values) + "".join(f",{i}" for i in padding)
                    init = ""
                name = f"{kind}_{n}_{slot}"
                names[name] = n
                # Grouping adds no instructions of its own but forces the
                # general receiver path in an otherwise identical function.
                for fn, receiver in [(name, "a"), ("copy_" + name, "(a)")]:
                    functions.append(f"fn {fn}({params})->result needs{{native}}{{{init}\n"
                                     f"    array_get({receiver},index())\n}}")
                    calls.append(f"show({fn}({args}));")
        functions.append(f"fn test{n}(i:u64)->unit needs{{native,stdout}}{{let saved=put_cell(0,i);"
                         + "".join(calls) + "}")
        for i in [*range(n), n, 2**32, 2**63 + n - 1, MAX]:
            body.append(f"test{n}({i});")
            output.extend([f"ok {values[i]}" if i < n else f"err {i}"] * len(calls))
    functions.append("fn main()->unit needs{native,stdout}{" + "".join(body) + "print(cell(1))}")
    path.write_text("\n".join(functions))
    return names, ("\n".join([*output, str(len(output)), ""])).encode()


def verify_map(reader, target, exe, side, source, names):
    # Each probe ends in its read. Ignore initialization, prologue and shared runtime.
    args = [reader, "--image", exe]
    lines = source.read_text().splitlines()
    spans = {}
    for row in run([*args, "--lines", side]).stdout.decode().splitlines():
        start, end, name, location = row.split("\t")
        _, line, column = location.rsplit(":", 2)
        if lines[int(line)-1].startswith("    array_get("):
            assert column == "5"
            spans[name] = int(start, 16), int(end, 16), int(line)
    data = exe.read_bytes()
    x64 = target == "linux-x64"
    call, epilogue = (5, 2) if x64 else (4, 12)
    stack, saved = [], {}
    for name, n in names.items():
        start, end, _ = spans[name]
        old_start, old_end, _ = spans["copy_" + name]
        saved[name] = old_end - old_start - (end - start)
        assert saved[name] > 0, (target, name, saved[name])
        resume, limit = start + call, end - epilogue
        code = data[resume-0x400000:limit-0x400000]
        # The unsigned branch must skip the entire address calculation and
        # load, including a long displacement or a parameter index negation.
        if x64:
            assert code.startswith(bytes.fromhex(f"31c94883f8{n:02x}0f93c173"))
            assert code[10] == len(code) - 11 and len(code) <= 22
        else:
            assert code[:4] == (0xf100001f | n << 10).to_bytes(4, "little")
            assert code[4:8] == bytes.fromhex("e1379f9a") and len(code) in (20, 24)
            words = (len(code) - 8) // 4
            assert code[8:12] == (0x54000002 | words << 5).to_bytes(4, "little")
        stack.append(f"return {resume}\npc {limit-1}\n")
    report = run([*args, "--json", "--neighbors", "--stack", "-", side], input="".join(stack).encode())
    frames = json.loads(report.stdout)["frames"]
    assert len(frames) == 2 * len(names)
    for i, name in enumerate(names):
        start, end, line = spans[name]
        ret, load = frames[2*i:2*i+2]
        for frame in (ret, load):
            assert frame["function"] == name and frame["location"]["line"] == line, frame
        assert ret["callReturn"] and ret["instructions"]["current"]["address"] == hex(start)
        ins = load["instructions"]["current"]
        assert ins["end"] == hex(end - epilogue) and not ins["call"]
        raw = bytes.fromhex(ins["bytes"])
        if x64:
            assert (raw[:4].hex(), len(raw)) in (("488b44c5", 5), ("488b84c5", 8)), ins
        else:
            # LDR or LDUR x0 from x9, ignoring the encoded displacement.
            word = int.from_bytes(raw, "little")
            assert word & ~(4095 << 10) == 0xf9400120 or word & ~(511 << 12) == 0xf8400120, ins
    print(f"{target} verified {len(names)} frame loads and saved returns, "
          f"width 8 saved {saved['local_8_7']} local and {saved['param_8_7']} parameter bytes")


def rejections(compiler, tmp, targets):
    for jump in ("break", "continue"):
        source = tmp / f"{jump}.oil"
        prefix = "fn main()->unit{let a=[1];for i in range(2){let r=array_get(a,if i==0{"
        source.write_text(prefix + jump + ";0}else{1});}}")
        message = "loop control with pending operands"
        p = run([*compiler, "check", "--json", *STRICT, source], 2)
        issue, = json.loads(p.stdout)["diagnostics"]
        assert (issue["message"], issue["byte"]) == (message, len(prefix)), issue
        for target in targets:
            exe = tmp / f"{jump}-{target}"
            side = exe.with_suffix(".map")
            p = run([*compiler, "build", *STRICT, "--map", side, source, "-o", exe, "--target", target], 2)
            assert p.stderr == f"{message} {len(prefix)}\n".encode() and not p.stdout
            assert not exe.exists() and not side.exists()


def verify(tmp):
    runners, targets = hosts()
    if "linux-x64" not in targets:
        raise SystemExit("Requires Linux x64 or ARM64")
    reader = tmp / "oaddr"
    native = next(host for host, runner in runners.items() if not runner)
    run([BOOT / "tools/oaddr/build.sh", reader, native])
    source = tmp / "matrix.oil"
    names, output = matrix(source)
    images = {}
    for host, runner in runners.items():
        folder = tmp / host
        folder.mkdir()
        seed = [*runner, BOOT / "seeds" / f"oil-{host}"]
        build(seed, BOOT / "oil.oil", folder / "oil", host)
        compiler = [*runner, folder / "oil"]
        for path, expected in [(source, output), (HERE / "flow.oil", FLOW)]:
            check = run([*compiler, "check", "--json", "--all", *STRICT, path])
            assert json.loads(check.stdout)["ok"] and not check.stderr, check
            for target in targets:
                exe = folder / f"{path.stem}-{target}"
                side = exe.with_suffix(".map")
                build(compiler, path, exe.with_suffix(".plain"), target)
                run([*compiler, "build", *STRICT, "--reachable", "--map", side, path, "-o", exe,
                     "--target", target])
                image = exe.read_bytes(), side.read_bytes()
                assert image[0] == exe.with_suffix(".plain").read_bytes()
                key = path.stem, target
                if path == source and key not in images:
                    verify_map(reader, target, exe, side, source, names)
                assert image == images.setdefault(key, image), (host, target, path)
                if target == host:
                    p = run([*runner, exe])
                    assert p.stdout == expected and not p.stderr, p
        rejections(compiler, folder, targets)
        print(f"{host} ran {len(output.splitlines())-1} reads, nested calls, loops and diagnostics")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so all checks are active")
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
