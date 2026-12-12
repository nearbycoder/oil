"""Require precise packed_copy diagnostics through straight-line Oil helpers."""
import argparse
from importlib import import_module
import json
from pathlib import Path
import sys
import tempfile

TESTS = Path(__file__).resolve().parents[1]
BOOT = TESTS.parent
sys.path.insert(0, str(TESTS))
# Share the exact diagnostic, output file, map and runtime checks.
checks = import_module("helper-loans.verify")
frames = import_module("loan-records.programs")
END = 1 << 25
MAX = (1 << 64) - 1
VIEW = range(14, 18)
RELAY = """
fn relay(n:u64, d:u64, s:u64)->u64 needs{native}{move_bytes(s,n,d)}
fn move_bytes(s:u64, n:u64, d:u64)->u64 needs{native}{packed_copy(d,s,n)}
"""
OFFSETS = """
fn shifted(d:u64, s:u64, n:u64)->u64 needs{native}{
    middle(wrap_add(n,1),wrap_add(d,2),wrap_add(s,1))
}
fn middle(n:u64, d:u64, s:u64)->u64 needs{native}{
    packed_copy(wrap_add(d,1),wrap_add(s,2),wrap_add(n,1))
}
"""


def intervals(compiler, host, tmp):
    # Exhaust the direct interval suite's copy domain through two helpers.
    copies = [c for c in checks.cases() if c.op == "packed_copy"]
    for overlap, size, total in [(False, 128, 465), (True, 32, 210)]:
        group = [c for c in copies if c.overlap == overlap]
        assert len(group) == total
        for i in range(0, total, size):
            batch = group[i:i + size]
            parts = [checks.HEADER]
            for case in batch:
                action, _ = case.action()
                call = ("@" if overlap else "") + f"relay({case.count},{case.dest},64)"
                body = case.function()
                assert body.count(action) == 1
                parts.append(body.replace(action, call))
            parts.extend((RELAY, "fn main()->unit needs{native,stdin,stdout}{"))
            parts.extend(f"{case.name}();" for case in batch)
            path = tmp / f"interval-{overlap}-{i}.oil"
            errors = checks.decisions(compiler, path, "".join(parts) + "}\n")
            checks.images(compiler, host, path, errors, batch=batch)


def chains():
    # Pin the actual helper-chains programs, including the two former gaps.
    for d, s, n in [(10, 32, 4), (10, 32, 5), (17, 32, 1), (18, 14, 4), (16, 32, 0)]:
        name = f"copy.{d}-from-{s}-{n}" if n else "noop.copy-zero"
        p = checks.run(TESTS / "helper-chains/verify.sh", "--emit", name)
        assert p.returncode == 0 and not p.stderr, p
        before, call, after = p.stdout.decode("ascii").partition(f"relay({n}, {d}, {s})")
        assert call, name
        yield frames.Case(name, before + "@" + call + after, VIEW, d, frames.INITIAL[s:s+n])


