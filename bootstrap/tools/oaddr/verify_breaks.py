"""Check reverse lookups against independently decoded statement starts."""
from collections import Counter, defaultdict
import json
import os
from struct import pack_into, unpack_from

from verify_stack import snapshot, source_options


def pinned(exe, side, paths):
    return ["--image", exe, "--expect", snapshot(exe, side, paths), *source_options(paths)]


def requests(items):
    return [arg for path, pos in items for arg in ("--break", path, pos)]


def verify_breaks(query, exe, side, paths, rows, escape, base=None):
    """Round-trip every statement, line and declaration in a small map."""
    opts = pinned(exe, side, paths)
    if base is not None:
        opts += ["--load-address", hex(base)]
    bias = (1 << 32 if base is None else base) if side.read_bytes()[:8] == b"oil.map2" else 0
    funcs, lines = rows
    names = {escape(path): path for path in paths}
    starts = {pc for pc, *_ in funcs}
    marks = defaultdict(list)
    items = []
    for row in reversed(lines):
        pc, _, _, loc = row
        path, line, column = loc.rsplit(":", 2)
        for pos in (line, f"{line}:{column}"):
            key = names[path], pos
            items.append(key)
            if pc not in starts:
                marks[key].append(row)
    items += [(paths[0], "9999999:9999999"), (paths[0].name, "1"),
              (str(paths[0].parent) + "/./" + paths[0].name, "1"),
              ("-missing:\t\n\\", "1"), ("x"*4095, "1"), *[(path, "1") for path in paths]]
    if marks:
        # Mixed results and duplicates must preserve all later hits.
        key = next(key for key in marks if ":" in key[1])
        line, column = map(int, key[1].split(":"))
        items += [(key[0], f"{line}:{column+1}"), key, key]
        assert query(*opts, "--break", key[0], f"{line:07d}:{column:07d}", side) == (
            query(*opts, *requests([key]), side))
    copies = Counter(paths)
    expected = []
    tsv = []
    addresses = []
    for i, (path, pos) in enumerate(items):
        line, _, col = pos.partition(":")
        request = dict(path=str(path), line=int(line), column=int(col) if col else None)
        count = copies[path]
        if count != 1:
            status = "ambiguous-path" if count else "missing-path"
        else:
            count = len(marks[path, pos])
            status = "resolved" if count == 1 else "ambiguous-statement" if count else "no-statement"
        hit = status == "resolved"
        expected.append(dict(index=i, request=request, status=status, matches=count, mapped=hit))
        addr, name, loc = "??", "??", "??:0:0"
        if hit:
            pc, _, name, loc = marks[path, pos][0]
            addr = hex(bias + pc)
            addresses.append(addr)
        tsv.append(f"{addr}\t{status}\t{count}\t{escape(path)}:{pos}\t{name}\t{loc}\n")
    args = [*requests(items), *opts, "--", side]
    assert query(*args, status=1) == "".join(tsv).encode()
    raw = query("--json", *args, status=1)
    assert raw.count(b"\n") == 1
    # Match the forward report down to file-relative bytes, excerpts,
    # offsets and both range boundaries. Empty functions yield no PCs.
    forward = json.loads(query("--json", *opts, side, *(addresses or ["0"]), status=0 if addresses else 1))
    frames = iter(forward.pop("frames"))
    for result in expected:
        if result["mapped"]:
            frame = next(frames)
            assert frame["statement"] and frame["address"] == frame["rangeStart"] == frame["lookup"]
            result.update({k: v for k, v in frame.items() if k not in ("index", "kind", "lookup")})
    assert json.loads(raw) == dict(forward, schema="oil.breakpoints.v1", breakpoints=expected)


