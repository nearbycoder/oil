"""Independent oracles for graph order, lock bytes, path checks and errors."""

from hashlib import sha256
from pathlib import Path
from random import Random
import json
import os
import subprocess
import sys
import tempfile


COMMAND = [Path(arg).resolve() for arg in sys.argv[2:]]
COMPILER = [*COMMAND[:-1], Path(sys.argv[1]).resolve()]


def run(directory, *args, error=None):
    proc = subprocess.run(
        [*COMMAND, *args], cwd=directory, capture_output=True, timeout=20
    )
    if error is None:
        assert proc.returncode == 0 and not proc.stderr, (args, proc.returncode, proc.stderr)
    else:
        assert proc.returncode == 2 and not proc.stdout, (args, proc.returncode, proc.stderr)
        assert error.encode() in proc.stderr, (error, proc.stderr)
    return proc.stdout


def snapshot(project, paths):
    expected = b"".join(
        path.encode() + b"\0" + (project / path).read_bytes() + b"\0" for path in paths
    ) + b"\0"
    digest = sha256((project / "Oil.pack").read_bytes()).hexdigest().encode()
    for command in ("snapshot", "snapshot-locked"):
        assert run(project, command) == expected
        assert run(project.parent, command, project.name, "--manifest-digest") == (
            digest + b"  Oil.pack\n" + expected
        )


def inventory(project, packages, modules):
    def digest(path):
        return sha256((project / path).read_bytes()).hexdigest()

    expected = {
        "schema": "oil.pack.graph.v1",
        "root": packages[-1][0],
        "manifestSha256": digest("Oil.pack"),
        "packages": [{"name": name, "dependencies": deps} for name, deps in packages],
        "modules": [
            {"path": path, "package": owner, "sha256": digest(path), "imports": imports}
            for path, owner, imports in modules
        ],
    }
    report = run(project, "graph-locked")
    assert json.loads(report) == expected
    assert report == run(project.parent, "graph-locked", project.name + "/")
    assert report == (json.dumps(expected, separators=(",", ":")) + "\n").encode()


def graph(project):
    # Reorder declarations without changing the edges. The postorder must
    # stay fixed but the manifest digest must follow its exact spelling.
    rng = Random(40)
    nodes = list(range(60))
    edges = {i: rng.sample(nodes[:i], min(i, 3)) for i in nodes}
    edges[59] = list(range(58, -1, -1))
    order = []

    def visit(i):
        if i not in order:
            for dep in edges[i]:
                visit(dep)
            order.append(i)

    visit(59)
    for i in nodes:
        (project / f"{i}.oil").write_bytes(f"// package {i}".encode())
    names = [f"{i}.oil" for i in order]
    bundle = b"\n".join((project / path).read_bytes() for path in names)
    for _ in range(3):
        rng.shuffle(nodes)
        lines = ["# project", "", "root\tp59  # application"]
        for i in nodes:
            lines.append(f"package p{i}")
            lines.extend(f" dep p{dep}" for dep in edges[i])
            lines.append(f" source {i}.oil")
        (project / "Oil.pack").write_bytes("\r\n".join(lines).encode())
        expected = b"".join(
            f"{sha256((project / name).read_bytes()).hexdigest()}  {name}\n".encode()
            for name in ["Oil.pack", *names]
        )
        assert run(project, "list") == "".join(f"{n}\n" for n in names).encode()
        assert run(project, "bundle") == bundle
        assert run(project, "lock") == expected
        (project / "Oil.lock").write_bytes(expected)
        assert run(project.parent, "locked", project.name + "/") == bundle
        snapshot(project, names)
        inventory(
            project,
            [(f"p{i}", [f"p{d}" for d in edges[i]]) for i in order],
            [(f"{i}.oil", f"p{i}", []) for i in order],
        )


