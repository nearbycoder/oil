"""Cross-check record updates, option tags, loans and integer bounds."""
import itertools
import json
import operator
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, check, hosts

MAX = (1 << 64) - 1
TYPES = ("u64", "bool", "bytes", "slice")
FIELDS = ("head", "a", "b", "count", "c", "extra", "tail", "ready")
ROW_LINES = 5 + len(FIELDS)  # alias, three options, quotient, returned fields


def sample(kind, index):
    """Return an Oil expression and its independently observed value."""
    if kind == "bool":
        return ("false", "0") if index % 2 == 0 else ("true", "1")
    if kind == "bytes":
        return f'"v{index}"', f"v{index}"
    if kind == "slice":
        # Starts 0..31 hold bytes 200..231. Include empty and invalid children.
        length = index % 7
        if length == 6:
            return "subslice(packed_slice(0, 1), 1, 1)", "22"
        start = index % 32
        value = 1000 * length + 200 + start if length else 34
        return f"packed_slice({start}, {length})", str(value)
    if kind == "count":
        value = (index // 16 + index % 2) % 4 + 1
        return str(value), str(value)
    assert kind == "u64"
    return str(MAX - index), str(MAX - index)


def display(kind, name):
    if kind == "bool":
        return f"number({name})"
    if kind == "slice":
        return f"inspect({name})"
    return name


def rows():
    lines = [(HERE / "rows.oil").read_text(), """
fn main() -> unit needs { native, stdout } {
    let memory = packed_slice(0, 32);
    for i in range(32) { let written = slice_put(memory, i, 200 + i); };
"""]
    expected = []
    triples = list(itertools.product(TYPES, repeat=3))
    for mask in range(256):
        # Vary each bit for a fixed substitution, including the repeated A.
        a, b, c = triples[(mask & 63) ^ ((mask >> 6) * 21)]
        kinds = ("slice", a, b, "count", c, a, "slice", "bool")
        values = [[sample(t, 16 * mask + 2 * i + bit) for bit in (0, 1)]
                  for i, t in enumerate(kinds)]
        base = ", ".join(pair[0][0] for pair in values)
        bits = [(mask >> i) & 1 for i in range(8)]
        overrides = [f"{FIELDS[i]}: {values[i][1][0]}" for i in reversed(range(8)) if bits[i]]
        updated = [pair[bit][1] for pair, bit in zip(values, bits)]
        # A present option selects the opposite field value, even for
        # false, 0 and "". Its payload and its tag are observed separately.
        other = [pair[1 - bit] for pair, bit in zip(values, bits)]
        n, label, flag = (str(MAX), '"present"', "true") if mask % 2 else ("0", '""', "false")
        lines.extend([
            "if true {",
            f"let base = Row({base});",
            f"let r: Row<{a}, {b}, {c}, slice> = Row({', '.join(overrides + ['..base'])});",
            "borrow v = r.head;",
            "for tags in range(8) {",
            f"let next = route(if (tags & 1) != 0 {{ some({n}) }} else {{ none }}, r, v,",
            f"    if (tags & 2) == 0 {{ none }} else {{ some({label}) }}, {other[1][0]},",
            f"    if (tags & 4) != 0 {{ some({flag}) }} else {{ none }}, {other[2][0]},",
            f"    {other[4][0]}, base.count);",
            *(f"print({display(kind, 'next.' + field)});" for field, kind in zip(FIELDS, kinds)),
            "};", "};",
        ])
        for tags in range(8):
            after = updated.copy()
            expected.append(updated[0])
            for bit, field, payload in [(1, 1, n), (2, 2, label.strip('"')), (4, 4, str(mask % 2))]:
                expected.append(payload if tags & bit else "-")
                if tags & bit:
                    after[field] = other[field][1]
            count = int(updated[3])
            expected.append(str(60 // count))
            after[3] = str(count + 1) if count < 4 else values[3][0][1]
            expected.extend(after)
    assert len(expected) == 256 * 8 * ROW_LINES
    return "\n".join(lines + ["}"]), expected


def ranges():
    """Compare exact reachable endpoints against bounds on generic updates."""
    ops = [("<", operator.lt), ("<=", operator.le), (">", operator.gt),
           (">=", operator.ge), ("==", operator.eq), ("!=", operator.ne)]
    records, functions, calls, expected, failures = [], [], [], [], []
    for width in (8, 16, 32, 64):
        low = 0 if width == 8 else (1 << width) - 4
        high = low + 3
        values = range(low, high + 1)
        source = f"record Input{width}<T>(view:T,n:u{width}[{low}..={high}]);"
        records.append(source)
        for (symbol, op), reverse in itertools.product(ops, (False, True)):
            # At an endpoint even the != arm has a contiguous range.
            pivot = low if symbol in ("==", "!=") else low + 2
            condition = f"{pivot}{symbol}n" if reverse else f"n{symbol}{pivot}"
            outcomes = [op(pivot, x) if reverse else op(x, pivot) for x in values]
            name = f"test{len(functions)}"
            header = (f"fn {name}(r:Input{width}<slice>)->u64{{"
                      f"match some(Input{width}(..r).n){{none{{8}} some(n){{if {condition}")
            arms = []
            for taken in (True, False):
                reachable = [x for x, result in zip(values, outcomes) if result == taken]
                lo, hi = min(reachable), max(reachable)
                kind = f"Bound{len(records)}"
                decl = f"record {kind}<T>(n:u{width}[{lo}..={hi}],view:T);"
                records.append(decl)
                arms.append(f"{{{kind}(n:n,..{kind}({lo},r.view)).n-{low}+{4 if taken else 0}}}")

                # Exclude one reachable endpoint and actually call the
                # function with it. Keep the update base in range.
                if lo != hi:
                    start, end, excluded = (lo + 1, hi, lo) if reverse else (lo, hi - 1, hi)
                    bad_decl = f"record Bound<T>(n:u{width}[{start}..={end}],view:T);"
                    bad = f"{{Bound(n:@n,..Bound({start},r.view)).n}}"
                    branch = bad + "else{0}" if taken else "{0}else" + bad
                    call = f"let x={name}(Input{width}(packed_slice(0,1),{excluded}));"
                    failures.append((source + bad_decl + header + branch + "}}}fn main()->unit{" + call + "}",
                                     "field outside declared range"))
            functions.append(header + "else".join(arms) + "}}}")
            for x, result in zip(values, outcomes):
                calls.append(f"print({name}(Input{width}(packed_slice(0,1),{x})));")
                expected.append(str(x - low + 4 * result))
    program = "\n".join([*records, *functions, "fn main()->unit needs{stdout}{", *calls, "}"])
    return program, expected, failures


def invalid():
    # @ marks the offending byte in a complete, single-error program.
    record = "record Frame<V>(head:V, n:u8[1..=4], tail:V);\n"
    # One more payload word than route, with three option tags as before.
    yield (record + "fn crowded<T>(a:Frame<T>,b:Frame<T>,c:Frame<T>,d:Frame<T>,"
           "v:option<bool>,w:option<bytes>,k:option<u64>,borrow s:slice,x:T)->unit@{}"
           "fn main()->unit{}"), "too many argument slots"
    frame = record + """fn main()->unit needs{native}{
    let s=packed_slice(1,4);
    let r=Frame(s,2,s);
    borrow loan=Frame(n:3,..r).head;
    let alias:slice=subslice(loan,1,2);
    let tag=some(r.n);
"""
    helpers = """
fn take<T>(r:Frame<T>, tag:option<u64>, v:T)->unit{}
fn plain(tag:option<u64>, r:Frame<slice>, v:slice)->unit{}
fn copy<V>(r:Frame<V>)->Frame<V>{Frame(..r)}
"""
    for view in ("loan", "alias", "subslice(alias,2,0)"):
        for body, message in [
            (f"let v=@slice_put({view},0,0);", "cannot write through borrowed slice"),
            (f"@plain(tag,r,{view})", "borrowed slice requires borrow parameter"),
            (f"take(r,tag,@{view})", "invalid type argument"),
            (f"let v=Frame(@{view},1,s);", "invalid type argument"),
            (f"let v=Frame(tail:s,n:1,head:@{view});", "invalid type argument"),
            (f"let v=Frame(tail:@{view},..copy(r));", "invalid type argument"),
            (f"let v=Frame(head:s,n:2,tail:@{view},..r);", "invalid type argument"),
            (f"let v=match tag{{some(x){{s}}none{{{view}@}}}};", "borrowed slice escapes block"),
            (f"let v=fold i in range(0) with x={view}@{{s}};", "cannot fold borrowed slice"),
        ]:
            yield frame + body + "}" + helpers, message

    for body, message in [
        ("let x=Frame(head:@tag,..r);", "invalid type argument"),
        ("let x=Frame(n:2,tail:@some(r.n),..r);", "invalid type argument"),
        ("let x=Frame(head:true,tail:false,n:1,..@copy(r));", "record update base type mismatch"),
        ("let x=Frame(head:1,..@Frame(n:1,..r));", "record update base type mismatch"),
        ("let x=Frame(n:2,..@tag);", "record update base type mismatch"),
        ("let x=some(@copy(r).head);", "invalid option payload type"),
        ("let x=some(@alias);", "invalid option payload type"),
        ("let x=some(@Frame(n:1,..r));", "invalid option payload type"),
        ("let x=Frame(n:@match tag{some(k){k}none{0}},..r);", "field outside declared range"),
        ("let x=Frame(n:@copy(r).n+1,..r);", "field outside declared range"),
        ("let x=Frame(n:@slice_len(alias),..r);", "field outside declared range"),
        ("let x=Frame(n:@Frame(1,2,1).head,..r);", "field outside declared range"),
        ("let x=match some(Frame(1,2,1).tail){some(k){20@/k}none{0}};", "possible division by zero"),
        ("let x=fold i in range(0) with a=some(0){tag};"
         "let v=match x{some(k){20@/k}none{0}};", "possible division by zero"),
        ("let x=fold i in range(2) with a=tag{some(0)};"
         "let v=match x{none{0}some(k){20@/k}};", "possible division by zero"),
    ]:
        yield frame + body + "}" + helpers, message


def reject(compiler, targets, tmp, marked, message):
    before, after = marked.split("@")
    path = tmp / "invalid.oil"
    path.write_text(before + after)
    p = subprocess.run([*compiler, "check", "--json", path], capture_output=True, timeout=15)
    assert p.returncode == 2 and not p.stderr, (marked, p)
    report = json.loads(p.stdout)
    assert report["schema"] == "oil.check.v1" and report["ok"] is False, (marked, report)
    issue, = report["diagnostics"]
    code = "range" if message in ("field outside declared range", "possible division by zero") else "check"
    assert (issue["code"], issue["message"], issue["file"], issue["byte"]) == (
        code, message, str(path), len(before.encode())), (marked, issue)
    for target in targets:
        build(compiler, path, tmp / "invalid", target, message)


def execute(runner, exe, expected):
    p = subprocess.run([*runner, exe], capture_output=True, timeout=15)
    assert p.returncode == 0 and not p.stderr, (exe, p.returncode, p.stderr)
    if p.stdout != expected:
        lines = itertools.zip_longest(p.stdout.splitlines(True), expected.splitlines(True))
        for i, (actual, wanted) in enumerate(lines):
            if actual != wanted:
                mask, tags = divmod(i // ROW_LINES, 8)
                case = f"mask {mask}, tags {tags}, " if exe.name.startswith("rows-") else ""
                raise AssertionError(f"{exe.name} {case}line {i+1}: got {actual!r}, expected {wanted!r}")


def verify(tmp, compilers):
    runners, targets = hosts()
    if compilers is None:
        compilers = tmp
        native = next(cpu for cpu, runner in runners.items() if not runner)
        for cpu in runners:
            build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", tmp / f"oil-{cpu}", cpu)

    row_source, row_output = rows()
    bounds_source, bounds_output, failures = ranges()
    failures.extend(invalid())
    programs = {HERE / "alias.oil": (HERE / "alias.out").read_bytes()}
    for name, program, output in [("rows", row_source, row_output), ("ranges", bounds_source, bounds_output)]:
        path = tmp / f"{name}.oil"
        path.write_text(program)
        programs[path] = ("\n".join(output) + "\n").encode()

    images = {}
    for host, runner in runners.items():
        compiler = [*runner, compilers / f"oil-{host}"]
        for source, expected in programs.items():
            check(compiler, source)
            for target in targets:
                exe = tmp / f"{source.stem}-{host}-{target}"
                build(compiler, source, exe, target)
                data = exe.read_bytes()
                assert images.setdefault((source, target), data) == data, exe
                if host == target:
                    execute(runner, exe, expected)
        for marked, message in failures:
            reject(compiler, targets, tmp, marked, message)
        print(f"{host} verified 256 masks × 8 tag sets, alias reads, {len(bounds_output)} guard results "
              f"and {len(failures)} rejections. Built for {', '.join(targets)}")
    if len(runners) > 1:
        print("Both Linux compilers produced identical images per target")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [COMPILERS_DIRECTORY]")
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder), Path(sys.argv[1]) if len(sys.argv) == 2 else None)
