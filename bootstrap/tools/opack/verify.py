"""Independent oracles for graph order, lock bytes, path checks and errors."""

from hashlib import sha256
from pathlib import Path
from random import Random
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
    for command in ["bundle", "list", "lock", "locked"]:
        run(project, command, error="unlisted import: src/hidden.oil")
    for invalid in [b"use ../hidden;", b"use 3;", b"use hidden", b'use "hidden";', b"use;"]:
        main.write_bytes(invalid)
        run(project, "bundle", error="expected use name; in src/main.oil")
    main.write_bytes(b"use main;")
    run(project, "bundle", error="import cycle: src/main.oil -> src/main.oil")
    main.write_bytes(b"use _leaf2;")
    leaf.write_bytes(b"use main;")
    run(project, "bundle", error="import cycle: src/_leaf2.oil -> src/main.oil -> src/_leaf2.oil")
    leaf.unlink()
    run(project, "bundle", error="missing file: src/_leaf2.oil")


def diagnostics(project):
    pack = project / "Oil.pack"
    run(project, error="usage")
    run(project, "build", error="usage")
    run(project, "list", ".", ".", error="usage")
    assert b"bundle" in run(project, "--help")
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
    manifest = project / "Oil.pack"
    lock = project / "Oil.lock"
    source = project / "a.oil"
    manifest.write_text("root a\npackage a\nsource a.oil\n")
    source.write_text("// fixture")
    run(project, "locked", error="missing file: Oil.lock")
    lock.symlink_to(source)
    run(project, "locked", error="symlink in path: Oil.lock")
    lock.unlink()
    entries = run(project, "lock")
    lock.write_bytes(entries + b"\n")
    run(project, "locked", error="unexpected data")
    lock.write_bytes(entries[:-1])
    run(project, "locked", error="Oil.lock mismatch: a.oil")
    lock.write_bytes(entries)
    source.write_text("// changed")
    run(project, "locked", error="Oil.lock mismatch: a.oil")
    manifest.write_text(manifest.read_text() + "# edited")
    run(project, "locked", error="Oil.lock mismatch: Oil.pack")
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
    manifest.write_text("\n".join([*lines, "dep extra"]))
    run(project, "list", error="package limit")
    manifest.write_text("root a\npackage a\nsource 0.oil\nsource 1.oil\n")
    (project / "0.oil").write_bytes(b"a" * 3145728)
    (project / "1.oil").write_bytes(b"b" * 1048575)
    assert run(project, "bundle") == b"a" * 3145728 + b"\n" + b"b" * 1048575
    (project / "1.oil").write_bytes(b"b" * 1048576)
    run(project, "bundle", error="combined source exceeds 4 MiB")
    run(project, "list", error="combined source exceeds 4 MiB")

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
    assert run(project, "locked").splitlines() == [b"// leaf"] + [
        b" " * len(f"use part{i};") for i in range(1023, 0, -1)
    ]


with tempfile.TemporaryDirectory(prefix="opack test ") as tmp:
    for test in [graph, imports, diagnostics, locks, limits]:
        directory = Path(tmp) / test.__name__
        directory.mkdir()
        test(directory)