def module_edges(directory):
    # A sibling import can pull a file owned by a later package ahead of
    # its importer. Only the manifest's validated relative names enter JSON.
    project = directory / 'quoted "directory" \\ with spaces'
    (project / "a").mkdir(parents=True)
    (project / "b").mkdir()
    (project / "Oil.pack").write_text(
        "root App_1\npackage App_1\ndep lib-A\nsource a/helper.oil\nsource b/main.oil\n"
        "package lib-A\nsource a/main.oil\nsource a/leaf.oil\nsource b/leaf.oil\n"
    )
    (project / "a/main.oil").write_bytes(b"use helper;use leaf;use helper;")
    (project / "a/helper.oil").write_bytes(b"use leaf;\r\n// use hidden;")
    (project / "a/leaf.oil").write_bytes(b"")
    (project / "b/leaf.oil").write_bytes(b"// other leaf")
    (project / "b/main.oil").write_bytes(b'use leaf;fn text()->bytes{"use helper;"}')
    (project / "Oil.lock").write_bytes(run(project, "lock"))
    inventory(project, [("lib-A", []), ("App_1", ["lib-A"])], [
        ("a/leaf.oil", "lib-A", []),
        ("a/helper.oil", "App_1", ["a/leaf.oil"]),
        ("a/main.oil", "lib-A", ["a/leaf.oil", "a/helper.oil"]),
        ("b/leaf.oil", "lib-A", []),
        ("b/main.oil", "App_1", ["b/leaf.oil"]),
    ])
    pack = project / "Oil.pack"
    original = pack.read_text()
    pack.write_text(original.replace("lib-A", 'lib"A'))
    run(project, "graph-locked", error="invalid package name")
    pack.write_text(original.replace("a/helper.oil", 'a/help"er.oil'))
    run(project, "graph-locked", error="invalid source path")


def imports(project):
    directory = project / "src"
    directory.mkdir()
    main = directory / "main.oil"
    leaf = directory / "_leaf2.oil"
    pack = project / "Oil.pack"
    lock = project / "Oil.lock"
    header = b"// use hidden;\r\nuse // keep\r\n _leaf2 // edge\n ; use _leaf2;"
    masked = b"// use hidden;\r\n    // keep\r\n        // edge\n              "
    body = b'fn main()->unit needs{stdout}{print("use hidden;");print(answer())}'
    main.write_bytes(header + body)
    leaf.write_bytes(b"fn answer()->u64{later()} fn later()->u64{42}// end")
    expected = leaf.read_bytes() + b"\n" + masked + body
    names = ["src/main.oil", "src/_leaf2.oil"]
    order = names[::-1]
    for index, paths in enumerate([names, order]):
        pack.write_text("root a\npackage a\n" + "".join(f"source {p}\n" for p in paths))
        assert run(project, "list").splitlines() == [p.encode() for p in order]
        assert run(project, "bundle") == expected
        entries = run(project, "lock")
        assert entries == b"".join(
            f"{sha256((project / p).read_bytes()).hexdigest()}  {p}\n".encode()
            for p in ["Oil.pack", *order]
        )
        lock.write_bytes(entries)
        bundle = run(project, "locked")
        assert bundle == expected
        snapshot(project, order)
        inventory(project, [("a", [])], [(order[0], "a", []), (order[1], "a", [order[0]])])
        image = project / f"direct-{index}"
        subprocess.run([*COMPILER, "build", *paths, "-o", image], cwd=project, check=True, timeout=20)
        piped = subprocess.check_output(COMPILER, input=bundle, cwd=project, timeout=20)
        assert piped == image.read_bytes() == (project / "direct-0").read_bytes()
        assert subprocess.check_output([*COMMAND[:-1], image], timeout=20) == b"use hidden;\n42\n"

    main.write_bytes(header.replace(b"// keep", b"// edit") + body)
    run(project, "locked", error="Oil.lock mismatch: src/main.oil")
    # A present file is still excluded until listed, even with a matching
    # basename elsewhere in the manifest.
    (directory / "hidden.oil").write_text("fn hidden()->unit{}")
    (project / "hidden.oil").write_text("fn other()->unit{}")
    pack.write_text(pack.read_text() + "source hidden.oil\n")
    main.write_bytes(b"use hidden;" + body)
    for command in ["bundle", "list", "lock", "locked", "snapshot", "snapshot-locked", "graph-locked"]:
        run(project, command, error="unlisted import: src/hidden.oil")
    for invalid in [b"use ../hidden;", b"use 3;", b"use hidden", b'use "hidden";', b"use;"]:
        main.write_bytes(invalid)
        run(project, "bundle", error="expected use name; in src/main.oil")
    main.write_bytes(b"use main;")
    run(project, "bundle", error="import cycle: src/main.oil -> src/main.oil")
    main.write_bytes(b"use _leaf2;")
    leaf.write_bytes(b"use main;")
    run(project, "bundle", error="import cycle: src/_leaf2.oil -> src/main.oil -> src/_leaf2.oil")
    run(project, "graph-locked", error="import cycle:")
    leaf.unlink()
    run(project, "bundle", error="missing file: src/_leaf2.oil")


