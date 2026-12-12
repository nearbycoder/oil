"""Check deferred stores at invocation on both Linux compiler hosts."""
import argparse
from importlib import import_module
from pathlib import Path
import sys
import tempfile
from textwrap import indent

TESTS = Path(__file__).resolve().parents[1]
BOOT = TESTS.parent
sys.path.insert(0, str(TESTS))
from generics.verify import build, hosts

direct = import_module("helper-loans.verify")
probes = import_module("ownership-probes.programs")
STORE = "fn store(p:u64,x:u64)->result needs{native}{ok(packed_set(p,x))}"
PASS = "fn pass(p:u64,x:u64)->result{ok(p)}"
FAIL = "fn fail(p:u64,x:u64)->result{err(p)}"


def example(name, action, dest=0, data=b"", *, helpers=STORE, setup="", after=""):
    # Read the full frame back, including disjoint writes and writes after
    # the scope ends. Only mutations between the samples should fail.
    body = probes.loan(action)
    if after:
        body = "if true {\n" + indent(body, "    ") + "\n};\n" + after
    program = f"""{probes.PRELUDE}
fn main() -> unit needs {{ native, stdout }} {{
    for i in range(48) {{ let init = packed_set(i, wrap_add(i, 65)); }};
    let buf = packed_slice(14, 4);
    {setup}
{indent(body, '    ')}
    let sent = value(packed_write(0, 48));
}}
{helpers}
"""
    initial = probes.INITIAL
    frame = initial[:dest] + data + initial[dest + len(data):]
    first = initial[probes.LOAN]
    second = first if after else frame[probes.LOAN]
    assert program.count("@") == 1 and len(frame) == len(initial)
    if first == second:
        program = program.replace("@", "")
    return name, program, first + second + frame


def cases():
    # Require the exact caller site on the two original ownership programs.
    for p in (15, 18):
        case, = (c for c in probes.indirect(p) if c.name == f"indirect.deferred-{p}")
        before, marker, call = case.program().rpartition("@")
        assert marker and call.startswith("run(")
        yield case.name, before.replace("@", "") + (marker if p == 15 else "") + call, case.trace()

    for p in (13, 14, 17, 18):
        yield example(f"inline-{p}", f"let n=value(@run(defer(store,{p}),33));", p, b"!")
        yield example(f"wrapper-{p}", f"let n=value(@invoke(33,{p-1}));", p, b"!",
                      helpers="""fn invoke(x:u64,p:u64)->result needs{native}{
    let saved=defer(store,wrap_add(p,1));
    run(saved,x)
}
""" + STORE)
        yield example(f"two-services-{p}", f'let n=value(@run(saved,"key",{p-1}));', p, b"!",
                      setup="let saved=defer(send,33);",
                      helpers="""fn send(x:u64,label:bytes,p:u64)->result needs{native}{ok(write_at(p,x))}
fn write_at(p:u64,x:u64)->u64 needs{native}{packed_set(wrap_add(p,1),x)}""")
        yield example(f"slice-{p}", f"let n=value(@run(defer(store,{p-13}),33));", p, b"!",
                      helpers="fn store(i:u64,x:u64)->result needs{native}{slice_put(packed_slice(13,6),i,x)}")

    for op, positions, width in (("packed_put_word", (6, 7, 17, 18), 1), ("put_cell", range(4), 8)):
        for p in positions:
            yield example(f"{op}-{p}", f"let n=value(@run(defer(store,{p}),{probes.NUMBER}));",
                          p * width, probes.WORD, helpers=STORE.replace("packed_set", op))
    for count in (0, 4, 5):
        yield example(f"copy-{count}", f"let n=value(@run(defer(move,10),32,{count}));",
                      10, probes.INITIAL[32:32 + count],
                      helpers="fn move(p:u64,q:u64,n:u64)->result needs{native}{ok(packed_copy(p,q,n))}")

    yield example("lazy", "let plan=@defer(store,15);")
    yield example("ended", "", 15, b"!", setup="let plan=defer(store,15);", after="let n=value(@run(plan,33));")
    yield example("shadow", "let store=18; let n=value(@run(defer(store,15),33));", 15, b"!")
    yield example("slot-reuse", "let plan=defer(store,18); let n=value(@run(plan,33));", 18, b"!",
                  setup="if true {let plan=defer(store,15);};")
    yield example("callback", "let n=value(@invoke(other,14));", 18, b"!", helpers=STORE + """
fn other(p:u64,n:u64)->u64{18}
fn invoke(wrap_add:fn(u64,u64)->u64,p:u64)->result needs{native}{
    run(defer(store,wrap_add(p,1)),33)
}""")
    fixed = STORE.replace("packed_set(p,x)", "packed_set(15,33)")
    yield example("skip-success", "let _discard_n=@run(and_then(defer(fail,0),store),33);",
                  helpers=FAIL + fixed)
    yield example("skip-error", "let n=value(@run(recover(defer(pass,0),store),33));",
                  helpers=PASS + fixed)
    yield example("conditional", "let n=value(@run(defer(store,15),false));",
                  helpers="fn store(p:u64,b:bool)->result needs{native}{if b {ok(packed_set(p,33))} else {ok(0)}}")
    yield example("chain", "let n=value(@run(copy,33));", 15, b"!", helpers=STORE + PASS,
                  setup="let plan=defer(store,15); let copy=and_then(recover(plan,pass),pass);")
    yield example("err-store", "let _discard_n=@run(defer(store,15),33);", 15, b"!",
                  helpers=STORE.replace("ok(", "err("))
    yield example("reuse", "let a=value(run(plan,18)); let b=value(@run(plan,17));", 17, b"!!",
                  setup="let plan=defer(store,33);", helpers=STORE.replace("packed_set(p,x)", "packed_set(x,p)"))
    yield example("nested", "let n=value(@run(plan,15,value(run(defer(pass,1),18))));", 15, b"!",
                  setup="let plan=defer(send,33);",
                  helpers=PASS + "fn send(x:u64,p:u64,k:u64)->result needs{native}{ok(packed_set(p,x))}")
    yield example("nested-write", "let n=value(run(defer(pass,0),value(@run(defer(store,15),33))));",
                  15, b"!", helpers=PASS + STORE)
    yield example("eager-input", "let plan=defer(store,@packed_set(15,33));", 15, b"!")
    yield example("eager-service", "let n=value(@invoke(15,33));", 15, b"!", helpers=PASS + """
fn invoke(p:u64,x:u64)->result needs{native}{run(defer(pass,0),packed_set(p,x))}""")
    yield example("capture-local", "let p=18; let n=value(@run(plan,33));", 15, b"!",
                  setup="let plan=defer(store,if true {let p=15; p} else {15});")
    yield example("invalid-byte", "let _discard_n=@run(defer(store,2),256);",
                  helpers="fn store(i:u64,x:u64)->result needs{native}{slice_put(packed_slice(13,6),i,x)}")
    yield example("dynamic", "let n=value(@run(defer(store,cell(9)),33));", 0, b"!")


