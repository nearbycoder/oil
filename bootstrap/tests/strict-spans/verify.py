"""Check exact local workspace spans on the Linux compiler hosts."""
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

STRICT = "--strict-borrows"
OVERLAP = "write overlaps borrowed slice"
ORIGIN = "cannot write to slice while borrowed"


def writers():
    # Expected byte ranges for the complete output, even for short reads.
    # Only compile these functions. No file or socket is opened by the test.
    yield "packed_set(16, 65)", [(16, 17)]
    yield "packed_put_word(15, 65)", [(15, 23)]
    yield "put_cell(2, 65)", [(16, 24)]
    yield "packed_copy(16, 8, 3)", [(16, 19)]
    yield "packed_read(16, 3)", [(16, 19)]
    yield "packed_remove(16, 3, 64)", [(16, 19)]
    yield "slice_put(subslice(packed_slice(12, 10), 3, 5), 2, 65)", [(17, 18)]
    yield "read_cells(2, 3)", [(16, 40)]
    yield "local_read(1, 2, 3)", [(16, 40)]
    yield "local_poll(2, 2, 100)", [(32, 40), (56, 64)]
    yield 'bytes_to_cells("é\\n\\\\", 2, 9)', [(16, 48)]
    yield "cwd(2, 3)", [(16, 40)]
    yield "packed_usage_in(64, 2, false)", [(16, 64)]
    for op in ("read_link", "file_read", "dir_read"):
        yield f'{op}("path", 2, 3)', [(16, 40)]
    for op in ("file_read_at", "dir_read_at"):
        yield f"{op}(64, 2, 3)", [(16, 40)]
    for op in ("packed_dir_read", "packed_dir_read_at", "packed_dir_scan"):
        path = '"path"' if op == "packed_dir_read" else "64"
        yield f"{op}({path}, 16, 3)", [(16, 19)]
    for op in ("file_info", "file_info_at", "packed_file_info_at", "packed_file_info_in"):
        path = '"path"' if op == "file_info" else "64"
        yield f"{op}({path}, 2, true)", [(16, 144)]


def cases():
    # @ marks byte overlap and ^ marks the existing descriptor diagnostic.
    # Probe both ends of every destination, including empty loans.
    for call, spans in writers():
        for start, end in spans:
            for at, n in [(start - 1, 1), (start, 1), (end - 1, 1), (end, 1), (end - 1, 0)]:
                mark = "@" if n and start <= at < end else ""
                yield f"borrow v = packed_slice({at}, {n}); let _discard_op = {mark}{call};"

    # Unknowns, invalid destinations and failed writes supply no evidence.
    for view in ("packed_slice(p, 4)", "packed_slice(0, p)", "subslice(s, 0, 4)",
                 "if flag { packed_slice(8, 1) } else { packed_slice(32, 1) }"):
        yield f"borrow v = {view}; let n = packed_set(16, 1);"
    yield "borrow v = packed_slice(p, 4); let n = packed_set(0, 1);"
    yield "borrow v = packed_slice(0, 1); let n = put_cell(p, 1);"
    yield "borrow v = packed_slice(0, 1); let n = packed_set(p, 1);"
    yield "borrow v = packed_slice(0, 1); let n = packed_set(0, 256);"
    yield "borrow v = packed_slice(0, 1); let n = packed_put_word(18446744073709551615, 1);"
    yield "borrow v = packed_slice(32760, 1); let _discard_op = cwd(0, 4096);"
    loan = "borrow v = packed_slice(16, 1); "
    for call in ("packed_set(p, 1)", "put_cell(p, 1)", "packed_copy(16, 64, p)",
                 "packed_read(16, p)", "packed_remove(16, p, 64)", "slice_put(s, 0, 1)",
                 "slice_put(packed_slice(16, 4), p, 1)", "slice_put(packed_slice(16, 1), 1, 1)",
                 "slice_put(packed_slice(16, 1), 0, 256)", "bytes_to_cells(text, 2, 4)",
                 'bytes_to_cells("ab", 2, 1)', 'bytes_to_cells("", 2, 4)',
                 "packed_copy(16, 18446744073709551615, 1)", "packed_remove(16, 1, 16)",
                 "put_cell(2305843009213693954, 1)", "read_cells(2, 4097)",
                 "packed_read(16, 18446744073709551615)", "local_poll(0, 19, 1)",
                 "packed_copy(32, 16, 1)", "packed_write(16, 1)"):
        yield loan + f"let _discard_op = {call};"

    yield "let buf = packed_slice(12, 9); let k = buf; borrow w = subslice(k, 4, 1); let n = @put_cell(2, 0);"
    yield "borrow w = if flag { packed_slice(16, 1) } else { packed_slice(16, 1) }; let n = @packed_set(16, p);"
    yield loan + "if flag { borrow w = packed_slice(48, 4); let n = @packed_set(16, 1); };"
    yield loan + "if flag { borrow w = packed_slice(48, 4); let n = @packed_set(48, 1); };"
    yield loan + "if flag { borrow w = packed_slice(48, 4); }; let n = @packed_set(16, 1);"
    yield loan + "let n = @packed_set(16, packed_get(20));"
    yield loan + "let n = packed_set(20, @packed_set(16, 1));"
    yield loan + "let i = 2; let copy = packed_slice(14, 6); let _discard_n = @slice_put(copy, i, 2);"
    yield loan + "let n = @packed_copy(16, p, 1);"
    yield loan + "let n = @packed_remove(16, 1, p);"
    yield "if flag { let old = packed_slice(16, 1); }; let fresh = s; borrow w = fresh; let n = packed_set(16, 1);"
    yield "for i in range(2) { borrow w = packed_slice(16, 1); }; let n = packed_set(16, 1);"
    yield "match ok(1) { ok(i) { borrow w = packed_slice(16, 1); } err(e) { let n = packed_set(16, 1); } };"
    yield "borrow w = if flag { let n = packed_set(16, 1); packed_slice(16, 1) } else { s };"
    yield "let left = packed_slice(0, 1); borrow w = left; let _discard_n = ^slice_put(left, 0, 65);"
    yield "let left = packed_slice(0, 2); borrow w = subslice(left, 1, 1); let _discard_n = ^slice_put(left, 0, 65);"