def focused():
    def probe(name, call, dest, data, helpers=RELAY, setup="", expected=None):
        route = frames.Route("copy", helpers, setup, frames.NEAR)
        return frames.probe(route, name, call, len(data) if expected is None else expected, dest, data)

    # Both directions of overlapping memmove. The source alone never conflicts.
    for d in (13, 15, 18):
        yield probe(f"move-{d}", f"@relay(4,{d},14)", d, b"OPQR")
    for n in (4, 5):
        yield probe(f"offset-{n}", f"@shifted(7,29,{n-2})", 10, frames.INITIAL[32:32+n], OFFSETS)
    yield probe("fixed", "@outer()", 14, b"ab", RELAY + """
fn outer()->u64 needs{native}{relay(2,14,32)}
""")
    yield probe("last-source", f"@relay(2,16,{END-2})", 16, b"xy",
                setup=f"let a=packed_set({END-2},120); let b=packed_set({END-1},121);")
    yield probe("eager", "last(7,@relay(2,16,32))", 16, b"ab", RELAY + """
fn last(a:u64,b:u64)->u64{b}
""")
    yield probe("conditional", "maybe(false)", 16, b"", RELAY + """
fn maybe(flag:bool)->u64 needs{native}{if flag {relay(2,16,32)} else {0}}
""")
    yield probe("early-error", "match early(err(7)){ok(n){n}err(e){e}}", 16, b"", RELAY + """
fn early(r:result)->result needs{native}{let n=try r; ok(relay(2,16,32))}
""", expected=7)
    # The unknown sentinel plus 15 would appear to be byte 14. At runtime
    # the base is 3. The second case wraps a real u64 to the adjacent byte.
    for name, arg, delta in [("unknown", "wrap_sub(packed_get(0),62)", 15), ("wrap", MAX, 19)]:
        yield probe(name, f"shift({arg})", 18, b"a", RELAY + f"""
fn shift(p:u64)->u64 needs{{native}}{{relay(1,wrap_add(p,{delta}),32)}}
""")
    yield probe("unknown-length", "grow(wrap_sub(cell(99),2))", 16, b"", RELAY + """
fn grow(n:u64)->u64 needs{native}{relay(wrap_add(n,2),16,32)}
""")
    # A copy must not mask an already summarized store or either origin check.
    for kind, first in [("direct", "packed_copy(18,32,1)"), ("forward", "relay(1,18,32)")]:
        yield probe(f"fixed-{kind}", "@both(17)", 17, b"!a", RELAY + f"""
fn both(d:u64)->u64 needs{{native}}{{let n={first}; packed_set(d,33)}}
""", expected=33)
    yield probe("pair", "~outer(s,s)", 16, b"ab", RELAY + """
fn take(x:slice)->unit{}
fn pair(a:slice,b:slice)->u64 needs{native}{borrow v=a; take(b); relay(2,16,32)}
fn outer(a:slice,b:slice)->u64 needs{native}{pair(b,a)}
""", setup="let s=packed_slice(14,4);")
    yield probe("origin", "^edit(s,s)", 16, b"ab", RELAY + """
fn edit(borrow v:slice,out:slice)->u64 needs{native}{relay(2,16,32)}
""", setup="let s=packed_slice(14,4);")


def parameters():
    # No lexical loan in main. Use opposite ends of the signature for the
    # borrowed view and count, with decoys at every unused position.
    for slot in (0, 15):
        params = [f"p{i}:u64" for i in range(16)]
        params[slot] = "borrow v:slice"
        for n in (0, 1, 2):
            args = ["16"] * 16
            args[slot] = "packed_slice(14,4)"
            args[15-slot] = str(n)
            args[8] = "32"
            marked = f"""{frames.PRELUDE}{RELAY}
fn wide({','.join(params)})->unit needs{{native,stdout}}{{
    sample(v);
    let copied=relay(p{15-slot},p7,p8);
    if copied!=p{15-slot} {{process_exit(4)}};
    sample(v)
}}
fn main()->unit needs{{native,stdout}}{{
    for i in range(48) {{let init=packed_set(i,wrap_add(i,65));}};
    @wide({','.join(args)});
    if value(packed_write(0,48))!=48 {{process_exit(5)}}
}}
"""
            yield frames.Case(f"wide-{slot}-{n}", marked, VIEW, 16, b"ab"[:n])


def witnesses(compiler, host, tmp, cases):
    changed = 0
    for case in cases:
        trace = case.trace()
        mutation = trace[:4] != trace[4:8]
        changed += mutation
        marked = case.marked if mutation else case.marked.replace("@", "")
        path = tmp / f"{case.name}.oil"
        issues = checks.decisions(compiler, path, marked)
        assert len(issues) == int(mutation), case
        checks.images(compiler, host, path, issues, output=trace)
    return changed