def reject_breaks(query, run, compiler, target, exe, side, paths, rows):
    app, dep = paths
    opts = pinned(exe, side, paths)
    sources = source_options(paths)
    good = ["--break", dep, "4:5"]
    args = [*opts, "--json", *good]
    # Lambda occupies two bytes. A character column or a position midway
    # through a token must not move to the statement at byte column 23.
    report = json.loads(query(*args, "--break", app, "4:22", "--break", app, "4:24",
                              "--break", app, "4:23", side, status=1))
    assert [b["status"] for b in report["breakpoints"]] == [
        "resolved", "no-statement", "no-statement", "resolved"]
    query(*args, "--break", app, "0:1", side, status=2,
          diagnostic=b"oaddr: line and column start at one\n")
    for extra in (["--lines"], ["--functions"], ["--snapshot"], ["--stack", "-"],
                  ["--json"], ["--load-address", "0"], ["--break"], ["--break", app],
                  ["--break", "", "1"], ["--break", "x"*4096, "1"]):
        query(*args, *extra, side, status=2)
    query(*args, side, "0", status=2)
    for bad in ("", "0", "0000000", "-1", "+1", "1 ", " 1", "1\n", "0x1", "1.2", "1:0",
                ":1", "1:", "1:-2", "1:2:3", "1::2", "1: 2", "1:2 ", "１", "10000000",
                "1:10000000", "18446744073709551616", "1:18446744073709551617"):
        query(*args, "--break", app, bad, side, status=2)
    for bad in ([], opts[2:], opts[:4], ["--image", exe], ["--image", exe, *sources],
                [*opts[:4], "--source", app], [*opts[:4], *source_options(paths[::-1])],
                ["--image", exe, "--expect", "0"*64, *sources]):
        query(*bad, *good, "--json", side, status=2)

    # A second real build can have the same image and LF bitmap but a
    # different statement column. --image alone cannot tell them apart.
    original = dep.read_bytes()
    dep.write_bytes(original.replace(b"    let p = ", b"     let p ="))
    stale = exe.with_suffix(".stale")
    stale_map = exe.with_suffix(".stale.map")
    run(compiler, "build", "--map", stale_map, app, "-o", stale, "--target", target)
    dep.write_bytes(original)
    assert stale.read_bytes() == exe.read_bytes() and stale_map.read_bytes() != side.read_bytes()
    assert f"{dep}:4:6".encode() in query("--image", exe, "--lines", stale_map)
    query(*args, stale_map, status=2, diagnostic=b"oaddr: snapshot mismatch\n")
    # Even a same-length edit outside the queried file invalidates every hit.
    original = app.read_bytes()
    app.write_bytes(original.replace(b"22", b"23"))
    query(*args, side, status=2, diagnostic=b"oaddr: snapshot mismatch\n")
    app.write_bytes(original)
    bad = exe.with_suffix(".bad")
    bad.write_bytes(exe.read_bytes()[:-1])
    query("--image", bad, *opts[2:], *good, side, status=2, diagnostic=b"oaddr: image does not match map\n")
    broken = exe.with_suffix(".broken")
    data = bytearray(side.read_bytes())
    broken.write_bytes(data[:-1])
    query(*args, broken, status=2, diagnostic=b"oaddr: invalid or truncated map\n")
    # Corrupt the last point after a valid first answer. Also check a
    # structurally valid shifted PC which passes the ordinary image check.
    mark = 64 + sum(16 + len(os.fsencode(p)) for p in paths) + sum(24 + len(r[2]) for r in rows[0])
    last = mark + 8 * (unpack_from("<Q", data, 56)[0] - 1)
    pack_into("<I", data, last, 0)
    broken.write_bytes(data)
    query(*args, broken, status=2, diagnostic=b"oaddr: invalid or truncated map\n")
    data = bytearray(side.read_bytes())
    pack_into("<I", data, mark, unpack_from("<I", data, mark)[0] + 4)
    broken.write_bytes(data)
    query("--image", exe, "--lines", broken)
    query(*args, broken, status=2, diagnostic=b"oaddr: snapshot mismatch\n")
    # A well-formed map may name the very same token twice. Even an
    # exact column must not select either address or disclose it in JSON.
    data = bytearray(side.read_bytes())
    data[mark+12:mark+16] = data[mark+4:mark+8]
    broken.write_bytes(data)
    report = json.loads(query(*pinned(exe, broken, paths), "--json", *good, broken, status=1))
    assert report["breakpoints"] == [dict(index=0, status="ambiguous-statement", matches=2,
        request=dict(path=str(dep), line=4, column=5), mapped=False)]


