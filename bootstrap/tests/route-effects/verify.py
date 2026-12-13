"""Exercise deferred record successes and exact handler diagnostics on Linux."""
import argparse
import json
from pathlib import Path
import runpy
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, hosts

# Reuse the route-cross diagnostic contract, including byte positions,
# exit code, exact stderr and the absence of an executable and map.
cross = runpy.run_path(str(HERE.parent / "option-array-cross/verify.py"))
cross["CODES"]["missing effect for run"] = "effect"
STRICT = cross["STRICT"]


HEADER = """\
record Route<T>(id: u64, stops: [option<T>; 2]);
record Other<T>(id: u64, stops: [option<T>; 2]);
enum Problem { Past(u64), Closed(bool) }
enum Different { Past(u64), Closed(bool) }
fn load(n:u64,s:bytes,b:bool)->result<Route<bytes>,Problem>{
    if b { ok(Route(n,[none,some(s)])) } else { err(Problem.Past(n)) }
}
fn next(r:Route<bytes>,s:bytes,b:bool)->result<Route<bytes>,Problem>{
    ok(Route(id:wrap_add(r.id,len(s)),..r))
}
"""
FULL = "and_then(" * 31 + "defer(load, request())" + ",next)" * 31
REQUEST = 'fn request()->u64 needs{stdout}{write("I");41}\n'


def programs(tmp):
    for name in ("route", "widths"):
        sources = [HERE / f"{name}.oil"]
        if name == "route":
            sources.insert(0, BOOT / "lib/effect/scope.oil")
        yield name, sources, (HERE / f"{name}.out").read_bytes()

    # A full plan touches the last selector next to the word count.
    # The input runs once. The two services run in order on every use.
    path = tmp / "full.oil"
    path.write_text(HEADER + REQUEST + """
fn text()->bytes needs{stdout}{write("T");"go"}
fn flag(b:bool)->bool needs{stdout}{write("F");b}
fn show(x:result<Route<bytes>,Problem>)->unit needs{stdout}{
    match x {
        ok(r){write(r.id);match r.stops[1]{some(s){print(s)}none{print("-")}}}
        err(e){match e{Problem.Past(i){print(i)}Problem.Closed(b){print("closed")}}}
    }
}
fn main()->unit needs{stdout}{
    let p = FULL;
    show(run(p,text(),flag(true)));
    show(run(p,text(),flag(false)))
}
""".replace("FULL", FULL))
    yield "full", [path], b"ITF103go\nTF41\n"


def rejection(name, handler, body, reason, needs="", result="unit"):
    source = HEADER + handler + f"\nfn test()->{result} needs{{{needs}}}{{let p=defer(load,1);{body}}}"
    data, byte = cross["marked"](source)
    return name, data, (reason, byte)


