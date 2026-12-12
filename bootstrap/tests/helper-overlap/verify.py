"""Measure writes through direct helpers at Linux loan and argument boundaries."""
import argparse
from importlib import import_module
from pathlib import Path
import sys
import tempfile
from textwrap import indent

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, hosts

# Reuse the byte oracle and check/build/run assertions. Only the caller's
# marked helper invocation may diagnose a conflict in these programs.
records = import_module("loan-records.programs")
loans = import_module("loan-records.verify")

WORD = b"\x00\xff12345!"
NUMBER = int.from_bytes(WORD, "little")
VIEW = range(16, 24)


def case(name, helper, body, dest, data, loan=VIEW):
    marked = f"""{records.PRELUDE}
{helper}

fn main() -> unit needs {{ native, stdout }} {{
    for i in range(48) {{ let init = packed_set(i, wrap_add(i, 65)); }};
{indent(body, '    ')}
    if value(packed_write(0, 48)) != 48 {{ process_exit(5) }};
}}
"""
    return records.Case(name, marked, loan, dest, data)


def local(name, helper, call, dest, data, loan=VIEW, pad=0):
    # Keep the last local slot available to the loan itself.
    setup = "".join(f"borrow held{i} = packed_slice(32, 1);\n" for i in range(pad))
    if data:
        statement = f"if {call} != {int.from_bytes(data, 'little')} {{ process_exit(4) }};"
    else:
        statement = f"""match {call} {{
    ok(n) {{ process_exit(4) }}
    err(e) {{ if e != 34 {{ process_exit(4) }} }}
}};"""
    body = f"""{setup}borrow view = packed_slice({loan.start}, {len(loan)});
sample(view);
{statement}
sample(view);"""
    return case(name, helper, body, dest, data, loan)


def cases():
    # Move a single byte across each end of the loan in slot 63.
    byte = """fn edit(n: u64, base: u64) -> u64 needs { native } {
    packed_set(wrap_add(base, 3), n)
}"""
    for p in (15, 16, 23, 24):
        yield local(f"byte-{p}", byte, f"@edit(0, {p - 3})", p, b"\x00", pad=63)

    # Move a word across the loan, then move the loan across a fixed cell.
    word = """fn edit(n: u64, base: u64) -> u64 needs { native } {
    packed_put_word(base, n)
}"""
    cell = """fn edit(i: u64, n: u64) -> u64 needs { native } {
    put_cell(wrap_add(i, 1), n)
}"""
    for p in (8, 9, 23, 24):
        yield local(f"word-{p}", word, f"@edit({NUMBER}, {p})", p, WORD)
    for p in (12, 13, 23, 24):
        yield local(f"cell-view-{p}", cell, f"@edit(1, {NUMBER})", 16, WORD, range(p, p + 4))

    # The descriptor overlaps even when the selected byte does not.
    writer = """fn edit(i: u64, n: u64, dst: slice) -> result needs { native } {
    slice_put(dst, wrap_add(i, 1), n)
}"""
    dst = "subslice(packed_slice(10, 18), 4, 11)"
    for p in (15, 16, 23, 24):
        call = f"value(@edit({p - 15}, 255, {dst}))"
        yield local(f"slice-{p}", writer, call, p, b"\xff")
    # Both would hit byte 16 if the write succeeded.
    yield local("bad-byte", writer, f"@edit(1, 256, {dst})", 16, b"")
    yield local("bad-index", writer, "@edit(1, 255, packed_slice(14, 2))", 16, b"")

    # Exercise both ends of the parameter list, with a second disjoint
    # borrow and distinct address and value arguments in positions 8 and 9.
    for slot in (0, 15):
        params = [f"p{i}: u64" for i in range(16)]
        params[slot] = "borrow view: slice"
        params[15 - slot] = "borrow other: slice"
        helper = f"""fn edit({', '.join(params)}) -> unit needs {{ native, stdout }} {{
    sample(view);
    let n = packed_set(p7, p8);
    sample(view)
}}"""
        for p in (23, 24):
            args = [str(i) for i in range(16)]
            args[slot] = "packed_slice(16, 8)"
            args[15 - slot] = "packed_slice(32, 1)"
            args[7:9] = [str(p), "255"]
            yield case(f"param-{slot}-{p}", helper, f"@edit({', '.join(args)});", p, b"\xff")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    parser.add_argument("--verbose", action="store_true", help="show every verdict and byte sample")
    parser.add_argument("--exact", action="store_true", help="fail on any strict acceptance changing a loan")
    parser.add_argument("--emit", metavar="NAME", help="print one standalone program and exit")
    args = parser.parse_args()
    programs = list(cases())
    assert len({c.name for c in programs}) == len({c.marked for c in programs}) == len(programs)
    if args.emit:
        for c in programs:
            if args.emit == c.name:
                print(c.marked.replace("@", ""), end="")
                return
        parser.error("unknown case, use --verbose for names")

    runners, _ = hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, configure the other CPU's emulator for --both")
    native = next(host for host, runner in runners.items() if not runner)
    boot = HERE.parents[1]
    reference = None
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                build([boot / "seeds" / f"oil-{native}"], boot / "oil.oil", stage, host)
            results, gaps = loans.verify([*runner, stage], host, tmp, programs, args.verbose)
            if reference is not None:
                for name, result in results.items():
                    assert result == reference[name], (host, name, result, reference[name])
            reference = results
    if args.exact and gaps:
        raise SystemExit(f"{gaps} accepted mutations of live loans")


if __name__ == "__main__":
    main()