def large_batch(query, exe, side, path, calls):
    """Resolve 8192 positions in a single line of over 200,000 calls."""
    opts = pinned(exe, side, [path])
    raw = side.read_bytes()
    marks = len(raw) - 8*((path.stat().st_size + 63)//64 + calls)
    items, expected = [], []
    # Spread requests over the whole table, including both ends.
    for j in range(8192):
        row = (8191 - j) * (calls - 1) // 8191
        pc, off = unpack_from("<II", raw, marks + 8 * row)
        loc = f"{path}:1:{off+1}"
        items.append((path, f"1:{off+1}"))
        expected.append(f"{pc:#x}\tresolved\t1\t{loc}\tmain\t{loc}\n")
    args = requests(items)
    assert query(*opts, *args, side) == "".join(expected).encode()
    query(*opts, *args, "--break", path, "1", side, status=2, diagnostic=b"oaddr: more than 8192 breakpoints\n")
    assert query(*opts, "--break", path, "1", side, status=1) == (
        f"??\tambiguous-statement\t{calls}\t{path}:1\t??\t??:0:0\n").encode()
    print(f"Verified 8,192 requests and {calls:,} statements on one source line")


def imported_batch(tmp, compiler, targets, runners, run, query, call_target, escape):
    """Exercise all 2048 distinct paths. Each import has one retained function."""
    folder = tmp / "modules"
    folder.mkdir()
    entry = folder / "entry.oil"
    modules = [folder / f"d{i}.oil" for i in range(2047)]
    for path in modules:
        path.write_text(f"fn {path.stem}()->u64{{\n    1\n}}\nfn unused{path.stem}()->u64{{\n    2\n}}")
    entry.write_text("".join(f"use {p.stem};\n" for p in modules) +
                     "fn main()->unit needs{stdout}{\n" +
                     "".join(f"    print({p.stem}());\n" for p in reversed(modules)) + "}")
    # All dependencies use the same local line and column. Request them in
    # reverse file order alongside each caller and a pruned statement.
    items = []
    for i, path in enumerate(reversed(modules)):
        items.extend([(entry, str(2049+i)), (path, "2:5"), (path, "5:5")])
    for target in targets:
        exe, side = tmp / f"imports-{target}", tmp / f"imports-{target}.map"
        run(compiler, "build", "--reachable", "--map", side, entry, "-o", exe, "--target", target)
        if target in runners:
            assert run(*runners[target], exe) == b"1\n" * len(modules)
        opts = pinned(exe, side, [entry, *modules])
        output = query(*opts, *requests(items), side, status=1).decode().splitlines()
        assert len(output) == len(items)
        image = exe.read_bytes()
        prologue = 11 if target == "linux-x64" else 12
        for i, path in enumerate(reversed(modules)):
            caller, hit, miss = output[3*i:3*i+3]
            call = int(caller.split()[0], 16)
            # Decode each actual direct call, independently of map positions.
            pc = call_target(target, image, call) + prologue
            loc = f"{escape(path)}:2:5"
            assert hit == f"{pc:#x}\tresolved\t1\t{loc}\t{path.stem}\t{loc}"
            assert miss == f"??\tno-statement\t0\t{escape(path)}:5:5\t??\t??:0:0"
        print(f"{target} verified 2,047 imported breakpoint addresses against direct calls and pruned code")
