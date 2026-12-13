"""Run helper lifetime witnesses on the selected Linux hosts."""
import argparse
from collections import Counter
from importlib import import_module
from pathlib import Path
import sys
import tempfile

TESTS = Path(__file__).resolve().parents[1]
BOOT = TESTS.parent
sys.path.insert(0, str(TESTS))
checks = import_module("helper-loans.verify")
UNKNOWN = "cannot prove helper write disjoint from borrowed slice"
DIRECT_UNKNOWN = "cannot prove write disjoint from borrowed slice"
OVERLAP = checks.OVERLAP
THREE = """fn edit(p:u64)->u64 needs{native}{
    let a=packed_set(0,33);
    let b=packed_set(1,34);
    packed_set(p,35)
}
"""
WINDOW = """fn edit(s:slice)->result needs{native}{
    let a=subslice(s,1,2);
    slice_put(a,0,35)
}
fn relay(s:slice)->result needs{native}{edit(s)}
"""
PRELUDE = """fn value(r:result)->u64{ match r {ok(n){n} err(e){e}} }
"""


def cases():
    # Byte 14 starts at 65. Sample it twice through the same live view.
    # Specify the final byte independently from the expected diagnostic.
    def probe(name, body, call, after=65, refusal="", setup="", loan="packed_slice(14,1)"):
        marked = f"""{PRELUDE}{body}
fn main()->unit needs{{native,stdout}}{{
    let init=packed_set(14,65);
    {setup}
    borrow v={loan};
    print(value(slice_get(v,0)));
    let n={call};
    print(value(slice_get(v,0)))
}}
"""
        assert marked.count("@") == 1
        verdict = refusal or (OVERLAP if after != 65 else "")
        return name, marked, f"65\n{after}\n".encode(), verdict

    for p in (13, 14, 15):
        yield probe(f"third-{p}", THREE, f"@edit({p})", 35 if p == 14 else 65)
        yield probe(f"window-{p}", WINDOW, f"value(@relay(packed_slice({p},4)))", 35 if p == 13 else 65)

    # Compose both shifts and two narrowed slices. The first request
    # needs six source bytes, even though the final view ends at byte 4.
    chain = """fn relay(i:u64,s:slice)->result needs{native}{
    let a=s;
    let part=subslice(a,1,5);
    middle(part,i)
}
fn middle(s:slice,i:u64)->result needs{native}{
    let a=packed_set(0,33);
    let b=packed_set(1,34);
    edit(i,s)
}
fn edit(i:u64,s:slice)->result needs{native}{
    let w=subslice(s,1,2);
    let copy=w;
    slice_put(copy,i,35)
}
"""
    for start in (10, 11, 12, 13):
        for size in (0, 5, 6):
            for i in (0, 1, 2):
                hit = size >= 6 and i < 2 and start + 2 + i == 14
                yield probe(f"nested-{start}-{size}-{i}", chain,
                            f"value(@relay({i},packed_slice({start},{size})))", 35 if hit else 65)

    # The third write can be a byte, word, cell, or copy. Substitute
    # parameters at several levels, with decoys in the overlapping range.
    for op, calls in {
        "packed_set(p,35)": [(14, 35), (15, 65)],
        "packed_put_word(p,0)": [(6, 65), (7, 0), (15, 65)],
        "put_cell(p,0)": [(0, 65), (1, 0), (2, 65)],
        "packed_copy(p,0,1)": [(14, 33), (15, 65)],
    }.items():
        body = "fn relay(decoy:u64,p:u64)->u64 needs{native}{edit(p)}\n" + THREE.replace("packed_set(p,35)", op)
        for p, after in calls:
            yield probe(f"{op.split('(')[0]}-{p}", body, f"@relay(14,{p})", after)
    later = THREE.replace("packed_set(p,35)", "let c=packed_set(2,34); packed_set(wrap_add(p,3),35)")
    for p in (11, 12):
        yield probe(f"fourth-{p}", later, f"@edit({p})", 35 if p == 11 else 65)
    mixed = THREE.replace("packed_set(1,34)", "packed_copy(p,0,1)").replace("packed_set(p,35)", "packed_set(2,35)")
    yield probe("copy-middle", mixed, "@edit(14)", 33)
    yield probe("copy-middle-clear", mixed, "@edit(15)")
    yield probe("deferred", THREE.replace("p:u64", "p:u64,x:u64").replace("->u64", "->result")
                .replace("packed_set(p,35)", "ok(packed_set(p,x))"), "value(@run(defer(edit,14),35))", 35)
    yield probe("last-byte", WINDOW, "value(@relay(packed_slice(33554429,3)))")

    # The destination, index, extent and even a whole nested helper can
    # be opaque. Keep the runtime witness in the compatibility profile.
    yield probe("dynamic-call", THREE, "@edit(cell(99))", 35, UNKNOWN, "let address=put_cell(99,14);")
    yield probe("dynamic-call-clear", THREE, "@edit(cell(99))", 65, UNKNOWN)
    hidden = THREE.replace("packed_set(p,35)", "packed_set(cell(p),35)") + """
fn relay(p:u64)->u64 needs{native}{edit(p)}
"""
    yield probe("dynamic-relay", hidden, "@relay(99)", 35, UNKNOWN, "let address=put_cell(99,14);")
    yield probe("dynamic-view", WINDOW, "value(@relay(packed_slice(cell(99),4)))",
                35, UNKNOWN, "let base=put_cell(99,13);")
    yield probe("dynamic-offset", WINDOW.replace("subslice(s,1,2)", "subslice(s,cell(99),2)"),
                "value(@relay(packed_slice(13,4)))", 35, UNKNOWN, "let offset=put_cell(99,1);")
    yield probe("dynamic-count", THREE.replace("packed_set(p,35)", "packed_copy(p,0,cell(99))"),
                "@edit(14)", 33, UNKNOWN, "let count=put_cell(99,1);")
    yield probe("dynamic-loan", THREE, "@edit(14)", 35, UNKNOWN, "let base=put_cell(99,14);",
                loan="packed_slice(cell(99),1)")
    yield probe("dynamic-direct", "", "@packed_set(cell(99),35)", 35, DIRECT_UNKNOWN,
                "let address=put_cell(99,14);")
    yield probe("branch", THREE.replace("packed_set(p,35)", "if cell(99)==0 {packed_set(p,35)} else {0}"),
                "@edit(14)", 35, UNKNOWN)
    yield probe("known-after-unknown", THREE.replace("packed_set(0,33)", "packed_set(cell(99),33)"),
                "@edit(14)", 35)
    yield "dynamic-parameter", PRELUDE + """
fn edit(borrow s:slice,p:u64)->unit needs{native,stdout}{
    print(value(slice_get(s,0)));
    let a=packed_set(0,33); let b=packed_set(1,34); let c=packed_set(p,35);
    print(value(slice_get(s,0)))
}
fn main()->unit needs{native,stdout}{
    let init=packed_set(14,65); let base=put_cell(99,14);
    @edit(packed_slice(cell(99),1),14)
}
""", b"65\n35\n", UNKNOWN

    # Exactly 199 entries fit. The next store cannot silently disappear.
    for count in (199, 200):
        body = ("fn step()->unit needs{native}{let a=packed_set(0,33);}\n"
                "fn edit(p:u64)->u64 needs{native}{" + "step();" * (count - 1) + "packed_set(p,35)}\n")
        yield probe(f"capacity-{count}", body, "@edit(14)", 35, UNKNOWN if count == 200 else "")
        if count == 199:
            yield probe("capacity-clear", body, "@edit(15)")
    yield "expired", PRELUDE + hidden + """fn main()->unit needs{native,stdout}{
    let init=packed_set(14,65); let address=put_cell(99,14);
    if true {borrow v=packed_slice(14,1);print(value(slice_get(v,0)));};
    let n=@relay(99); print(packed_get(14))
}
""", b"65\n35\n", ""


