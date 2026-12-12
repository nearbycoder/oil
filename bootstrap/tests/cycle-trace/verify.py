"""Check complete recursive call traces against the original source bytes."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, hosts

DETAIL = ("--json", "--detail")
MESSAGE = "recursive call cycle"


def run(compiler, *args, status=2):
    p = subprocess.run([*compiler, *args], capture_output=True, timeout=60)
    assert p.returncode == status, (args, p.returncode, p.stdout[:500], p.stderr)
    return p


def report(compiler, *args, ok=False):
    p = run(compiler, "check", *args, status=0 if ok else 2)
    assert not p.stderr and p.stdout.count(b"\n") == 1 and p.stdout.endswith(b"\n"), p.stderr
    reply = json.loads(p.stdout)
    assert reply["schema"] == "oil.check.v1" and reply["ok"] is ok
    if ok:
        assert reply["diagnostics"] == []
        return reply
    issue, = reply["diagnostics"]
    return issue


def span(path, base, offset, name, line, column):
    return dict(file=os.fsencode(path).decode("utf-8", "replace"), byte=offset,
                combinedByte=base + offset, endByte=offset + len(name), line=line, column=column)


def trace(compiler, folder, files, order, roots=None):
    # @ marks the participating reference to a callee, # its declaration.
    # List files in load order, independently of DFS or declaration order.
    calls, declarations, paths = {}, {}, []
    base = 0
    for filename, source in files:
        path = folder / (filename + ".oil")
        data = source.encode()
        for mark in re.finditer(rb"([@#])(\w+)", data):
            table = calls if mark[1] == b"@" else declarations
            name = mark[2].decode()
            assert name not in table
            before = data[:mark.start()].replace(b"@", b"").replace(b"#", b"")
            table[name] = span(path, base, len(before), name,
                               before.count(b"\n") + 1, len(before) - before.rfind(b"\n"))
        path.write_bytes(data.replace(b"@", b"").replace(b"#", b""))
        paths.append(path)
        base += path.stat().st_size + 1
    paths = paths[:roots]
    expected = []
    for i, (caller, kind) in enumerate(order):
        callee = order[(i + 1) % len(order)][0]
        expected.append(dict(calls[callee], caller=caller, callee=callee, kind=kind,
                             declaration=declarations[callee]))
    detailed = dict(expected[-1], code="call.cycle", message=MESSAGE, cycle=expected)
    assert report(compiler, *DETAIL, *paths) == detailed, files
    assert report(compiler, *paths, "--strict-borrows", "--must-use", *DETAIL) == detailed, files
    assert report(compiler, "--must-use", "--detail", *paths, "--json", "--strict-borrows") == detailed

    legacy = dict(calls[order[0][0]], code="name", message=MESSAGE)
    del legacy["endByte"]
    assert report(compiler, "--json", *paths) == legacy
    assert report(compiler, "--json", "--all", *paths) == legacy
    image, side = folder / "image", folder / "image.map"
    for args in [("check", *paths), ("build", *paths, "-o", image),
                 ("build", "--must-use", "--map", side, *paths, "-o", image),
                 ("build", "--reachable", "--strict-borrows", "--map", side,
                  "--must-use", *paths, "-o", image)]:
        p = run(compiler, *args)
        assert not p.stdout and p.stderr == f"{MESSAGE} {legacy['combinedByte']}\n".encode(), p
        assert not image.exists() and not side.exists()


def cases(compiler, folder):
    trace(compiler, folder, [("self", "fn #main()->unit{@main()}")], [("main", "call")])
    # A signed interval can appear in either a retained or a discarded
    # signature. Both graphs must still reject the cycle under --reachable.
    for live in (False, True):
        body = "let n:i64=down(-1);" if live else ""
        trace(compiler, folder, [("signed", "fn main()->unit{" + body + "}"
              "fn #down(n:i64[-2..=2])->i64{@up(n)}"
              "fn #up(n:i64[-2..=2])->i64{@down(n)}")], [("down", "call"), ("up", "call")])
    # A compiled prefix, fan-in, repeated calls, multiple possible cycles
    # and colliding names. The caller and its call can be in separate files.
    trace(compiler, folder, [
        ("start", "fn done()->unit{} fn main()->unit{outer()} fn outer()->unit{widget0018()}"),
        ("empty", ""),
        ("a", 'fn #widget0018()->unit{done();let text="widget0102()"; // widget0018()'),
        ("b", "@widget0102();widget0102();widget0018()}\r\nfn #last()->unit{\n"
              'let label="λ😀"; @widget0018()}'),
        ("c", "fn #widget0102()->unit{done();@last()} fn unrelated()->unit{unrelated()}"),
    ], [("widget0018", "call"), ("widget0102", "call"), ("last", "call")])

    # DFS visits leaf, lib, app. Combined offsets follow app, lib, leaf.
    trace(compiler, folder, [
        ('app "α"', "use lib; use leaf;\nfn main()->unit{} fn #root()->unit{@bridge()}"),
        ("lib", "use leaf;\nconst N:u64=1;\n" + " " * 250 + "fn #bridge()->unit{@child()}"),
        ("leaf", "record Row(n:u64);\r\nexport fn #child()->unit{@root()}"),
    ], [("child", "call"), ("root", "call"), ("bridge", "call")], roots=1)

    # The callback receiver has already compiled. Only the callback name
    # belongs to the cycle, even when it follows a nested ordinary call.
    trace(compiler, folder, [("callbacks", """
        fn apply(x:u64,f:fn(u64)->u64)->u64{f(x)}
        fn main()->unit{}
        fn #left(x:u64)->u64{@right(x)}
        fn #right(x:u64)->u64{apply(wrap_add(1,x),@left)}
    """)], [("left", "call"), ("right", "callback")])
    trace(compiler, folder, [("handlers", """
        fn main()->unit{}
        fn #a(n:u64,s:bool)->result{let p=defer(@b,n);ok(n)}
        fn #b(n:u64,s:bool)->result{let p=and_then(recover(defer(okay,n),okay),@c);ok(n)}
        fn #c(n:u64,s:bool)->result{let p=recover(and_then(defer(okay,len(")")),okay),@a);ok(n)}
        fn okay(n:u64,s:bool)->result{ok(n)}
    """)], [("a", "defer"), ("b", "and_then"), ("c", "recover")])
    # Each caller suspends inside a chain, then revisits the finished leaf.
    # The closing reference must come from the live scan, not the position
    # saved when again descended into other.
    trace(compiler, folder, [("resume", """
        fn main()->unit{let p=defer(start,0);}
        fn #start(n:u64,s:bool)->result{
            let p=and_then(recover(defer(leaf,n),leaf),@again);ok(n)
        }
        fn #again(n:u64,s:bool)->result{
            let p=recover(and_then(defer(other,n),leaf),@start);ok(n)
        }
        fn leaf(n:u64,s:bool)->result{ok(n)}
        fn other(n:u64,s:bool)->result{leaf(n,s)}
    """)], [("start", "and_then"), ("again", "recover")])
    trace(compiler, folder, [("update", """
        record Row(n:u64);
        enum Event { Step(Row) }
        fn main()->unit{}
        fn #Step(e:Event)->Row{match e{
            Event.Step(v) if v.n>0{Row(n:1,..@Step(e))}
            Event.Step(v){v}
        }}
    """)], [("Step", "call")])


def other_modes(compiler, folder):
    path = folder / "app.oil"
    # Callback parameters and scalar arguments that shadow functions
    # must not invent cycles during a forward restart.
    path.write_text("""
        fn main()->unit{let main=2;let n=apply(id,main);}
        fn apply(apply:fn(u64)->u64,n:u64)->u64{apply(n)}
        fn id(n:u64)->u64{n}
    """)
    ordinary = report(compiler, "--json", path, ok=True)
    assert report(compiler, *DETAIL, "--must-use", path, ok=True) == ordinary
    path.write_text("fn main()->unit{let status=err(7);} fn bad()->unit{bad()}")
    issue = report(compiler, *DETAIL, "--must-use", path)
    assert issue["code"] == "discarded-result" and "cycle" not in issue, issue
    path.write_text("use app;fn main()->unit{}")
    issue = report(compiler, *DETAIL, path)
    assert issue["message"] == "cyclic import" and issue == report(compiler, "--json", path)
    return ordinary["tokenSlots"] - ordinary["tokens"] - 1


def import_limit(compiler, folder):
    # One explicit file and 2,047 imports. Cross the file boundary at
    # every edge, including the last declaration back to the first.
    app = folder / "modules.oil"
    count = 2047
    modules = [folder / f"m{i}.oil" for i in range(count)]
    app.write_text("".join(f"use m{i};" for i in range(count)) + "fn main()->unit{}")
    base = app.stat().st_size + 1
    declarations = []
    for i, path in enumerate(modules):
        path.write_text(f"fn a{i}()->unit{{a{(i + 1) % count}()}}")
        declarations.append(span(path, base, 3, f"a{i}", 1, 4))
        base += path.stat().st_size + 1
    edges = report(compiler, *DETAIL, app)["cycle"]
    assert len(edges) == count
    for i, edge in enumerate(edges):
        assert edge["file"] == declarations[i]["file"]
        assert edge["declaration"] == declarations[(i + 1) % count]


def capacity(compiler, folder, builtins):
    # Fill all descriptors, tokens and 4 MiB. Alternating between the two
    # halves forces backwards lookups. Repeating the imported path would
    # exhaust the 8 MiB immutable byte arena if each span made a snapshot.
    nested = folder / ("a" * 140) / ("b" * 120)
    nested.mkdir(parents=True)
    app, ring = nested / "app.oil", nested / "ring.oil"
    app.write_bytes(b"use ring;")
    base = app.stat().st_size + 1
    count = 16384 - builtins
    names = ["main"] + [f"f{i}" for i in range(1, count)]
    order = [*range(0, count, 2), *range(1, count, 2)]
    rows = [f"fn {name}()->unit{{{names[(i+1) % count]}()}}\n".encode()
            for i, name in enumerate(names)]
    # Each row takes 11 tokens plus three for the import and one EOF.
    # Place the padding after the first unresolved call.
    loops, extra = divmod(1048576 - builtins - 4 - 11 * count, 10)
    original = rows[1]
    body = b"for i in range(0){};" * loops + b"(" * (extra // 2) + b"f2()"
    rows[1] = original.replace(b"f2()", body + b")" * (extra // 2) + b";" * (extra % 2))
    pad = 4194304 - base - sum(map(len, rows))
    ring.write_bytes(b"//" + b"." * (pad - 3) + b"\n" + b"".join(rows[i] for i in order))
    starts = {}
    at = pad
    for line, i in enumerate(order, 2):
        starts[i] = (at, line)
        at += len(rows[i])
    issue = report(compiler, *DETAIL, app)
    edges = issue.pop("cycle")
    assert len(edges) == count and issue == dict(edges[-1], code="call.cycle", message=MESSAGE)
    for i, edge in enumerate(edges):
        j = (i + 1) % count
        name = names[j]
        start, line = starts[i]
        target, definition = starts[j]
        col = rows[i].rindex(name.encode() + b"()")
        call = span(ring, base, start + col, name, line, col + 1)
        decl = span(ring, base, target + 3, name, definition, 4)
        assert edge == dict(call, kind="call", caller=names[i], callee=name, declaration=decl), edge
    ring.write_bytes(b"".join(rows) + b";")
    assert report(compiler, *DETAIL, app)["message"] == "too many tokens"
    rows[1] = original
    ring.write_bytes(b"".join(rows) + b"fn extra()->unit{}")
    assert report(compiler, *DETAIL, app)["message"] == "too many functions"
    print(f"Verified all {count} user functions in one cycle and rejection one over the limit")


if __name__ == "__main__":
    if len(sys.argv) > 2 or not sys.platform.startswith("linux"):
        raise SystemExit("usage on Linux: verify.py [STAGED_COMPILERS_DIRECTORY]")
    runners, targets = hosts()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        if len(sys.argv) == 2:
            stages = Path(sys.argv[1]).resolve()
        else:
            stages = root
            host = next(cpu for cpu, runner in runners.items() if not runner)
            for target in targets:
                build([BOOT / "seeds" / f"oil-{host}"], BOOT / "oil.oil",
                      stages / f"oil-{target}", target)
        for cpu, runner in runners.items():
            command = [*runner, stages / f"oil-{cpu}"]
            folder = root / (cpu + ' "λ"\\\t' + os.fsdecode(b"\xff"))
            folder.mkdir()
            cases(command, folder)
            builtins = other_modes(command, folder)
            import_limit(command, folder)
            capacity(command, folder, builtins)
            print(f"{cpu} verified cycle edges, declaration spans, imports and legacy modes")
