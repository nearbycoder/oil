"""Check fixed-width stores across direct Oil calls on both Linux hosts."""
import argparse
from pathlib import Path
import re
import runpy
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
# Use the same byte oracle and executable checks as the local span suite.
sys.path.insert(0, str(HERE.parent / "loan-intervals"))
from programs import HEADER, WORD, cases
from verify import build, check, execute, hosts, run

STRICT = "--strict-borrows"
OVERLAP = "write overlaps borrowed slice"
MARKERS = {b"@": OVERLAP, b"^": "cannot pass borrowed source to mutable parameter",
           b"~": "arguments alias during a borrow"}
STORES = ("packed_set", "packed_put_word", "put_cell", "slice_put")


def helpers():
    # Reorder the formals and forward the value as well as the destination.
    for op in STORES[:-1]:
        yield f"""fn relay_{op}(p:u64,x:u64)->u64 needs{{native}}{{store_{op}(x,p)}}
fn store_{op}(x:u64,p:u64)->u64 needs{{native}}{{{op}(p,x)}}
"""
    yield """fn relay_slice_put(s:slice,i:u64,x:u64)->u64 needs{native}{value(store_slice_put(i,x,s))}
fn store_slice_put(i:u64,x:u64,s:slice)->result needs{native}{slice_put(s,i,x)}
"""


def intervals(batch):
    parts = [HEADER]
    for case in batch:
        action, _ = case.action()
        if case.op == "slice_put":
            args = f"packed_slice({case.dest},{case.count}),{case.index},33"
        else:
            args = f"{case.dest},{33 if case.op == 'packed_set' else WORD}"
        call = f"relay_{case.op}({args})"
        # The test calls the relay by forward reference. Even a rejected
        # function must not leak its pending store into the next one.
        body = case.function()
        assert body.count(action) == 1
        parts.append(body.replace(action, ("@" if case.overlap else "") + call))
    parts.extend(helpers())
    parts.append("fn main()->unit needs{native,stdin,stdout}{")
    parts.extend(f"{case.name}();" for case in batch)
    return "".join(parts) + "}\n"


def decisions(compiler, path, marked):
    data = marked.encode()
    markers = re.compile(rb"[@^~]")
    expected = [(MARKERS[m.group()], m.start() - i) for i, m in enumerate(markers.finditer(data))]
    path.write_bytes(markers.sub(b"", data))
    issues = check(compiler, path, flags=("--must-use",))
    assert not issues, issues
    for flags in ((STRICT,), ("--must-use", STRICT)):
        rows = check(compiler, path, flags=flags)
        assert all(row["file"] == str(path) and row["combinedByte"] == row["byte"]
                   and row["code"] == "check" for row in rows)
        assert [(r["message"], r["byte"]) for r in rows] == expected, (path, rows, expected)
    return expected


def images(compiler, host, path, errors, batch=None, output=None):
    for mode, flags in (("plain", []), ("strict", [STRICT])):
        image = path.with_suffix("." + mode)
        side = path.with_suffix("." + mode + ".map")
        proc = run(*compiler, "build", "--must-use", *flags, "--map", side,
                   path, "-o", image, "--target", host)
        if errors and flags:
            message, at = errors[0]
            assert proc.returncode == 2 and not proc.stdout and proc.stderr == f"{message} {at}\n".encode(), proc
            assert not image.exists() and not side.exists()
            continue
        assert proc.returncode == 0 and not proc.stdout and not proc.stderr, proc
        if not errors:
            if flags:
                assert (image.read_bytes(), side.read_bytes()) == ordinary
            else:
                ordinary = image.read_bytes(), side.read_bytes()
        if batch:
            # Exhaust the iterator to check exact stdout, stderr and exit.
            traces = dict(execute(compiler[:-1], image, batch))
            assert {k for k, (verdict, _) in traces.items() if verdict == "gap"} == {
                c.name for c in batch if c.overlap}
        else:
            proc = run(*compiler[:-1], image)
            assert proc.returncode == 0 and proc.stdout == output and not proc.stderr, proc