def verify(compiler, host, path, marked, expected, verdict):
    prefix, suffix = marked.split("@")
    path.write_text(prefix + suffix)
    at = len(prefix.encode())
    position = (at, at, prefix.count("\n") + 1, len(prefix.rsplit("\n", 1)[-1].encode()) + 1)
    for mode, flags in (("ordinary", ["--must-use"]), ("strict", ["--strict-borrows"]),
                        ("checked", ["--checked"])):
        message = verdict if mode == "checked" or (mode == "strict" and verdict == OVERLAP) else ""
        errors = checks.check(compiler, path, flags=flags)
        assert len(errors) == int(bool(message)), (path, mode, message, errors)
        if message:
            issue, = errors
            assert (issue["file"], issue["message"], issue["code"]) == (str(path), message, "check"), issue
            assert tuple(issue[k] for k in ("byte", "combinedByte", "line", "column")) == position, issue
        exe = path.with_suffix("." + mode)
        side = path.with_suffix("." + mode + ".map")
        proc = checks.run(*compiler, "build", *flags, "--map", side, path, "-o", exe, "--target", host)
        if message:
            assert proc.returncode == 2 and not proc.stdout and proc.stderr == f"{message} {at}\n".encode(), proc
            assert not exe.exists() and not side.exists()
            continue
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b""), proc
        image = (exe.read_bytes(), side.read_bytes())
        if mode == "ordinary":
            ordinary = image
        else:
            assert image == ordinary, (path, mode)
        proc = checks.run(*compiler[:-1], exe)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, expected, b""), (proc, expected)