def run(*args, status=0):
    proc = subprocess.run(args, capture_output=True, timeout=30)
    assert proc.returncode == status, proc
    return proc


def check(compiler, path, *flags, expected=()):
    proc = run(*compiler, "check", "--json", *flags, path, status=2 if expected else 0)
    report = json.loads(proc.stdout)
    assert not proc.stderr and report["ok"] is (not expected), proc
    rows = report["diagnostics"]
    assert all(d["code"] == "check" and d["file"] == str(path) for d in rows), rows
    assert [(d["message"], d["byte"]) for d in rows] == list(expected), (rows, expected, path.read_text())
    return report


def decisions(compiler, tmp):
    probes = list(cases())
    rejected = 0
    path = tmp / "cases.oil"
    # Stay below the diagnostic limit while forcing state recovery after failures.
    for start in range(0, len(probes), 24):
        source = "fn main() -> unit {}\n"
        expected = []
        for i, body in enumerate(probes[start:start + 24]):
            source += (f"fn probe{i}(p: u64, s: slice, flag: bool, text: bytes) -> unit "
                       "needs { native, fs, local, stdin, stdout } {\n")
            for marker, message in (("@", OVERLAP), ("^", ORIGIN)):
                if marker in body:
                    before, after = body.split(marker)
                    expected.append((message, len((source + before).encode())))
                    body = before + after
            source += body + "\n}\n"
        path.write_text(source, encoding="utf-8")
        check(compiler, path, "--must-use", "--all")
        for flags in ((), ("--must-use",)):
            check(compiler, path, STRICT, *flags, "--all", expected=expected)
        rejected += len(expected)
    return len(probes) - rejected, rejected


def capacity(compiler, tmp):
    path = tmp / "full.oil"
    loans = "".join(f"borrow b{i} = packed_slice({i}, 1);" for i in range(64))
    prefix = "fn main()->unit{} fn full()->u64 needs{native}{" + loans
    for at in (0, 63, 64):
        path.write_text(prefix + f"packed_set({at}, 1)}}")
        check(compiler, path)
        check(compiler, path, STRICT, "--must-use", expected=[(OVERLAP, len(prefix))] if at < 64 else [])


def images(compiler, seed, host, targets, tmp):
    for name, output in (("scope", b"65\n66\n65\n68\n"), ("overlap", b"65\n66\n")):
        path = HERE / f"{name}.oil"
        ordinary = check(compiler, path, "--must-use")
        expected = []
        if name == "overlap":
            expected.append((OVERLAP, path.read_bytes().index(b"put_cell")))
        checked = check(compiler, path, "--must-use", STRICT, expected=expected)
        if expected:
            assert check(compiler, path, STRICT, "--detail", expected=expected) == checked
        else:
            assert checked == ordinary
        for target in targets:
            reference = tmp / f"{name}-{target}-seed"
            run(seed, "build", "--map", reference.with_suffix(".map"), path, "-o", reference, "--target", target)
            for mode, flags in (("ordinary", []), ("strict", [STRICT])):
                exe = tmp / f"{name}-{target}-{mode}"
                side = exe.with_suffix(".map")
                reject = bool(expected and flags)
                proc = run(*compiler, "build", *flags, "--must-use", "--map", side, path,
                           "-o", exe, "--target", target, status=2 if reject else 0)
                if reject:
                    assert not proc.stdout and proc.stderr == f"{OVERLAP} {expected[0][1]}\n".encode(), proc
                    assert not exe.exists() and not side.exists()
                    continue
                assert not proc.stderr and not proc.stdout
                assert exe.read_bytes() == reference.read_bytes()
                assert side.read_bytes() == reference.with_suffix(".map").read_bytes()
                if host == target:
                    proc = run(*compiler[:-1], exe)
                    assert proc.stdout == output and not proc.stderr, proc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path)
    parser.add_argument("--both", action="store_true")
    args = parser.parse_args()
    if not sys.platform.startswith("linux"):
        parser.error("requires Linux x64 or ARM64")
    runners, targets = hosts()
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)
    seed = BOOT / "seeds" / f"oil-{native}"
    for host, runner in runners.items():
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                build([seed], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            good, bad = decisions(compiler, tmp)
            capacity(compiler, tmp)
            images(compiler, seed, host, targets, tmp)
            print(f"{host} verified {good} controls, {bad} strict rejections, 64 live loans, "
                  "both target images, maps and runtime samples")


if __name__ == "__main__":
    main()
