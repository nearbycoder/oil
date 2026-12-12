"""Check the shared fixed-array fixtures and compare dynamic operations with oarray."""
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


def lowered_program(folder, seed, host, name, source, lines):
    # Run the independent record lowering on the seed. The Wasm generators
    # receive the original source, including literal misses and effects.
    output = "\n".join(lines) + "\n"
    lowered = folder / f"{name}.oil"
    lowered.write_bytes(native["run"]([folder.parent / "oarray"], input=source.encode()).stdout)
    check_output(seed, host, lowered, folder / name, output.encode())
    return dict(name=name, source=source, output=output)


def reads(folder, seed, host):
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
    return lowered_program(folder, seed, host, "reads", source, lines)


def checked_updates(folder, seed, host):
    maximum = 2**64 - 1
    functions, body, lines = [], [], []
    for n in range(1, 8):
        # Carry every result across a call and through try before matching it.
        pair = f"result<[u64;{n}],u64>"
        words = "".join(f'write(" ");write(b[{k}]);' for k in range(n))
        functions.append(f"""
            fn pass{n}(r:{pair})->{pair}{{let a=try r;ok(a)}}
            fn show{n}(r:{pair})->unit needs{{stdout}}{{
                match pass{n}(r){{
                    ok(b){{write("ok");{words}print("")}}
                    err(e){{write("err ");print(e)}}
                }}
            }}""")
        values = [2**63 + k for k in range(n)]
        body.append(f"let a{n}={values};let alias{n}=a{n};"
                    f"for i in range({n+1}){{show{n}(array_set(alias{n},i,{maximum}))}};")
        for k in range(n):
            copy = values.copy()
            copy[k] = maximum
            lines.append("ok " + " ".join(map(str, copy)))
        lines.append(f"err {n}")
        for i in (2**32 + n - 1, 2**63, maximum):
            body.append(f"show{n}(array_set(a{n},{i},0));")
            lines.append(f"err {i}")
        body.append(f"show{n}(ok(a{n}));show{n}(ok(alias{n}));")
        lines.extend(["ok " + " ".join(map(str, values))] * 2)

    source = "\n".join([*functions, "fn main()->unit needs{stdout}{", *body, """
        show3(change(1));
        show3(change(18446744073709551615))
    }
    fn change(i:u64)->result<[u64;3],u64> needs{stdout}{
        let r:result<[u64;1+2],u64>=array_set(row(),mark("i",i),mark("x",42),);
        let b=try r;
        write("!");
        ok(b)
    }
    fn row()->[u64;3] needs{stdout}{
        write("r");
        [mark("a",10),mark("b",20),mark("c",30)]
    }
    fn mark(t:bytes,v:u64)->u64 needs{stdout}{write(t);v}
    """])
    lines.extend(["rabcix!ok 10 42 30", f"rabcixerr {maximum}"])
    return lowered_program(folder, seed, host, "checked-updates", source, lines)