def records(project):
    # All three sources contribute declarations, two also define functions.
    # Leading imports get masked, while semicolons in comments, a function
    # named record and a string containing a declaration are ordinary text.
    paths = ["base.oil", "point.oil", "main.oil"]
    (project / "Oil.pack").write_text(
        "root demo\npackage demo\nsource main.oil\nsource point.oil\nsource base.oil\n"
    )
    base = b"record Light(on:bool); // no LF"
    point = (b"\r\n/// Position\r\nrecord // ; fn fake()\r\n"
             b"Point(x:u64,y:u64[0..=10],on:bool,); // ; inline\r\n")
    shift = (b"/// Shift horizontally\r\n"
             b"fn shift(p:Point)->Point{Point(wrap_add(p.x,1),p.y,p.on)}\n"
             b'fn record()->bytes{"record Fake(field:bool);"} // end')
    more = b"\nrecord Steps(n:u64);record Options(on:bool);\n"
    test = (b"fn test_records()->bool{let start:Point=Point(1,4,Light(true).on);"
            b"let last=fold i in range(Steps(2).n) with state=start{shift(state)};"
            b"last.x==3 && Options(last.on).on && len(record())>0}\n"
            b"fn main()->unit needs{stdout}{print(if test_records(){1}else{0})}")
    (project / paths[0]).write_bytes(base)
    (project / paths[1]).write_bytes(b"use base;" + point + shift)
    (project / paths[2]).write_bytes(b"use point;" + more + test)
    assert run(project, "list").splitlines() == [p.encode() for p in paths]
    expected = b"\n".join([base, b" " * 9 + point, b" " * 10 + more, shift, test])
    assert run(project, "bundle") == expected
    entries = run(project, "lock")
    assert entries == b"".join(
        f"{sha256((project / p).read_bytes()).hexdigest()}  {p}\n".encode()
        for p in ["Oil.pack", *paths]
    )
    (project / "Oil.lock").write_bytes(entries)
    assert run(project, "locked") == expected
    if reference := os.environ.get("OIL_REFERENCE"):
        def report(command, source, data):
            output = subprocess.check_output(
                [reference, command, source, "--json"], input=data, cwd=project, timeout=20
            )
            return json.loads(output)

        direct = report("check", "main.oil", None)
        piped = report("check", "-", expected)
        assert direct["records"] == piped["records"]
        assert [d["hash"] for d in direct["definitions"]] == [d["hash"] for d in piped["definitions"]]
        assert report("test", "-", expected)["passed"] == 1
    if seed := os.environ.get("OIL_SEED"):
        target = COMPILER[-1].name.removeprefix("oil-")
        (project / "bundle.oil").write_bytes(expected)
        for source in ("main", "bundle"):
            subprocess.run(
                [seed, "build", f"{source}.oil", "-o", source, "--target", target],
                cwd=project, check=True, timeout=20,
            )
        assert (project / "main").read_bytes() == (project / "bundle").read_bytes()
        assert subprocess.check_output([*COMMAND[:-1], project / "bundle"], timeout=20) == b"1\n"
    (project / "base.oil").write_bytes(base.replace(b"Light", b"Other"))
    run(project, "locked", error="Oil.lock mismatch: base.oil")

    # No movement is needed in a single file. Its byte offsets stay intact.
    (project / "Oil.pack").write_text("root a\npackage a\nsource main.oil\n")
    for data in (point + shift, b"recording();fn main()->unit{}", b"record Unfinished( // ;"):
        (project / "main.oil").write_bytes(data)
        assert run(project, "bundle") == data


