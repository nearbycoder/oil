"""Measure strict checking across nested Oil helper chains and remapping controls."""
import argparse
from importlib import import_module
from pathlib import Path
import sys
import tempfile

TESTS = Path(__file__).resolve().parents[1]
BOOT = TESTS.parent
sys.path.insert(0, str(TESTS))
from generics.verify import build, hosts

# Reuse the 48-byte oracle and check/build/run assertions. Each program
# places a single @ at the outer caller invocation where a conflict is visible.
frames = import_module("loan-records.programs")
loans = import_module("loan-records.verify")
WORD = b"12345678"
NUMBER = int.from_bytes(WORD, "little")
MUTABLE = "cannot pass borrowed source to mutable parameter"
ALIAS = "arguments alias during a borrow"
VIEW = range(14, 18)


def probe(name, helpers, call, dest, data, expected=33, *, loan=VIEW, setup="", required=""):
    marked = f"""{frames.PRELUDE}
{helpers}

fn main() -> unit needs {{ native, stdout }} {{
    for i in range(48) {{ let init = packed_set(i, wrap_add(i, 65)); }};
    let buf = packed_slice({loan.start}, {len(loan)});
    {setup}
    borrow view = buf;
    if !slice_valid(view) || slice_len(view) != {len(loan)} {{ process_exit(3) }};
    sample(view);
    let written = {call};
    if written != {expected} {{ process_exit(4) }};
    sample(view);
    if value(packed_write(0, 48)) != 48 {{ process_exit(5) }}
}}
"""
    return frames.Case(name, marked, loan, dest, data, required)


def chains():
    # Three-level chains in reverse declaration order so each hop forces an
    # ordering restart. An overlapping decoy sits in argument zero.
    for op, data, positions, loan in (
        ("packed_set", b"!", (13, 14, 17, 18), VIEW),
        ("packed_put_word", WORD, (6, 7, 14, 17, 18), VIEW),
        ("put_cell", WORD, (0, 1, 2, 3), range(15, 17)),
        ("put_cell", WORD, (1, 2, 3), range(16, 24)),
    ):
        number = int.from_bytes(data, "little")
        decoy = 2 if op == "put_cell" else 16
        relay = f"""fn relay(other: u64, x: u64, p: u64) -> u64 needs {{ native }} {{ middle(p, x) }}
fn middle(p: u64, x: u64) -> u64 needs {{ native }} {{ store(x, p) }}
fn store(x: u64, p: u64) -> u64 needs {{ native }} {{ {op}(p, x) }}"""
        for pos in positions:
            dest = pos * 8 if op == "put_cell" else pos
            yield probe(f"chain.{op}-{pos}-loan-{loan.start}", relay,
                        f"@relay({decoy}, {number}, {pos})", dest, data, number, loan=loan)


def offsets():
    # Compose wrap_add offsets across two and three hops. For p = 18 the
    # intermediate base + 2 = 14 lies inside the loan while base + 6 = 18 does not.
    byte_chain = """fn relay(other: u64, x: u64, base: u64) -> u64 needs { native } {
    middle(wrap_add(base, 2), x)
}
fn middle(base: u64, x: u64) -> u64 needs { native } {
    store(x, wrap_add(base, 1))
}
fn store(x: u64, base: u64) -> u64 needs { native } {
    packed_set(wrap_add(base, 3), x)
}"""
    for p in (13, 14, 17, 18):
        yield probe(f"offset.byte-{p}", byte_chain, f"@relay(16, 33, {p - 6})", p, b"!")

    word_chain = """fn relay(base: u64, x: u64) -> u64 needs { native } {
    store(x, wrap_add(base, 2))
}
fn store(x: u64, base: u64) -> u64 needs { native } {
    packed_put_word(wrap_add(base, 1), x)
}"""
    for p in (6, 7, 17, 18):
        yield probe(f"offset.word-{p}", word_chain, f"@relay({p - 3}, {NUMBER})", p, WORD, NUMBER)

    cell_chain = """fn relay(x: u64, c: u64) -> u64 needs { native } {
    store(wrap_add(c, 1), x)
}
fn store(c: u64, x: u64) -> u64 needs { native } {
    put_cell(wrap_add(c, 1), x)
}"""
    for c in (2, 3):
        yield probe(f"offset.cell-{c}", cell_chain, f"@relay({NUMBER}, {c - 2})",
                    8 * c, WORD, NUMBER, loan=range(16, 24))

    # Constant supplied by the outer wrapper, forwarded through two helpers.
    for p in (13, 14, 17, 18):
        fixed_chain = f"""fn outer() -> u64 needs {{ native }} {{ middle({p}) }}
fn middle(p: u64) -> u64 needs {{ native }} {{ store(33, p) }}
fn store(x: u64, p: u64) -> u64 needs {{ native }} {{ packed_set(p, x) }}"""
        yield probe(f"offset.fixed-{p}", fixed_chain, "@outer()", p, b"!")

    # Unknown scalar base (runtime 3, total addend 15 -> byte 18, disjoint).
    # Wrapping the unknown sentinel 2^64 - 1 by 15 would land on byte 14.
    sentinel_chain = """fn relay(base: u64, x: u64) -> u64 needs { native } {
    store(x, wrap_add(base, 7))
}
fn store(x: u64, base: u64) -> u64 needs { native } {
    packed_set(wrap_add(base, 8), x)
}"""
    yield probe("offset.dynamic-disjoint", sentinel_chain,
                "@relay(wrap_sub(packed_get(0), 62), 33)", 18, b"!")