def invalid(compiler, host, tmp):
    # A skipped handler still contributes its capabilities. Signature and
    # effect diagnostics take precedence over a possible first-step overlap.
    noisy = "fn noisy(p:u64,x:u64)->result needs{stdout}{print(x);ok(p)}"
    prefix = STORE + noisy + "fn main()->unit needs{native}{borrow v=packed_slice(14,4);let _discard_n="
    for i, (marked, message) in enumerate((
        (prefix + "run(recover(defer(store,15),noisy),33)@;}", "missing effect for run"),
        (prefix + "run(defer(store,15),@true);}", "wrong service type"),
        (STORE + "fn bad(store:fn(u64,u64)->u64)->unit{let p=defer(@store,15);}fn main()->unit{}",
         "callback cannot be a deferred handler"),
    )):
        path = tmp / f"bad-{i}.oil"
        left, right = marked.split("@")
        path.write_text(left + right)
        for flags in ((), (direct.STRICT,), ("--must-use", direct.STRICT)):
            issue, = direct.check(compiler, path, flags=flags)
            assert (issue["message"], issue["byte"]) == (message, len(left)), issue
        image = path.with_suffix(".strict")
        side = path.with_suffix(".map")
        proc = direct.run(*compiler, "build", direct.STRICT, "--map", side, path, "-o", image, "--target", host)
        assert proc.returncode == 2 and not proc.stdout and proc.stderr == f"{message} {len(left)}\n".encode(), proc
        assert not image.exists() and not side.exists()

    # In --all mode, restart for a forward declaration and then recover
    # twice. Both intervening plans must own their own input and service.
    rows = "".join(f"fn f{i}()->unit needs{{native}}{{borrow v=packed_slice(14,4);"
                   f"let plan=defer(store,{p});let _discard_n={marker}run(plan,33);}}\n"
                   for i, (marker, p) in enumerate((("@", 15), ("", 18), ("", 13), ("@", 17))))
    direct.decisions(compiler, tmp / "recovery.oil", rows + STORE + "fn main()->unit{}")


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
    programs = list(cases())
    assert len({name for name, _, _ in programs}) == len(programs)
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            rejected = 0
            for name, marked, trace in programs:
                path = tmp / f"{name}.oil"
                errors = direct.decisions(compiler, path, marked)
                assert not direct.check(compiler, path)
                direct.images(compiler, host, path, errors, output=trace)
                rejected += len(errors)
            invalid(compiler, host, tmp)
            print(f"{host} verified {len(programs)} ordinary traces, {rejected} exact overlaps, "
                  f"{len(programs)-rejected} strict controls and 3 existing diagnostics", flush=True)


if __name__ == "__main__":
    main()