def invalid_ranges(compiler, host, tmp):
    # The builtin exits 2 before writing anything. Neither mode may reject
    # these as a proven overlap, even if the destination starts inside v.
    calls = [
        f"relay(1,16,{END})", f"relay(2,16,{END-1})", f"relay(1,16,{MAX})",
        f"relay(2,{END-1},32)", f"relay(1,{MAX},32)", f"relay({MAX},16,32)",
        f"relay({END},16,0)", f"relay({END+1},0,0)",
        f"shifted(13,{END-4},0)", f"shifted(13,29,{END-2})",
        "relay(1,16,wrap_add(cell(99),33554432))",
    ]
    for i, call in enumerate(calls):
        path = tmp / f"invalid-{i}.oil"
        program = f"""{RELAY}{OFFSETS}
fn main()->unit needs{{native,stdout}}{{
    borrow v=packed_slice(14,4);
    print(slice_len(v));
    print({call})
}}
"""
        assert not checks.decisions(compiler, path, program)
        for mode, flags in [("plain", []), ("strict", [checks.STRICT])]:
            image = path.with_suffix("." + mode)
            side = image.with_suffix("." + mode + ".map")
            p = checks.run(*compiler, "build", "--must-use", *flags, "--map", side,
                           path, "-o", image, "--target", host)
            assert p.returncode == 0 and not p.stdout and not p.stderr, p
            run = checks.run(*compiler[:-1], image)
            assert run.returncode == 2 and run.stdout == b"4\n" and not run.stderr, (call, run)
            if flags:
                assert (image.read_bytes(), side.read_bytes()) == ordinary
            else:
                ordinary = image.read_bytes(), side.read_bytes()
    return len(calls)


def capacity(compiler, host, tmp):
    # Fill the descriptor table. Use all 64 loans and the last argument
    # frame, with the count large enough to need every workspace offset bit.
    tiny = tmp / "tiny.oil"
    tiny.write_text("fn main()->unit{}")
    report = json.loads(checks.run(*compiler, "check", "--json", tiny).stdout)
    builtins = report["tokenSlots"] - report["tokens"] - 1
    pad = "".join(f"fn pad{i}()->unit{{}}\n" for i in range(16384 - builtins - 5))
    loans = "".join(f"borrow b{i}=packed_slice(0,1);" for i in range(63))
    prefix = pad + frames.PRELUDE + RELAY + f"""
fn main()->unit needs{{native,stdout}}{{
    if packed_set({END-2},66)!=66 || packed_set({END-1},65)!=65 {{process_exit(3)}};
    {loans}
    borrow last=packed_slice({END-1},1);
    sample(last);
"""
    for n, marker, after in [(END-2, "", b"A"), (END-1, "@", b"B")]:
        call = "(" * 507 + f"{marker}relay({n},1,0)" + ")" * 507
        path = tmp / f"full-{n}.oil"
        errors = checks.decisions(compiler, path, prefix + f"print({call}); sample(last)}}")
        checks.images(compiler, host, path, errors, output=f"A{n}\n".encode() + after)


def recovery(compiler, tmp):
    # A rejected body must not publish its candidate. Arity and effects
    # still take priority, and a later valid call still sees the right row.
    path = tmp / "recovery.oil"
    source = """fn move_bytes(s:u64,n:u64,d:u64)->u64 needs{native}{packed_copy(d,s,n)}
fn wrong(s:u64)->bool needs{native}{packed_copy(16,s,1)}
fn harmless(a:u64)->u64 needs{native}{packed_get(a)}
fn arity()->unit needs{native}{borrow v=packed_slice(14,4);let n=move_bytes(32,1);}
fn effect()->unit{borrow v=packed_slice(14,4);let n=move_bytes(32,1,16);}
fn main()->unit needs{native}{borrow v=packed_slice(14,4);let a=harmless(15);let b=move_bytes(32,1,16);}
"""
    path.write_text(source)
    expected = [("return type mismatch", source.index("wrong(")),
                ("invalid arguments", source.index("move_bytes(32,1)")),
                ("missing effect", source.index("move_bytes(32,1,16)"))]
    for strict in [(), (checks.STRICT,)]:
        if strict:
            expected.append((checks.OVERLAP, source.rindex("move_bytes(")))
        for flags in [(), ("--must-use",)]:
            rows = checks.check(compiler, path, flags=strict + flags)
            assert [(r["message"], r["byte"]) for r in rows] == expected, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", type=Path, nargs="?", help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    runners, _ = checks.hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64 for --both")
    native = next(host for host, runner in runners.items() if not runner)
    cases = [*chains(), *focused(), *parameters()]
    assert len({case.name for case in cases}) == len(cases)
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                checks.build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            changed = witnesses(compiler, host, tmp, cases)
            failures = invalid_ranges(compiler, host, tmp)
            intervals(compiler, host, tmp)
            capacity(compiler, host, tmp)
            recovery(compiler, tmp)
            print(f"{host} verified {changed} changed loans, {len(cases)-changed} stable controls, "
                  f"{failures} runtime failures, 675 intervals, capacity and error recovery", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    main()
