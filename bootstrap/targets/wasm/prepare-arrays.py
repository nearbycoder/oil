"""Check the shared fixed-array fixtures and compare dynamic reads with oarray."""
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parents[2] / "tests/native-arrays"
native = runpy.run_path(str(HERE / "verify.py"))
updates = runpy.run_path(str(HERE.parent / "array-with/verify.py"))


def check_output(compiler, host, path, exe, expected):
    native["run"]([compiler, "build", *native["FLAGS"], path, "-o", exe, "--target", host])
    result = native["run"]([exe])
    assert not result.stderr and result.stdout == expected, path


def rejections(suite, compiler, folder, host):
    # Check the markers, native reports and failed builds before using
    # these messages and byte offsets as the Wasm diagnostic oracle.
    count = suite["rejections"]([compiler], folder, [host])
    cases = list(suite["invalid"]())
    assert count == len(cases)
    return cases


def reads(folder, seed, host):
    # Run the independent record lowering on the seed. The Wasm generators
    # receive the original source, including literal misses and both effects.
    maximum = 2**64 - 1
    body, lines = [], []
    for n in range(1, 9):
        values = [maximum - i for i in range(n)]
        body.append(f"let a{n}={values};for i in range({n + 1}){{show(array_get(a{n},i))}};")
        lines.extend(f"ok {v}" for v in values)
        lines.append(f"err {n}")
        for i in (2**32, 2**63, maximum):
            body.append(f"show(array_get(a{n},{i}));")
            lines.append(f"err {i}")
    source = "fn main()->unit needs{stdout}{\n" + "\n".join(body) + """
        show(read(1));
        show(read(18446744073709551615));
        show(array_get([mark("x",7),mark("y",8)],2));
    }
    fn show(r:result<u64,u64>)->unit needs{stdout}{
        match r {ok(v){write("ok ");print(v)} err(e){write("err ");print(e)}}
    }
    fn read(i:u64)->result needs{stdout}{
        let v=try array_get(array_with(row(),1,mark("d",42)),mark("i",i),);
        write("!");
        ok(v)
    }
    fn row()->[u64;3] needs{stdout}{
        write("r");
        [mark("a",10),mark("b",20),mark("c",30)]
    }
    fn mark(t:bytes,v:u64)->u64 needs{stdout}{write(t);v}
    """
    lines.extend(["rabcdi!ok 42", f"rabcdierr {maximum}", "xyerr 2"])
    output = "\n".join(lines) + "\n"
    lowered = folder / "reads.oil"
    lowered.write_bytes(native["run"]([folder.parent / "oarray"], input=source.encode()).stdout)
    check_output(seed, host, lowered, folder / "reads", output.encode())
    return dict(name="reads", source=source, output=output)


def prepare(folder, compiler, host, seed):
    folder.mkdir()
    arrays, expected = native["matrix"](False)
    records, _ = native["matrix"](True)
    full = (native["FULL"] + "fn main()->unit needs{stdout}{"
            f"print(full([8,8,8,8,8,8,8,8],{native['WIDE']})[7])}}")
    window = (HERE / "window.oil").read_text()
    programs = [reads(folder, seed, host)]
    for name, source, output in [
        ("arrays", arrays, expected), ("records", records, expected), ("full", full, b"7\n"),
        ("window", window, b"10\n20\n30\n20\n18446744073709551615\n0\n2\n0\n7\n42\n"),
    ]:
        path = folder / f"{name}.oil"
        path.write_text(source)
        check_output(compiler, host, path, folder / name, output)
        if name == "window":
            # Wasm has no callback parameters. Keep the array parameter
            # and forward call, specializing apply to its only callback.
            source = source.replace("apply([40, 41], increment)", "apply([40, 41])").replace(
                ", f: fn(u64) -> u64", "").replace("f(pair[1])", "increment(pair[1])")
        programs.append(dict(name=name, source=source, output=output.decode()))

    copies = folder / "updates"
    copies.mkdir()
    for path, output in updates["programs"](copies):
        name = path.stem
        check_output(compiler, host, path, copies / name, output)
        source = path.read_text()
        if name == "copy":
            source = source.replace("apply(increment, 6)", "apply(6)").replace(
                "array_with: fn(u64) -> u64, ", "").replace("array_with(n)", "increment(n)")
        elif name == "loop":
            # Standalone caps each range at 65,536. Keep all 1,100,000
            # iterations with nested folds and check the original too.
            split = source.replace("i in range(1100000) with a", "k in range(1100) with batch").replace(
                "array_with(a,3,wrap_add(a[3],1))",
                "fold i in range(1000) with a=batch {array_with(a,3,wrap_add(a[3],1))}")
            programs.append(dict(name="update-batches", source=split, output=output.decode()))
        elif name == "private":
            # Keep file boundaries so only the owner's calls see its helper.
            caller = copies / "caller.oil"
            caller.write_text(source.removeprefix("use owner;"))
            scoped = dict(paths=[str(caller), str(copies / "owner.oil")], output=output.decode())
            continue
        programs.append(dict(name="update-" + name, source=source, output=output.decode()))

    cases = rejections(native, compiler, folder, host) + rejections(updates, compiler, copies, host)
    return dict(programs=programs, scoped=scoped, cases=cases)


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1]) / "arrays", *sys.argv[2:]), sys.stdout)