SLICE_CHAIN = """fn store(out: slice, i: u64, x: u64) -> result needs { native } {
    slice_put(out, wrap_add(i, 1), x)
}
fn middle(x: u64, i: u64, out: slice) -> result needs { native } {
    store(out, wrap_add(i, 1), x)
}
fn relay(decoy: slice, i: u64, out: slice, x: u64) -> result needs { native } {
    middle(x, i, out)
}"""


def slices_and_noops():
    # Decoy slice covers the exact loan while the written byte is 11 + i + 2.
    for i in (0, 1, 4, 5):
        yield probe(f"slice.chain-{i}", SLICE_CHAIN,
                    f"value(@relay(packed_slice(14, 4), {i}, packed_slice(11, 8), 33))",
                    13 + i, b"!")
        yield probe(f"slice.narrow-{i}", SLICE_CHAIN,
                    f"value(@relay(packed_slice(14, 4), {i}, out, 33))", 13 + i, b"!",
                    setup="let out = subslice(packed_slice(8, 14), 3, 8);")

    # Failed slice writes through three hops must return err(34) and change nothing.
    for kind, start, size, i, x in (
        ("index", 11, 4, 2, 33),
        ("empty", 14, 0, 0, 33),
        ("byte", 11, 8, 1, 256),
    ):
        action = (f"match @relay(packed_slice(14, 4), {i}, packed_slice({start}, {size}), {x}) "
                  "{ ok(n) { 0 } err(e) { e } }")
        yield probe("noop." + kind, SLICE_CHAIN, action, start + i + 2, b"", 34)

    bad_byte = """fn leaf(out: slice, i: u64) -> result needs { native } { slice_put(out, i, 256) }
fn relay(i: u64, out: slice) -> result needs { native } { leaf(out, i) }"""
    yield probe("noop.byte-fixed", bad_byte,
                "match @relay(0, packed_slice(14, 4)) { ok(n) { 0 } err(e) { e } }", 14, b"", 34)

    copy_zero = """fn move_bytes(src: u64, n: u64, dst: u64) -> u64 needs { native } {
    packed_copy(dst, src, n)
}
fn relay(n: u64, dst: u64, src: u64) -> u64 needs { native } { move_bytes(src, n, dst) }"""
    yield probe("noop.copy-zero", copy_zero, "@relay(0, 16, 32)", 16, b"", 0)

    read_chain = """fn read_at(p: u64) -> u64 needs { native } { packed_get(p) }
fn relay(other: u64, p: u64) -> u64 needs { native } { read_at(p) }"""
    yield probe("noop.read", read_chain, "@relay(14, 16)", 16, b"", frames.INITIAL[16])

    empty_loan = """fn store(x: u64, p: u64) -> u64 needs { native } { packed_set(p, x) }
fn relay(p: u64, x: u64) -> u64 needs { native } { store(x, p) }"""
    yield probe("noop.empty-loan", empty_loan, "@relay(16, 33)", 16, b"!", loan=range(16, 16))