def verify_intervals(compiler, host, tmp):
    probes = [c for c in cases() if c.op in STORES]
    counts = []
    for overlap in (False, True):
        group = [c for c in probes if c.overlap == overlap]
        assert {c.op for c in group} == set(STORES)
        counts.append(len(group))
        size = 32 if overlap else 128  # --all stops at 32 diagnostics.
        for i in range(0, len(group), size):
            batch = group[i:i + size]
            path = tmp / f"intervals-{overlap}-{i}.oil"
            errors = decisions(compiler, path, intervals(batch))
            assert len(errors) == len(batch) * overlap
            images(compiler, host, path, errors, batch=batch)
    print(f"{host} helper calls matched {counts[1]} observed mutations and {counts[0]} stable traces", flush=True)


def probes():
    # @ marks a strict overlap, ^ and ~ mark older origin and pair errors.
    loan = "borrow v=packed_slice(14,4);"
    for body in (
        "let n=@hidden();", "let n=@poke(17);", "let n=poke(18);",
        "let n=@offset(16);", "let n=offset(17);", "let n=offset(18446744073709551615);",
        "let n=poke(cell(9));", "let n=byte(16,256);", "let n=byte(16,cell(9));",
        "let n=@byte(16,255);", "let n=word(33554425);", "let n=store(2305843009213693954);",
        "let n=@store(2);", "let n=@put(packed_slice(12,8),5);", "let n=put(packed_slice(12,8),6);",
        "let n=put(packed_slice(15,1),1);", "let n=put(packed_slice(15,0),0);",
        "let n=put(packed_slice(15,1),cell(8));", "let n=put(packed_slice(cell(8),1),0);",
        "let n=@poke(if true {16} else {16});", "let n=poke(if flag {18} else {11});",
        "let n=byte(18,@poke(16));", "let n=byte(18,poke(19));",
        "let n=@poke(16); let z=word(4);",
        "let n=conditional(false);", "looping(0);", "let n=short(false);",
        "let n=choose(none);", "let _discard_n=early(err(1));", "terminate();",
        "let n=shadow(skip,15);", "let n=skip(16,16);",
        "let n=peek(packed_slice(16,1),18);", "let n=@peek(packed_slice(19,1),16);",
    ):
        yield loan + body
    yield "if flag {borrow v=packed_slice(14,4);}; let n=poke(15);"
    yield "borrow v=if flag {let n=poke(15);packed_slice(14,4)} else {packed_slice(14,4)};"
    yield "borrow v=packed_slice(16,0); let n=poke(16);"
    yield "borrow v=packed_slice(cell(9),4); let n=poke(16);"
    yield "borrow v=packed_slice(14,4); if flag {borrow t=packed_slice(0,4); let n=@poke(15);};"
    yield "let s=packed_slice(14,4); let n=see(s,poke(15));"
    yield "let s=packed_slice(14,4); borrow v=s; let n=see(s,@poke(15));"
    yield "let s=packed_slice(14,4); let n=^edit(s,s);"
    yield "let s=packed_slice(14,4); let n=@edit(s,packed_slice(16,4));"
    yield "let s=packed_slice(14,4); let n=edit(s,packed_slice(18,4));"
    yield "let s=packed_slice(14,4); let n=~pair(s,s);"
    yield "let s=packed_slice(14,4); let n=pair(s,packed_slice(18,4));"
    yield "let n=@peek(packed_slice(14,4),17);"
    yield "let n=peek(packed_slice(14,4),18);"
    yield "let n=@last(17,packed_slice(14,4));"
    yield "let n=last(18,packed_slice(14,4));"
    # Move both a borrowed parameter and a scalar through every position.
    for pos in range(16):
        args = ["0"] * 16
        args[pos] = "packed_slice(16,1)"
        args[(pos + 1) % 16] = "16"
        yield f"let n=@wide{pos}({','.join(args)});"
        args[(pos + 1) % 16] = "17"
        yield f"let n=wide{pos}({','.join(args)});"


