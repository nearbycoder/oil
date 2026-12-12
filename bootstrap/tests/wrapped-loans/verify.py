"""Check the bytes read through enum payloads returned by pure wrappers."""
import argparse
from importlib import import_module
from pathlib import Path
import runpy
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
helpers = import_module("helper-loans.verify")
ownership = runpy.run_path(str(HERE.parent / "ownership-probes/programs.py"))

HEADER = """enum Piece { Other(slice), View(slice), End(u64) }

fn sample(borrow s: slice) -> unit needs { native, stdout } {
    let size = emit_byte(slice_len(s));
    for i in range(slice_len(s)) {
        match slice_get(s, i) {
            ok(n) { let sent = emit_byte(n); }
            err(e) { process_exit(3) }
        }
    }
}

fn poke(p: u64) -> u64 needs { native } { packed_set(p, 33) }
"""
VIEW = "Piece.View(subslice(s, 2, 4))"
WRAPPER = f"fn wrap(s:slice)->Piece {{ {VIEW} }}"
CALL = "wrap(packed_slice(12, 8))"


def window(name, wrapper, call, dest, start=14, size=4, direct=False):
    # The expected window alone determines the trace and the diagnostic.
    # Initialize all its bytes, sample the same loan twice and read back
    # the destination even for an empty or invalid slice.
    before = bytes(range(65, 65 + size))
    after = bytearray(before)
    mark = ""
    if start <= dest < start + size:
        mark = "@"
        after[dest - start] = 33
    write = f"packed_set({dest}, 33)" if direct else f"poke({dest})"
    source = HEADER + f"""
fn main() -> unit needs {{ native, stdout }} {{
    for i in range({size}) {{ let init = packed_set(wrap_add({start}, i), wrap_add(65, i)); }};
    let item = {call};
    let part = match item {{
        Piece.End(n) {{ packed_slice(0, 0) }}
        Piece.View(v) {{ v }}
        Piece.Other(w) {{ w }}
    }};
    borrow view = part;
    sample(view);
    let written = {mark}{write};
    sample(view);
    let sent = emit_byte(packed_get({dest}));
}}

{wrapper}
"""
    return name, source, bytes([size]) + before + bytes([size]) + after + b"!"


def cases():
    # The measurement suite allows a gap. Pin the call, not the callee.
    for case in ownership["cases"]():
        if case.name in ("payload.enum-15", "payload.enum-18"):
            before, marker, after = case.program().rpartition("@")
            assert marker and after.startswith("poke(")
            mark = "@" if case.start == 15 else ""
            yield case.name, before.replace("@", "") + mark + after, case.trace()

    for p in (13, 14, 17, 18):
        yield window(f"edge-{p}", WRAPPER, CALL, p, direct=True)
    yield window("whole", "fn wrap(s:slice)->Piece { Piece.View(s) }", "wrap(packed_slice(14,4))", 15)
    yield window("fixed", "fn wrap()->Piece { Piece.View(packed_slice(14,4)) }", "wrap()", 15)
    yield window("relay", """fn relay(a:slice,b:slice)->Piece { inner(b,a) }
fn inner(s:slice,t:slice)->Piece { let copy=s; let part=subslice(copy,2,4); Piece.View(part) }""",
                 "relay(packed_slice(24,4),subslice(packed_slice(10,12),2,8))", 16)
    yield window("last-byte", "fn wrap(s:slice)->Piece { Piece.View(subslice(s,33554431,1)) }",
                 "wrap(packed_slice(0,33554432))", 33554431, 33554431, 1)

    # A later argument must not replace an earlier slice operand.
    for i in range(16):
        params = ",".join(f"s{j}:slice" for j in range(16))
        args = ["packed_slice(24,8)"] * 16
        args[i] = "packed_slice(12,8)"
        wrapper = f"fn wrap({params})->Piece {{ Piece.View(subslice(s{i},2,4)) }}"
        yield window(f"formal-{i}", wrapper, f"wrap({','.join(args)})", 15)

    for name, view in [
        ("empty", "subslice(s,2,0)"),
        ("too-short", "subslice(s,2,7)"),
        ("large", "subslice(s,18446744073709551615,4)"),
        ("invalid-parent", "subslice(subslice(s,2,7),0,4)"),
    ]:
        yield window(name, f"fn wrap(s:slice)->Piece {{ Piece.View({view}) }}", CALL, 15, size=0)

    # The first branch or an earlier call alone cannot prove the result.
    yield window("choice", f"""fn wrap(s:slice,flag:bool)->Piece {{
        if flag {{ {VIEW} }} else {{ Piece.Other(packed_slice(24,4)) }}
    }}""", "wrap(packed_slice(12,8),cell(60)!=0)", 15, 24)
    yield window("same-tag", f"""fn wrap(s:slice,flag:bool)->Piece {{
        if flag {{ {VIEW} }} else {{ Piece.View(subslice(s,4,4)) }}
    }}""", "wrap(packed_slice(12,8),cell(60)!=0)", 15, 16)
    yield window("guard", f"""fn wrap(s:slice,flag:bool)->Piece {{
        match {VIEW} {{
            Piece.View(v) if flag {{ Piece.View(v) }}
            _ {{ Piece.View(packed_slice(24,4)) }}
        }}
    }}""", "wrap(packed_slice(12,8),cell(60)!=0)", 15, 24)
    yield window("reuse", WRAPPER, f"if true {{ let old={CALL}; wrap(packed_slice(22,8)) }} else {{ {CALL} }}",
                 15, 24)

    # A pure function can require distinct arguments even without a store.
    yield "pair", """enum Piece { View(slice), End(u64) }
fn see(borrow a:slice,b:slice)->u64 { slice_len(a) }
fn wrap(a:slice,b:slice)->Piece { let n=see(a,b); Piece.View(a) }
fn main()->unit { let s=packed_slice(12,8); let p=~wrap(s,s); }
""", b""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", type=Path, nargs="?")
    parser.add_argument("--both", action="store_true")
    args = parser.parse_args()
    runners, _ = helpers.hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, configure the other CPU's emulator for --both")
    native = next(host for host, runner in runners.items() if not runner)
    programs = list(cases())
    assert {name for name, _, _ in programs if name.startswith("payload.")} == {
        "payload.enum-15", "payload.enum-18"}
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                helpers.build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            rejected = 0
            for name, marked, trace in programs:
                path = tmp / f"{name}.oil"
                errors = helpers.decisions(compiler, path, marked)
                assert not helpers.check(compiler, path)
                helpers.images(compiler, host, path, errors, output=trace)
                rejected += len(errors)
            print(f"{host} {len(programs)} ordinary traces, {len(programs) - rejected} strict controls, "
                  f"{rejected} exact strict rejections")


if __name__ == "__main__":
    main()