def wide_and_scopes():
    # 16-argument chain forwarding the final parameter while 14 decoys overlap.
    params = ", ".join(f"p{i}: u64" for i in range(16))
    wide_chain = f"""fn store(dst: u64, x: u64) -> u64 needs {{ native }} {{ packed_set(dst, x) }}
fn relay({params}) -> u64 needs {{ native }} {{ store(p15, p0) }}"""
    for p in (17, 18):
        yield probe(f"wide.last-{p}", wide_chain, "@relay(33, " + "16, " * 14 + f"{p})", p, b"!")

    # 16-argument borrow-parameter chain swapping both borrow ends and swapping
    # the address (p8) with the byte value (p7 = 17, which lies inside [16, 24)).
    for slot in (0, 15):
        inner_params = [f"p{i}: u64" for i in range(16)]
        inner_params[slot] = "borrow other: slice"
        inner_params[15 - slot] = "borrow view: slice"
        outer_params = [f"p{i}: u64" for i in range(16)]
        outer_params[slot] = "borrow view: slice"
        outer_params[15 - slot] = "borrow other: slice"
        forward = [f"p{i}" for i in range(16)]
        forward[slot] = "other"
        forward[15 - slot] = "view"
        forward[7], forward[8] = "p8", "p7"
        helpers = f"""fn leaf(x: u64, dst: u64) -> u64 needs {{ native }} {{ packed_set(dst, x) }}
fn inner({', '.join(inner_params)}) -> unit needs {{ native, stdout }} {{
    sample(view);
    let n = leaf(p8, p7);
    if n != 17 {{ process_exit(4) }};
    sample(view)
}}
fn outer({', '.join(outer_params)}) -> unit needs {{ native, stdout }} {{
    inner({', '.join(forward)})
}}"""
        for p in (23, 24):
            args = [str(i) for i in range(16)]
            args[slot] = "packed_slice(16, 8)"
            args[15 - slot] = "packed_slice(32, 1)"
            args[7:9] = ["17", str(p)]
            marked = f"""{frames.PRELUDE}
{helpers}

fn main() -> unit needs {{ native, stdout }} {{
    for i in range(48) {{ let init = packed_set(i, wrap_add(i, 65)); }};
    @outer({', '.join(args)});
    if value(packed_write(0, 48)) != 48 {{ process_exit(5) }}
}}
"""
            yield frames.Case(f"wide.borrow-{slot}-{p}", marked, range(16, 24), p, bytes([17]))

    two_hop = """fn store(x: u64, p: u64) -> u64 needs { native } { packed_set(p, x) }
fn relay(other: u64, x: u64, p: u64) -> u64 needs { native } { store(x, p) }"""
    for p in (13, 17, 18):
        first = "@" if p in VIEW else ""
        second = "" if first else "@"
        yield probe(f"arguments.{p}", two_hop + "\nfn last(a: u64, b: u64) -> u64 { b }",
                    f"last({first}relay(16, 33, {p}), {second}relay(16, 35, {p + 1}))", p, b"!#", 35)

    priv = """private fn store(x: u64, p: u64) -> u64 needs { native } { packed_set(p, x) }
private fn relay(other: u64, p: u64, x: u64) -> u64 needs { native } { store(x, p) }"""
    for p in (14, 18):
        yield probe(f"private.{p}", priv, f"@relay(16, {p}, 33)", p, b"!")

    retired = ("if true { let old = packed_slice(14, 4); borrow expired = old; "
               "if slice_len(expired) != 4 { process_exit(6) }; };")
    yield probe("scope.ended", two_hop, "@relay(24, 33, 16)", 16, b"!", loan=range(24, 28), setup=retired)
    for p in (16, 20):
        inner = (f"if true {{ borrow inner = packed_slice(24, 4); "
                 f"if !slice_valid(inner) {{ process_exit(6) }}; @relay(24, 33, {p}) }} else {{ 0 }}")
        yield probe(f"scope.outer-{p}", two_hop, inner, p, b"!")
    for p in (14, 15):
        marked = f"""{frames.PRELUDE}
{two_hop}

fn main() -> unit needs {{ native, stdout }} {{
    for i in range(48) {{ let init = packed_set(i, wrap_add(i, 65)); }};
    let buf = packed_slice(14, 4);
    borrow view = subslice(buf, 1, 2);
    if !slice_valid(view) || slice_len(view) != 2 {{ process_exit(3) }};
    sample(view);
    let written = @relay(16, 33, {p});
    if written != 33 {{ process_exit(4) }};
    sample(view);
    if value(packed_write(0, 48)) != 48 {{ process_exit(5) }}
}}
"""
        yield frames.Case(f"scope.narrow-{p}", marked, range(15, 17), p, b"!")