def rejections():
    pair = "result<Route<bytes>,Problem>"
    mismatch = "and_then handler input type mismatch"
    changed = "mismatched handler result"
    missing = "missing effect for run"
    for name, param in [("substitution", "Route<bool>"), ("identity", "Other<bytes>"),
                        ("pair", pair), ("error-input", "Problem")]:
        body = "r" if param == pair else "err(Problem.Past(0))"
        fn = f"fn step(r:{param},s:bytes,b:bool)->{pair}{{{body}}}"
        yield rejection(name, fn, "let q=and_then(p,step@);", mismatch)
    for name, success, error in [("success", "Route<u64>", "Problem"),
                                 ("error", "Route<bytes>", "Different")]:
        fn = (f"fn step(r:Route<bytes>,s:bytes,b:bool)->result<{success},{error}>"
              f"{{err({error}.Past(r.id))}}")
        yield rejection(name, fn, "let q=and_then(p,step)@;", changed)
    retry = f"fn retry(e:Different,s:bytes,b:bool)->{pair}{{err(Problem.Closed(b))}}"
    swap = f"fn swap(r:Route<bytes>,b:bool,s:bytes)->{pair}{{ok(r)}}"
    generic = f"fn any<T>(r:T,s:bytes,b:bool)->{pair}{{err(Problem.Past(0))}}"
    yield rejection("recover", retry, "let q=recover(p,retry@);", "recovery handler input type mismatch")
    yield rejection("service", swap, "let q=and_then(p,swap)@;", "mismatched service")
    yield rejection("generic", generic, "let q=and_then(p,any@);", mismatch)
    yield rejection("scalar", "", "let q=and_then(p,load@);",
                    "and_then handler must accept the plan success and one or two services and return result")
    yield rejection("service-type", "", 'let _discard_x=run(and_then(p,next),"",@0);', "wrong service type")
    yield rejection("initial", "", "let q=defer(next@,1);",
                    "handler must accept u64 and one or two services and return result")
    yield rejection("limit", REQUEST, f"let q=and_then({FULL},next)@;", "effect limit", needs="stdout")
    yield rejection("unused", "", 'let @lost=run(and_then(p,next),"",true);', cross["DROP"])
    yield rejection("try", "", 'let r=@try run(and_then(p,next),"",true);ok(r.id)',
                    "try error type mismatch", result="result<u64,Different>")

    # Both branches contribute effects, even when the given service
    # guarantees that the handler will be skipped.
    log = f"fn log(r:Route<bytes>,s:bytes,b:bool)->{pair} needs{{stdout}}{{print(s);ok(r)}}"
    stop = f"fn stop(e:Problem,s:bytes,b:bool)->{pair} needs{{native}}{{let n=put_cell(0,1);err(e)}}"
    plan = "recover(and_then(p,log),stop)"
    yield rejection("success-effect", log + stop, f'let _discard_x=run({plan},"",false)@;', missing, needs="native")
    yield rejection("error-effect", log + stop, f'let _discard_x=run({plan},"",true)@;', missing, needs="stdout")
    store = f"fn store(n:u64,s:bytes,b:bool)->{pair} needs{{native}}{{let x=packed_set(n,42);load(n,s,b)}}"
    yield rejection("first-effect", store, 'let _discard_x=run(and_then(defer(store,1),next),"",true)@;', missing)
    yield rejection("loan", store, 'borrow v=packed_slice(1,1);'
                    'let _discard_x=@run(and_then(defer(store,1),next),"",true);',
                    "write overlaps borrowed slice", needs="native")


def verify(tmp, seeds, runners, targets):
    images = {}
    samples = list(programs(tmp))
    invalid = list(rejections())
    for host, runner in runners.items():
        compiler = seeds / f"oil-{host}"

        def run(command):
            return cross["invoke"]([*runner, *command])

        for name, sources, expected in samples:
            check = run([compiler, "check", "--json", "--all", *STRICT, *sources])
            assert check.returncode == 0 and not check.stderr, check
            report = json.loads(check.stdout)
            assert report["ok"] and not report["diagnostics"], report
            for target in targets:
                image = tmp / f"{name}-{host}-{target}"
                result = run([compiler, "build", *STRICT, *sources, "-o", image, "--target", target])
                assert result.returncode == 0 and not result.stdout and not result.stderr, result
                data = image.read_bytes()
                assert images.setdefault((name, target), data) == data, (name, host, target)
                if host == target:
                    result = run([image])
                    assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result
        for target in targets:
            work = tmp / host / target
            work.mkdir(parents=True)
            for name, data, error in invalid:
                cross["build"](work, compiler, run, name, data, error)
        print(f"{host} ran {len(samples)} programs and verified {len(invalid)} rejections per target")
    if len(runners) == 2:
        print("Both compilers emitted identical images for each Linux target")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux compiler hosts")
    args = parser.parse_args()
    if not __debug__ or not sys.platform.startswith("linux"):
        parser.error("run with Python assertions enabled on Linux")
    runners, targets = hosts()
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        if args.compilers is None:
            native = next(host for host, runner in runners.items() if not runner)
            for host in runners:
                build([BOOT / f"seeds/oil-{native}"], BOOT / "oil.oil", tmp / f"oil-{host}", host)
        verify(tmp, args.compilers or tmp, runners, targets)


if __name__ == "__main__":
    main()