def flags_and_recovery(compiler, tmp):
    path = tmp / "flags.oil"
    path.write_text("fn main()->unit needs{native}{let lost=slice_get(packed_slice(0,1),0);}")
    assert not checks.check(compiler, path, flags=["--strict-borrows"])
    issue, = checks.check(compiler, path, flags=["--checked"])
    assert issue["code"] == "discarded-result" and issue["byte"] == 34
    issue, = checks.check(compiler, path, flags=["--checked", "--checked"])
    assert issue["message"] == "duplicate --checked"
    src = THREE + """
fn bad()->bool needs{native}{edit(14)}
fn first()->unit needs{native}{borrow v=packed_slice(14,1);let n=edit(cell(99));}
fn clear()->unit needs{native}{borrow v=packed_slice(14,1);let n=edit(15);}
fn last()->unit needs{native}{borrow v=packed_slice(14,1);let n=edit(14);}
fn main()->unit{}
"""
    path = tmp / "recovery.oil"
    path.write_text(src)
    expected = [("return type mismatch", src.index("bad(")), (UNKNOWN, src.index("edit(cell")),
                (OVERLAP, src.rindex("edit(14)"))]
    for flags in (["--checked"], ["--strict-borrows", "--checked", "--must-use"]):
        rows = checks.check(compiler, path, flags=flags)
        assert [(r["message"], r["byte"]) for r in rows] == expected, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", type=Path, nargs="?", help="directory containing staged oil-linux-* compilers")
    parser.add_argument("--both", action="store_true", help="require native and emulated Linux")
    args = parser.parse_args()
    runners, _ = checks.hosts()
    if not sys.platform.startswith("linux") or (args.both and len(runners) != 2):
        parser.error("Linux required, set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64 for --both")
    native = next(host for host, runner in runners.items() if not runner)
    programs = list(cases())
    assert len({name for name, *_ in programs}) == len(programs)
    counts = Counter(verdict for *_, verdict in programs)
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                checks.build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            for name, marked, trace, verdict in programs:
                verify(compiler, host, tmp / (name + ".oil"), marked, trace, verdict)
            flags_and_recovery(compiler, tmp)
            print(f"{host} {len(programs)} ordinary traces, {counts[OVERLAP]} exact conflicts, "
                  f"{counts[UNKNOWN] + counts[DIRECT_UNKNOWN]} checked refusals, "
                  f"{counts['']} controls, flags and recovery", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    main()