def tracked_and_gaps():
    plain_slice = """fn store(out: slice, i: u64, x: u64) -> result needs { native } { slice_put(out, i, x) }
fn relay(i: u64, out: slice, x: u64) -> result needs { native } { store(out, i, x) }"""
    yield probe("tracked.mutable", plain_slice, "value(@relay(1, out, 33))", 16, b"!",
                setup="let out = subslice(buf, 1, 3);", required=MUTABLE)

    # Callee-owned and borrow-parameter loans through a two-hop remapping chain.
    # Preserve older origin diagnostics on aliased arguments at the outer call.
    for kind, param, bind, required in (
        ("pair", "src: slice", "borrow view = src;", ALIAS),
        ("borrow", "borrow view: slice", "", MUTABLE),
    ):
        for label, out, dst in (("same", "buf", 16), ("fresh", "packed_slice(14, 4)", 16),
                                ("apart", "packed_slice(18, 4)", 20)):
            arg = "src" if kind == "pair" else "view"
            marked = f"""{frames.PRELUDE}
fn edit({param}, out: slice) -> unit needs {{ native, stdout }} {{
    {bind}
    sample(view);
    let n = value(slice_put(out, 2, 33));
    if n != 33 {{ process_exit(4) }};
    sample(view)
}}
fn outer(out: slice, {param}) -> unit needs {{ native, stdout }} {{
    edit({arg}, out)
}}

fn main() -> unit needs {{ native, stdout }} {{
    for i in range(48) {{ let init = packed_set(i, wrap_add(i, 65)); }};
    let buf = packed_slice(14, 4);
    @outer({out}, buf);
    if value(packed_write(0, 48)) != 48 {{ process_exit(5) }}
}}
"""
            yield frames.Case(f"{kind}.{label}", marked, VIEW, dst, b"!", required if label == "same" else "")

    # Multi-write, packed_copy and local-copy chains exercise remaining summary limits.
    pair_chain = """fn store(x: u64, p: u64) -> u64 needs { native } { packed_set(p, x) }
fn pair(a: u64, b: u64) -> u64 needs { native } {
    let first = store(33, a);
    store(35, b)
}
fn relay(b: u64, a: u64) -> u64 needs { native } { pair(a, b) }"""
    for p in (13, 17, 18):
        yield probe(f"multi.{p}", pair_chain, f"@relay({p + 1}, {p})", p, b"!#", 35)

    copy_chain = """fn move_bytes(src: u64, n: u64, dst: u64) -> u64 needs { native } {
    packed_copy(dst, src, n)
}
fn relay(n: u64, dst: u64, src: u64) -> u64 needs { native } { move_bytes(src, n, dst) }"""
    for dst, src, n in ((10, 32, 4), (10, 32, 5), (17, 32, 1), (18, 14, 4)):
        yield probe(f"copy.{dst}-from-{src}-{n}", copy_chain, f"@relay({n}, {dst}, {src})",
                    dst, frames.INITIAL[src:src + n], n)

    local_alias = """fn store(x: u64, p: u64) -> u64 needs { native } { packed_set(p, x) }
fn relay(p: u64, x: u64) -> u64 needs { native } {
    let dst = p;
    store(x, dst)
}"""
    for p in (14, 18):
        yield probe(f"local-alias.{p}", local_alias, f"@relay({p}, 33)", p, b"!")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", type=Path, nargs="?", help="directory of staged compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    parser.add_argument("--verbose", action="store_true", help="show samples and diagnostic offsets")
    parser.add_argument("--exact", action="store_true", help="fail on any accepted mutation")
    parser.add_argument("--emit", metavar="NAME", help="print one standalone Oil program and exit")
    parser.add_argument("--checked", action="store_true", help="use the checked profile for the strict half")
    args = parser.parse_args()
    policy = "--checked" if args.checked else "--strict-borrows"
    cases = [*chains(), *offsets(), *slices_and_noops(), *wide_and_scopes(), *tracked_and_gaps()]
    assert len({c.name for c in cases}) == len({c.marked for c in cases}) == len(cases)
    if args.emit:
        for case in cases:
            if case.name == args.emit:
                print(case.marked.replace("@", ""), end="")
                return
        parser.error("unknown case, use --verbose to see names")
    runners, _ = hosts()
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)
    reference = None
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            darwin = host == "macos-arm64"
            directory = args.compilers or (BOOT / "seeds" if darwin else tmp)
            stage = directory.resolve() / f"oil-{host}"
            if not args.compilers and not darwin:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            results, gaps = loans.verify([*runner, stage], host, tmp, cases, args.verbose, policy)
            if reference is not None:
                for name, result in results.items():
                    assert result == reference[name], (name, result, reference[name])
                print("Both Linux hosts agreed on diagnostics and executable traces")
            reference = results
    if args.exact and gaps:
        raise SystemExit(f"{gaps} accepted mutations of live loans")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable test assertions")
    main()