def option_arrays(folder, seed, host):
    # Every element crosses internal calls in both directions. Compare
    # whole copies, then read the original and alias after all operations.
    maximum = 2**64 - 1
    functions = ['fn miss(i:u64)->unit needs{stdout}{write("!");print(i)}']
    calls, lines = [], []
    for ty, zero, high, display in [
        ("u64", "0", str(maximum), "v"),
        ("bool", "false", "true", 'if v {"true"} else {"false"}'),
        ("bytes", '""', '"λOil"', "v"),
    ]:
        item = f"option<{ty}>"
        show = f"show_{ty}"
        functions.append(f"""
            fn {show}(x:{item})->unit needs{{stdout}}{{
                match x{{some(v){{write("=");print({display})}} none{{print("-")}}}}
            }}""")
        for n in range(1, 5):
            tag = f"{ty}_{n}"
            row = f"[{item};1+{n}-1]"
            values = [f"some({zero})", "none", f"some({high})", "none"][:n]
            expected = ["=" + zero.strip('"'), "-", "=" + high.strip('"'), "-"][:n]
            dump = "".join(f"{show}(v[{i}]);" for i in range(n))
            functions.append(f"""
                fn copy_{tag}(v:{row})->{row}{{v}}
                fn dump_{tag}(v:{row})->unit needs{{stdout}}{{{dump}}}""")
            body = [f"let a=[{','.join(values)},];let alias=a;"]
            for i in range(n):
                index = f"({n}+{i})%{n}"
                replacement = "none" if i % 2 == 0 else f"some({high})"
                changed = expected.copy()
                changed[i] = "-" if i % 2 == 0 else "=" + high.strip('"')
                body.append(f"{show}(copy_{tag}(alias)[{index}]);")
                lines.append(expected[i])
                for receiver in ("a", f"copy_{tag}(alias)"):
                    body.append(f"dump_{tag}(array_with({receiver},{index},{replacement}));")
                    lines.extend(changed)
            if n < 4:
                pair = f"result<{row},u64>"
                functions.append(f"fn pass_{tag}(r:{pair})->{pair}{{let a=try r;ok(a)}}")
            for i in [*range(n + 1), 2**32 + n - 1, 2**63, maximum]:
                body.append(f"match array_get(alias,{i}){{ok(x){{{show}(x)}}err(k){{miss(k)}}}};")
                lines.append(expected[i] if i < n else f"!{i}")
                if n < 4:
                    replacement = "none" if i % 2 == 0 else f"some({high})"
                    body.append(f"match pass_{tag}(array_set(alias,{i},{replacement}))"
                                f"{{ok(b){{dump_{tag}(b)}}err(k){{miss(k)}}}};")
                    if i < n:
                        changed = expected.copy()
                        changed[i] = "-" if i % 2 == 0 else "=" + high.strip('"')
                        lines.extend(changed)
                    else:
                        lines.append(f"!{i}")
            body.append(f"dump_{tag}(a);dump_{tag}(alias)")
            lines.extend(expected * 2)
            functions.append(f"fn test_{tag}()->unit needs{{stdout}}{{" + "\n".join(body) + "}")
            calls.append(f"test_{tag}();")
    source = "\n".join([*functions, "fn main()->unit needs{stdout}{", *calls, "}"])
    return lowered_program(folder, seed, host, "option-arrays", source, lines)


def option_order(folder, seed, host):
    source = """
        fn main()->unit needs{stdout}{
            show(array_with(base(),0,mark("W",none))[1]);
            show(array_with(base(),1,mark("X",some("ok")))[1]);
            read(0);read(1);read(2);
            change(0);change(1);change(18446744073709551615)
        }
        fn mark(label:bytes,x:option<bytes>)->option<bytes> needs{stdout}{write(label);x}
        fn base()->[option<bytes>;2] needs{stdout}{[mark("A",some("")),mark("B",none)]}
        fn index(i:u64)->u64 needs{stdout}{write("I");i}
        fn show(x:option<bytes>)->unit needs{stdout}{
            match x{some(s){write("=");print(s)} none{print("-")}}
        }
        fn read(i:u64)->unit needs{stdout}{
            match array_get(base(),index(i)){ok(x){show(x)}err(k){print(k)}}
        }
        fn change(i:u64)->unit needs{stdout}{
            match array_set(base(),index(i),mark("V",some("new"))){
                ok(a){show(a[0]);show(a[1])} err(k){print(k)}
            }
        }
    """
    lines = ["ABW-", "ABX=ok", "ABI=", "ABI-", "ABI2",
             "ABIV=new", "-", "ABIV=", "=new", "ABIV18446744073709551615"]
    return lowered_program(folder, seed, host, "option-order", source, lines)


def prepare(folder, compiler, host, seed):
    folder.mkdir()
    arrays, expected = native["matrix"](False)
    records, _ = native["matrix"](True)
    full = (native["FULL"] + "fn main()->unit needs{stdout}{"
            f"print(full([8,8,8,8,8,8,8,8],{native['WIDE']})[7])}}")
    window = (HERE / "window.oil").read_text()
    programs = [reads(folder, seed, host), checked_updates(folder, seed, host),
                option_arrays(folder, seed, host), option_order(folder, seed, host)]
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