def enums(project):
    paths = ["unused.oil", "types.oil", "main.oil", "empty.oil"]
    (project / "Oil.pack").write_text(
        "root a\npackage a\nsource unused.oil\nsource main.oil\nsource types.oil\nsource empty.oil\n"
    )
    earlier = b'fn enum_text()->bytes{"enum Fake { }"} // no LF'
    types = (b"// } enum Fake\r\nenum State { On(bool), // }\r\n Level(u64), }\r\n"
             b"record Config(limit:u64);enum Other{Ok(bool)} // ; }\r\n")
    helper = (b"/// State predicate\r\nfn active(s:State)->bool{match s{"
              b"State.On(value){value} State.Level(n){n>=Config(2).limit}}}")
    final = b"enum Last{Done(u64)}"
    main = b"fn main()->unit needs{stdout}{print(if active(State.Level(3)){1}else{0})}"
    original = [earlier, types + helper, b"use types;" + final + main, b""]
    for path, contents in zip(paths, original):
        (project / path).write_bytes(contents)
    expected = b"\n".join([types, b" " * 10 + final, earlier, helper, main, b""])
    (project / "Oil.lock").write_bytes(run(project, "lock"))
    snapshot(project, paths)
    assert run(project, "bundle") == run(project, "locked") == expected
    image = project / "direct"
    subprocess.run([*COMPILER, "build", *paths, "-o", image], cwd=project, check=True, timeout=20)
    assert subprocess.check_output(COMPILER, input=expected, timeout=20) == image.read_bytes()
    assert subprocess.check_output([*COMMAND[:-1], image], timeout=20) == b"1\n"


def private_functions(project):
    manifest = project / "Oil.pack"
    lock = project / "Oil.lock"
    main = project / "main.oil"
    lib = project / "lib.oil"
    single = "root a\npackage a\nsource main.oil\n"
    manifest.write_text(single + "source lib.oil\n")
    public = (b'// private fn fake() "\r\n'
              b'fn private(private:u64)->u64{private}\n'
              b'fn private_fn()->bytes{"\\"private fn fake() // \\\\"}')
    body = b'fn main()->unit needs{stdout}{print(private(1))}'
    lib.write_bytes(public)
    main.write_bytes(b"use lib;" + body)
    lock.write_bytes(run(project, "lock"))
    expected = public + b"\n        " + body
    assert run(project, "bundle") == run(project, "locked") == expected
    # The packager leaves syntax checking to the compiler. Neither a
    # partial word nor a longer identifier is a declaration marker.
    lib.write_bytes(b"notprivate fn x() private fn2 private_fn()")
    assert run(project, "bundle").startswith(lib.read_bytes())

    helper = b"private fn helper()->u64{2}"
    lib.write_bytes(public + b"private// comment with a quote \"\r\n\tfn helper()->u64{1}")
    run(project, "locked", error="Oil.lock mismatch: lib.oil")
    lock.write_bytes(run(project, "lock"))
    for command in ("bundle", "locked"):
        run(project, command, error="lib.oil: cannot bundle multiple files with private fn")
    # Identically named helpers remain separate in file-mode inputs.
    main.write_bytes(b"use lib;" + helper + body)
    paths = ["lib.oil", "main.oil"]
    assert run(project, "list") == b"lib.oil\nmain.oil\n"
    lock.write_bytes(run(project, "lock"))
    snapshot(project, paths)
    inventory(project, [("a", [])], [("lib.oil", "a", []), ("main.oil", "a", ["lib.oil"])])
    lib.write_bytes(public)
    run(project, "bundle", error="main.oil")

    # Without a second file, the same declaration can pass through intact.
    manifest.write_text(single)
    main.write_bytes(helper + public + body)
    lock.write_bytes(run(project, "lock"))
    assert run(project, "bundle") == run(project, "locked") == main.read_bytes()