FUNCTIONS = """
fn hidden()->u64 needs{native}{packed_set(16,33)}
fn poke(p:u64)->u64 needs{native}{packed_set(p,33)}
fn offset(p:u64)->u64 needs{native}{poke(wrap_add(p,1))}
fn byte(p:u64,x:u64)->u64 needs{native}{packed_set(p,x)}
fn word(p:u64)->u64 needs{native}{packed_put_word(p,33)}
fn store(p:u64)->u64 needs{native}{put_cell(p,33)}
fn put(s:slice,i:u64)->u64 needs{native}{value(slice_put(s,i,33))}
fn edit(borrow v:slice,s:slice)->u64 needs{native}{put(s,0)}
fn pair(a:slice,b:slice)->u64 needs{native}{borrow v=a; put(b,0)}
fn peek(borrow v:slice,i:u64)->u64 needs{native}{poke(i)}
fn last(i:u64,borrow v:slice)->u64 needs{native}{poke(i)}
fn see(borrow v:slice,n:u64)->u64{n}
fn conditional(flag:bool)->u64 needs{native}{if flag {poke(15)} else {0}}
fn looping(n:u64)->unit needs{native}{for i in range(n){let z=poke(15);}}
fn short(flag:bool)->bool needs{native}{flag && poke(15)==33}
fn choose(r:option<bool>)->u64 needs{native}{match r {some(b){poke(15)} none{0}}}
fn early(r:result)->result needs{native}{let n=try r; ok(poke(15))}
fn terminate()->unit needs{native}{process_exit(0); let z=poke(15);}
fn skip(p:u64,n:u64)->u64{18}
fn shadow(wrap_add:fn(u64,u64)->u64,p:u64)->u64 needs{native}{poke(wrap_add(p,1))}
fn main()->unit{}
"""


def focused(compiler, tmp):
    header = HEADER + FUNCTIONS
    for i in range(16):
        params = ["borrow s:slice" if j == i else f"p{j}:u64" for j in range(16)]
        header += f"fn wide{i}({','.join(params)})->u64 needs{{native}}{{poke(p{(i+1)%16})}}\n"
    tests = list(probes())
    rejected = 0
    for i in range(0, len(tests), 24):
        text = header
        for j, body in enumerate(tests[i:i + 24]):
            text += f"fn probe{j}(flag:bool)->unit needs{{native}}{{{body}}}\n"
        path = tmp / f"probes-{i}.oil"
        rejected += len(decisions(compiler, path, text))
    return len(tests) - rejected, rejected


def ownership(compiler, tmp):
    # The measurement suite permits a gap. Require the precise call-site
    # diagnostic on the subset covered by the four fixed-width stores.
    names = {f"indirect.{op}-15" for op in ("hidden", "forward", "word", "fold", "array")}
    names.update(f"payload.{op}-15" for op in ("ok", "err", "option"))
    names.update(f"call.{op}-{order}-14" for op in ("slice", "offset") for order in ("first", "last"))
    names.update(("call.cell-2", "call.argument-first", "call.argument-last"))
    programs = runpy.run_path(str(HERE.parent / "ownership-probes/programs.py"))
    for case in programs["cases"]():
        if case.name in names:
            before, marker, after = case.program().rpartition("@")
            assert marker and after.startswith(("poke(", "edit(", "hidden(", "relay(", "store("))
            marked = before.replace("@", "") + marker + after
            decisions(compiler, tmp / f"{case.name}.oil", marked)
            names.remove(case.name)
    assert not names, names


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    if not sys.platform.startswith("linux"):
        parser.error("requires Linux x64 or ARM64")
    runners, _ = hosts()
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            good, bad = focused(compiler, tmp)
            ownership(compiler, tmp)
            print(f"{host} verified {good} controls, {bad} exact diagnostics and 15 ownership probes", flush=True)
            example = (HERE / "relay.oil").read_text()
            site = "edit(packed_slice(14, 4), 15"
            assert example.count(site) == 1
            for mode, call, trace in [("overlap", "@" + site, b"65\n66\n"),
                                      ("adjacent", site.replace("15", "17"), b"65\n65\n")]:
                path = tmp / f"{mode}.oil"
                errors = decisions(compiler, path, example.replace(site, call))
                images(compiler, host, path, errors, output=trace)
            verify_intervals(compiler, host, tmp)


if __name__ == "__main__":
    main()
