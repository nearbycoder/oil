"""Check counted-loop reads against executed Oil programs on Linux."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, hosts

HEADER = """\
const ONE:u64=1;
fn touch(t:result)->unit needs{stdout}{match t{ok(v){write("O")}err(e){write("E")}}}
fn stop()->unit needs{native}{process_exit(23)}
fn cancel(b:bool)->unit needs{native}{if b{stop()}}
"""
READ = "if i==1{touch(ticket)}"


def program(body, trace, *, drop=False, bounds=None, status=0):
    # Call the returning input first so an exit on the second cannot
    # hide its trace. An @ marks the exact expected dropped declaration.
    param = "@ticket" if drop and "@" not in body else "ticket"
    lo, hi = bounds or (0, 2)
    ty = f"u8[{lo}..={hi}]" if bounds else "u64"
    source = HEADER + f"fn probe({param}:result,flag:bool,n:{ty})->unit needs{{stdout,native}}{{{body}}}\n"
    source += ('fn main()->unit needs{stdout,native}{'
               f'probe(err(3),false,{lo});write("|");probe(ok(7),true,{hi});write("|")}}\n')
    assert source.count("@") == int(drop)
    return source, trace.encode(), status


def cases():
    # Include zero visits, the last visit and the first impossible index.
    for count in range(4):
        for index in range(4):
            body = f"for i in range({count}){{if i=={index}{{touch(ticket)}}}}"
            hit = index in range(count)
            yield program(body, "E|O|" if hit else "||", drop=not hit)
    for bounds in [None, (0, 2), (1, 2), (2, 2), (2, 3)]:
        hit = bounds is not None and bounds[0] >= 2
        yield program(f"for i in range(n){{{READ}}}", "E|O|" if hit else "|O|",
                      drop=not hit, bounds=bounds)

    for body in [
        "if ONE==i{touch(ticket)}else{}",
        "if i==1{if flag{touch(ticket)}else{touch(ticket)}}",
        "if i==1{cancel(false);touch(ticket)}",
        "if i==1{for j in range(2){if j==1{touch(ticket)}}}",
        "if i==1{for j in range(2){break};touch(ticket)}",
        "for j in range(2){if j==1{touch(ticket)}};break",
    ]:
        yield program(f"for i in range(2){{{body}}}", "E|O|")
    for jump in ["break", "continue"]:
        yield program(f"for i in range(2){{if i==1{{touch(ticket);{jump}}}}}", "E|O|")
        for body, trace in [
            (f"if i==1{{{jump};touch(ticket)}}", "||"),
            (f"if i==1{{{jump}}};{READ}", "||"),
            (f"if i==1{{if flag{{{jump}}};touch(ticket)}}", "E||"),
        ]:
            yield program(f"for i in range(2){{{body}}}", trace, drop=True)

    # A later jump or exit in the source can run on an earlier visit.
    for body, trace in [
        (f"if i==0{{break}};{READ}", "||"),
        (f"{READ};if i==0{{break}}", "||"),
        (f"if flag{{{READ}}}", "|O|"),
        ("if i==1&&flag{touch(ticket)}", "|O|"),
        ("if i==1{if flag{touch(ticket)}}", "|O|"),
        ("if false&&if i==1{touch(ticket);true}else{false}{}", "||"),
        ("let k=0;if k==1{touch(ticket)}", "||"),
        ("if i+2==1{touch(ticket)}", "||"),
        ("if i==1{for j in range(n){touch(ticket)}}", "|OO|"),
        ("if i==1{let _discard_try=if true{let x=try err(3);touch(ticket);ok(1)}else{ok(0)};}", "||"),
        ("let @item=ticket;if i==1{touch(item)}", "E|O|"),
    ]:
        yield program(f"for i in range(2){{{body}}}", trace, drop=True)
    yield program(f"for i in range(1){{for j in range(2){{{READ}}}}}", "||", drop=True)
    yield program("for i in range(2){for j in range(1){if j==1{touch(ticket)}}}", "||", drop=True)
    yield program("for i in range(0){for j in range(2){if j==1{touch(ticket)}}}", "||", drop=True)

    # Independent outer reads can be discharged on different visits.
    yield program("let packet:result<u64,bool>=match ticket{ok(v){ok(v)}err(e){err(false)}};"
                  'for i in range(2){if i==1{match packet{ok(v){write("O")}err(e){write("E")}}}}',
                  "E|O|")
    yield program("let other=ok(4);for i in range(2){if i==0{touch(other)};"
                  + READ + "}", "OE|OO|")
    yield program("let @other=err(4);for i in range(2){if i==2{touch(other)};"
                  + READ + "}", "E|O|", drop=True)
    yield program(f"for i in range(2){{{READ}}};let @later=ok(1);"
                  "match ticket{ok(v){touch(later)}err(e){}}", "E|OO|", drop=True)
    yield program("let @other=ok(1);for i in range(2){" + READ +
                  ";if flag{touch(other)}}", "E|OOO|", drop=True)

    for body in ["if i==1{cancel(flag);touch(ticket)}", f"{READ};cancel(flag)",
                 f"if i==0{{if flag{{process_exit(23)}}}};{READ}"]:
        yield program(f"for i in range(2){{{body}}}", "E|", drop=True, status=23)
    yield program("for i in range(2){if i==1{touch(ticket);cancel(flag)}}", "E|O", status=23)


def verify(compiler, host, tmp, case):
    marked, trace, status = case
    path = tmp / "probe.oil"
    path.write_text(marked.replace("@", ""))
    drop = "@" in marked
    if drop:
        prefix = marked.split("@")[0]
        location = dict(code="discarded-result", file=str(path), byte=len(prefix),
                        combinedByte=len(prefix), line=prefix.count("\n") + 1,
                        column=len(prefix.split("\n")[-1]) + 1)
    for flags in [(), ("--strict-borrows",), ("--must-use",), ("--must-use", "--strict-borrows")]:
        p = subprocess.run([*compiler, "check", "--json", *flags, path], capture_output=True, timeout=15)
        reject = drop and "--must-use" in flags
        assert p.returncode == (2 if reject else 0) and not p.stderr, (marked, p)
        report = json.loads(p.stdout)
        assert report["ok"] is not reject
        if reject:
            row, = report["diagnostics"]
            assert all(row.get(k) == v for k, v in location.items()), (marked, location, row)
        else:
            assert not report["diagnostics"], (marked, p)

    plain, checked = tmp / "plain", tmp / "checked"
    build(compiler, path, plain, host)
    p = subprocess.run([*compiler[:-1], plain], capture_output=True, timeout=15)
    assert (p.stdout, p.stderr, p.returncode) == (trace, b"", status), (marked, trace, p)
    p = subprocess.run([*compiler, "build", "--must-use", "--strict-borrows", path, "-o", checked],
                       capture_output=True, timeout=15)
    if drop:
        assert p.returncode == 2 and b"discarded result" in p.stderr and not checked.exists(), (marked, p)
    else:
        assert p.returncode == 0 and checked.read_bytes() == plain.read_bytes(), (marked, p)
        checked.unlink()
    plain.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged Linux compilers")
    args = parser.parse_args()
    if not sys.platform.startswith("linux"):
        parser.error("requires Linux x64 or ARM64")
    runners, _ = hosts()
    native = next(host for host, runner in runners.items() if not runner)
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        for host, runner in runners.items():
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            programs = list(cases())
            for case in programs:
                verify([*runner, stage], host, tmp, case)
            drops = sum("@" in source for source, _, _ in programs)
            print(f"{host} {len(programs) - drops} accepted, {drops} rejected, all traces matched")


if __name__ == "__main__":
    main()