def diagnostics(project):
    pack = project / "Oil.pack"
    run(project, error="usage")
    run(project, "build", error="usage")
    run(project, "list", ".", ".", error="usage")
    run(project, "list", ".", "--manifest-digest", error="usage")
    run(project, "snapshot", "--manifest-digest", error="usage")
    run(project, "snapshot-locked", ".", "--unknown", error="usage")
    run(project, "graph-locked", ".", "--manifest-digest", error="usage")
    help_text = run(project, "--help")
    assert b"bundle" in help_text and b"graph-locked" in help_text
    run(project, "bundle", error="missing file: Oil.pack")
    first = "root a\npackage a\n"
    single = first + "source a.oil\n"
    for raw, error in [
        ("", "missing root"),
        (first, "no sources for package: a"),
        (single + "root b", "duplicate root"),
        (single + "package a", "duplicate package: a"),
        (single + "source a.oil", "duplicate source: a.oil"),
        (single + "package b", "unreachable package: b"),
        (first + "dep b\ndep b", "duplicate dependency: b"),
        (first + "dep b", "Oil.pack:3: unknown package: b"),
        (first + "dep a", "cycle: a -> a"),
        (first + "dep b\npackage b\ndep c\npackage c\ndep a", "cycle: a -> b -> c -> a"),
        (first + "source", "expected one argument"),
        (first + "source a.oil b.oil", "expected one argument"),
        (first + "command echo", "unknown directive"),
        (first + "dep \x00", "invalid byte"),
        ("root\ra\npackage a\nsource a.oil", "expected LF after CR"),
        (single + "# ignored\rtext\n", "expected LF after CR"),
        (single + "\r", "expected LF after CR"),
        (first + "dep b/c", "invalid package name"),
        ("root missing", "unknown package: missing"),
        ("source a.oil", "expected package"),
        ("#" * 131073, "file too large: Oil.pack"),
    ]:
        pack.write_text(raw)
        run(project, "bundle", error=error)
    for path in (
        "/a.oil", "../a.oil", "src/../a.oil", "./a.oil", "src//a.oil", "a.oil/",
        "x", ".oil", "-a.oil", "a\\b.oil", "$(touch).oil", "x;a.oil", "a" * 252 + ".oil",
    ):
        pack.write_text(first + "source " + path)
        run(project, "list", error="invalid source path")
    source = project / "a.oil"
    pack.write_text(single)
    source.write_bytes(b"a\0b")
    run(project, "bundle", error="NUL byte in source")
    run(project, "snapshot", error="NUL byte in source")
    source.write_bytes(b"")
    assert run(project, "bundle") == b""
    source.write_bytes(b"a" * (3145728 + 1))
    run(project, "bundle", error="file too large: a.oil")
    source.write_bytes(b"// first")
    pack.write_text(single + "source missing.oil")
    for cmd in ["list", "lock", "bundle"]:
        run(project, cmd, error="missing file: missing.oil")
    source.unlink()
    pack.write_text(single)
    os.mkfifo(source)
    run(project, "bundle", error="expected regular file: a.oil")
    source.unlink()
    source.symlink_to(pack)
    run(project, "bundle", error="symlink in path: a.oil")
    (project / "lib").symlink_to(project.parent)
    pack.write_text(first + "source lib/x.oil")
    run(project, "bundle", error="symlink in path: lib/x.oil")
    pack.unlink()
    pack.symlink_to(source)
    run(project, "bundle", error="symlink in path: Oil.pack")


def locks(project):
    def rejected(error):
        for command in ("locked", "snapshot-locked", "graph-locked"):
            run(project, command, error=error)
        run(project, "snapshot-locked", ".", "--manifest-digest", error=error)

    manifest = project / "Oil.pack"
    lock = project / "Oil.lock"
    source = project / "a.oil"
    manifest.write_text("root a\npackage a\nsource a.oil\n")
    source.write_text("// fixture")
    rejected("missing file: Oil.lock")
    lock.symlink_to(source)
    rejected("symlink in path: Oil.lock")
    lock.unlink()
    entries = run(project, "lock")
    lock.write_bytes(entries + b"\n")
    rejected("unexpected data")
    lock.write_bytes(entries[:-1])
    rejected("Oil.lock mismatch: a.oil")
    lock.write_bytes(entries)
    source.write_text("// changed")
    rejected("Oil.lock mismatch: a.oil")
    manifest.write_text(manifest.read_text() + "# edited")
    rejected("Oil.lock mismatch: Oil.pack")
    digest = sha256(manifest.read_bytes()).hexdigest().encode()
    assert run(project, "snapshot", ".", "--manifest-digest") == (
        digest + b"  Oil.pack\na.oil\0// changed\0\0"
    )
    lock.write_bytes(run(project, "lock"))
    assert run(project, "locked") == source.read_bytes()


def limits(project):
    manifest = project / "Oil.pack"
    # Deepest supported stack. The last node has no dependencies.
    lines = ["root p0"]
    for i in range(256):
        lines.extend([f"package p{i}", f"source {i}.oil"])
        if i != 255:
            lines.append(f"dep p{i + 1}")
        (project / f"{i}.oil").write_text(f"// {i}")
    manifest.write_text("\n".join(lines))
    assert run(project, "list").splitlines() == [
        f"{i}.oil".encode() for i in reversed(range(256))
    ]
    (project / "Oil.lock").write_bytes(run(project, "lock"))
    inventory(
        project,
        [(f"p{i}", [] if i == 255 else [f"p{i + 1}"]) for i in reversed(range(256))],
        [(f"{i}.oil", f"p{i}", []) for i in reversed(range(256))],
    )
    manifest.write_text("\n".join([*lines, "dep extra"]))
    run(project, "list", error="package limit")
    manifest.write_text("root a\npackage a\nsource 0.oil\nsource 1.oil\n")
    (project / "0.oil").write_bytes(b"a" * 3145728)
    (project / "1.oil").write_bytes(b"b" * 1048575)
    assert run(project, "bundle") == b"a" * 3145728 + b"\n" + b"b" * 1048575
    assert run(project, "snapshot") == b"0.oil\0" + b"a" * 3145728 + b"\0" + b"1.oil\0" + b"b" * 1048575 + b"\0\0"
    (project / "1.oil").write_bytes(b"b" * 1048576)
    run(project, "bundle", error="combined source exceeds 4 MiB")
    run(project, "list", error="combined source exceeds 4 MiB")

    # A record moved before an earlier function needs one extra separator.
    prefix = b"record Value(n:u64);"
    (project / "1.oil").write_bytes(prefix + b"b" * (1048574 - len(prefix)))
    assert len(run(project, "bundle")) == 4194304
    with (project / "1.oil").open("ab") as file:
        file.write(b"b")
    run(project, "list", error="combined source exceeds 4 MiB")
    run(project, "bundle", error="combined source exceeds 4 MiB")
    run(project, "graph-locked", error="combined source exceeds 4 MiB")

    # An import chain can be deeper than the package stack. Check all
    # 1024 descriptors, including the last digest and stack slot.
    paths = [f"part{i}.oil" for i in range(1024)]
    manifest.write_text("root a\npackage a\n" + "".join(f"source {p}\n" for p in paths))
    for i, path in enumerate(paths):
        (project / path).write_text(f"use part{i + 1};" if i < 1023 else "// leaf")
    expected = b"".join(
        f"{sha256((project / p).read_bytes()).hexdigest()}  {p}\n".encode()
        for p in ["Oil.pack", *reversed(paths)]
    )
    assert run(project, "lock") == expected
    (project / "Oil.lock").write_bytes(expected)
    snapshot(project, paths[::-1])
    inventory(
        project,
        [("a", [])],
        [(paths[i], "a", paths[i + 1:i + 2]) for i in reversed(range(1024))],
    )
    assert run(project, "locked").splitlines() == [b"// leaf"] + [
        b" " * len(f"use part{i};") for i in range(1023, 0, -1)
    ]


with tempfile.TemporaryDirectory(prefix="opack test ") as tmp:
    for test in [graph, module_edges, imports, records, enums, private_functions, diagnostics, locks, limits]:
        directory = Path(tmp) / test.__name__
        directory.mkdir()
        test(directory)
