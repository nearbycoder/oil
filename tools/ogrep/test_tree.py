"""Differential tests for tree.h against single-threaded ripgrep."""

import os
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def repositories(check, root):
    """Exercise every ignore layer, including sibling restoration after a nested repo."""
    nested = root / "a/b/c"
    for folder in [nested, nested / "inner", nested / "sibling"]:
        folder.mkdir(parents=True, exist_ok=True)
        for name in ["a.rs", "x.c", "z.md", "obj.o", "drop.log", "keep", "hide"]:
            (folder / name).write_text("match\n")
    (root / ".git/info").mkdir(parents=True)
    (root / ".git/info/exclude").write_text("*.md\n")
    (root / ".gitignore").write_text("/a/b/c/x.c\n*.rs\n")
    (root / ".ignore").write_text("*.o\n")
    (root / ".rgignore").write_text("drop.log\n")
    (root / "a/.gitignore").write_text("!*.rs\n")
    (root / "a/b/.gitignore").write_text("c/hide\n")
    (nested / ".gitignore").write_text("sibling/x.c\n")
    (nested / ".ignore").write_text("!drop.log\n")
    options = ["files", "sort=path"]
    for cwd, operand in [
        (root, "a/b/c"),
        (root, nested),
        (root, "./a/b/c/"),
        (nested.parent, "c"),
        (nested, "."),
        (nested, "../c"),
    ]:
        check(options, operand, cwd=cwd, exact=True)
        check([*options, "no-ignore-parent"], operand, cwd=cwd, exact=True)
    check(options, cwd=nested, exact=True)
    check([*options, "glob=a/b/c/*"], nested, cwd=root, exact=True)
    check(["regexp=match", "sort=path"], nested, cwd=root, exact=True)

    for marker in [".git", ".jj"]:
        repo = nested / "inner" / marker
        repo.mkdir()
        if marker == ".git":
            (repo / "info").mkdir()
            (repo / "info/exclude").write_text("keep\n")
        for extra in [
            [], ["no-ignore-parent"], ["no-ignore-dot"], ["no-ignore-exclude"],
            ["no-ignore-vcs"], ["no-require-git"], ["no-ignore"], ["sortr=path"],
        ]:
            check([*options, *extra], "a/b/c", cwd=root, exact=True)
        repo.rename(repo.with_name(".old-" + marker[1:]))
    check(options, "a/b/c/inner", "a/b/c/sibling", cwd=root, exact=True)
    check(options, "a/b/c", "a/b", cwd=root, exact=True)


def global_rules(check, home):
    root = home / "worktree"
    repo = root / "project"
    common = root / "shared"
    admin = common / "worktrees/project"
    admin.mkdir(parents=True)
    (common / "info").mkdir()
    (common / "info/exclude").write_text("/local\n")
    repo.mkdir()
    (repo / ".git").write_text(f"gitdir: {admin}\n")
    (repo / ".gitignore").write_text("!keep.rs\n")
    for name in ["a.rs", "keep.rs", "local", "yes", "test.o", "Mixed.C"]:
        (repo / name).touch()
    (root / "rules").write_text("*.o\n!local\n*.c\n")
    (root / "undo").write_text("!test.o\n")
    config = home / ".config/git"
    config.mkdir(parents=True)
    (config / "ignore").write_text("*.rs\n")
    options = ["files", "sort=path"]
    for shared in ["../..", str(common)]:
        (admin / "commondir").write_text(shared + "\n")
        for extra in [
            [], ["no-ignore-exclude"], ["no-ignore-global"], ["no-ignore-vcs"],
            ["no-ignore"], ["no-ignore-global", "ignore-global"],
            ["no-ignore-parent"], ["ignore-file=rules"], ["ignore-file-case-insensitive"],
        ]:
            check([*options, *extra], "project", cwd=root, exact=True)
    for extra in [
        ["ignore-file=rules", "ignore-file=undo"],
        ["ignore-file=undo", "ignore-file=rules"],
        ["no-ignore-files", "ignore-file=rules"],
        ["ignore-file=rules", "no-ignore-files", "ignore-files"],
        ["ignore-file-case-insensitive", "ignore-file=rules"],
        ["no-ignore", "ignore-file=rules"],
    ]:
        check([*options, *extra], "project", cwd=root, exact=True)
    (home / "patterns").write_text("yes\n")
    (config / "config").write_text(f"[core]\nexcludesFile = {home}/patterns\n")
    check(options, "project", cwd=root, exact=True)
    for val in ["rules", "~/patterns", '"~/patterns"', str(root / "rules")]:
        (home / ".gitconfig").write_text(f"[core]\n  excludesFile = {val}\n")
        check(options, "project", cwd=root, exact=True)
        check([*options, "no-ignore-global"], "project", cwd=root, exact=True)
    # Ignore files and worktree pointers must never block traversal on a FIFO.
    (repo / ".git").unlink()
    os.mkfifo(repo / ".git")
    os.mkfifo(repo / ".ignore")
    outcome = subprocess.run(
        [home / "tree", "files", "sort=path", "--", repo], timeout=5, capture_output=True
    )
    assert outcome.returncode == 0 and b"test.o" in outcome.stdout, outcome


def glob_rules(check, root):
    root.mkdir()
    for name in [
        "a", "A.RS", "a.rs", "!a", "#x", "[", "[ab", "ab", "abc", "a}", "]",
        ".hidden.rs", "x/y/ABC", "x/y/b.bl", "x/y/z/a", "aax/a", "aax/b", "aax/x/b",
        "a,b", "a.b", "a~", "1", "2", "-", "space ", "a\\", "star*",
    ]:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("match\n")
    options = ["files", "sort=path"]
    for glob in [
        "[", "[ab", "{ab", "a}", "}", "\\", "a\\", "[]", "[]a]", "[-a]", "[a-]",
        "[!]]", "[^a]", "[][a]", "[ab]", "[a-z]", "*", "**", "***", "**/**", "**/",
        "*/a", "**/a", "x**/a", "a**b", "aa**b", "**x/b", "x/**", "x/**/a",
        "x/***/a", "aax/**b", "aax/**/b", "aax/*/b", "aax/**/", "a{,b}", "a{b,}",
        "a{b,{b,c}}", "a{}", "{x/y/**,a}", "{a,b}", "a,b", "a{b}", "a{b",
        "*.rs", "x/", "/a", "**/.hidden.rs", "", "#x", "!!a", r"\!a", r"star\*",
    ]:
        check([*options, "glob=" + glob], ".", cwd=root, exact=True)
    for flags in [
        ["glob=*.rs", "glob-case-insensitive"],
        ["glob-case-insensitive", "glob=*.rs", "no-glob-case-insensitive"],
        ["iglob=*.rs", "no-glob-case-insensitive"],
        ["glob=*.rs", "glob=!a.rs", "glob-case-insensitive"],
        ["type=rust"], ["type=rust", "glob=!A.RS"], ["type-not=rust", "glob=*.rs"],
    ]:
        check([*options, *flags], ".", cwd=root, exact=True)
    # Ripgrep 16 introduced --glob-not and POSIX classes in globs.
    if b"--glob-not" in subprocess.check_output(["rg", "--no-config", "--help"]):
        check([*options, "glob=[[:alpha:]]"], ".", cwd=root, exact=True)
        for glob in ["!a", "*.rs", "!*.rs", "#x", "", "!", "*"]:
            check([*options, "glob-not=" + glob], ".", cwd=root, exact=True)
    for rule in [
        "[", "[ab", "{ab", "[]", "[z-a]", r"\!a", r"\#x", "space\\ ", r"star\*", "a\\",
        "[[[", "[[ab", "[" * 200, "[[[*a", "[[[]", "[][[",
    ]:
        (root / ".ignore").write_text(f"abc\n{rule}\na.rs\n")
        check(options, ".", cwd=root, exact=True)
    # A malformed line from an untrusted checkout must not require a scan
    # of its remaining bytes for each '[' or discard the following rule.
    (root / ".ignore").write_text("[" * 200_000 + "\nabc\n")
    result = subprocess.run(
        [root.parent / "tree", "files", "no-ignore-messages", "--", "."],
        cwd=root, capture_output=True, timeout=5,
    )
    assert result.returncode == 0 and b"./abc" not in result.stdout.splitlines(), result


def literal_rules(check, root):
    (root / "dir").mkdir(parents=True)
    for name in [
        "a+b(c)", "x.tar.gz", "tar.gz", "a]", "a^", "a$", "a.b", "Dockerfile", "body.rs",
        "dir/a+b(c)", "dir/run.RS", "dir/README", "dir/value\n.rs", "dir/raw\udcff.rs",
    ]:
        (root / name).touch()
    options = ["files", "sort=path"]
    for glob in [
        "a+b(c)", "*b(c)", "*.tar.gz", "*tar.gz", "*]", "a^", "*$", "a.b",
        "Dockerfile", "*.rs", "dir/*.rs", "*.RS", "a?b", "*", "!*",
    ]:
        check([*options, "glob=" + glob], ".", cwd=root, exact=True)
    for flags in [
        ["glob=*.rs", "glob=!body.*"], ["glob=!*.rs", "glob=body.?s"],
        ["type-add=archive:*.tar.gz", "type=archive"],
        ["type-add=meta:a+b(c)", "type=meta"], ["type=rust"], ["type=docker"],
    ]:
        check([*options, *flags], ".", cwd=root, exact=True)
    (root / ".ignore").write_text("*.rs\n!body.?s\na+b(c)\n!dir/a+b(c)\n*.tar.gz\n")
    check(options, ".", cwd=root, exact=True)
    check([*options, "ignore-file-case-insensitive"], ".", cwd=root, exact=True)


def physical_walk(check, root):
    # Exercise growing name buffers, stack unwinding, bytewise path order
    # and nonregular entries which must never be opened as search inputs.
    root.mkdir()
    for i in range(320):
        suffix = ["rs", "o", "md", "py"][i % 4]
        (root / f"{i:03}-{'x' * (i % 201)}.{suffix}").write_text("hit\n")
    (root / ".ignore").write_text("*.o\n")
    (root / "child").mkdir()
    (root / "child/.ignore").write_text("!*.o\n")
    (root / "child/out.o").write_text("hit\n")
    (root / "child/link").symlink_to("out.o")
    (root / "directory-link").symlink_to("child")
    (root / "dangling").symlink_to("missing")
    os.mkfifo(root / "fifo")
    deep = root
    for i in range(96):
        deep = deep / f"level-{i}"
        deep.mkdir()
        (deep / f"front-{i}.rs").write_text("hit\n")
    for options in [
        ["files"], ["files", "glob=*.rs"], ["files", "type=rust"],
        ["files", "no-ignore"], ["files", "max-depth=48"], ["files", "hidden"],
        ["files", "max-filesize=3", "type=rust"],
        ["files", "max-filesize=4", "type=rust"],
        ["files", "max-filesize=0", "glob=*.rs"],
        ["regexp=hit", "count"], ["regexp=hit", "line-number", "type=rust"],
        ["regexp=hit", "quiet"], ["regexp=absent", "quiet"],
    ]:
        check([*options, "sort=path"], ".", cwd=root, exact=True)
    check(["files", "sortr=path"], ".", cwd=root, exact=True)
    check(["files", "sort=modified", "type=rust", "max-filesize=4"], ".", cwd=root, exact=True)
    check(["files", "sort=path"], "directory-link", cwd=root, exact=True)
    check(["files", "sort=path"], "child///", cwd=root, exact=True)


def grouped_rules(check, root):
    # Names ending in 'a' and '!' collide in the last-byte prefilter.
    # Groups can span ignore scopes, with regular globs between them.
    for folder in [root, root / "child", root / "sibling"]:
        folder.mkdir()
        for name in ["meta", "met!", "test.rs", "test.py", "a.c", "README", "readme", "val"]:
            (folder / name).touch()
    options = ["files", "sort=path"]
    for count in [1, 15, 16, 17, 32, 49]:
        unmatched = [f"file{i}.x" for i in range(count)]
        rules = ["met!", "*.rs", "[av]*", *unmatched, "test.??", "!*.rs", "README*"]
        (root / ".ignore").write_text("\n".join(rules) + "\n")
        child = ["!met!", "meta", "!val", *unmatched, "test.rs"]
        (root / "child/.ignore").write_text("\n".join(child) + "\n")
        check(options, ".", cwd=root, exact=True)
        check([*options, "ignore-file-case-insensitive"], ".", cwd=root, exact=True)
        globs = ["*", "!*.rs", *unmatched, "test.?s", "!met!", "!R*"]
        check([*options, *["glob=" + s for s in globs]], ".", cwd=root, exact=True)


def displays(check, root):
    (root / "dir/x").mkdir(parents=True)
    for name in ["dir/x/y", "dir/a", "dir/b", "a", "-"]:
        (root / name).write_text("match\n")
    for flags in [
        ["files"], ["files", "null"], ["regexp=match"], ["regexp=match", "with-filename"],
        ["regexp=match", "files-with-matches"], ["regexp=match", "count"],
    ]:
        check(["sort=path", *flags], cwd=root, exact=True)
    for path in ["", "dir/", "dir//", "dir/.", ".", "./", "-", "./-"]:
        check(["files", "sort=path"], path, cwd=root, exact=True)
    for separator in ["!", "", r"\0", r"\t", r"\x1e", r"\\", "é", "ab", r"\z"]:
        for flags in [["files", "null"], ["regexp=match", "line-number"]]:
            check(["sort=path", *flags, "path-separator=" + separator], "dir", cwd=root, exact=True)
    for flags in [["heading"], ["count"], ["files-with-matches"], ["null"]]:
        check(["regexp=match", "sort=path", "path-separator=!", *flags], "dir", cwd=root, exact=True)
    check(["files", "sort=path", "path-separator=!", "path-separator="], "dir", cwd=root, exact=True)


def device_boundaries(check, root):
    root.mkdir()
    (root / "local").touch()
    memory = Path("/dev/shm")
    if not os.access(memory, os.W_OK | os.X_OK) or root.stat().st_dev == memory.stat().st_dev:
        return
    with tempfile.TemporaryDirectory(dir=memory) as temp:
        other = Path(temp)
        (other / "external").touch()
        (root / "ext-file").symlink_to(other / "external")
        (root / "ext-dir").symlink_to(other)
        for flags in [
            ["follow"], ["one-file-system"], ["follow", "one-file-system"],
            ["one-file-system", "follow", "no-one-file-system"],
        ]:
            for paths in [["."], [".", other], [".", "ext-dir"], ["ext-file"], ["ext-dir"]]:
                check(["files", "sort=path", *flags], *paths, cwd=root, exact=True)


def custom_types(check, root):
    root.mkdir()
    for name in [
        "a.rs", "b.py", "x.c", "dir/q.oil", ".hidden.rs", "z.b", "a.b.c",
        "!x", "a.xxx", "foo/new.rs", "c;*.log", "a=2", "unknown",
    ]:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("match\n")
    for options in [
        ["type=rust"], ["type=rust", "type-not=rust"], ["type-not=rust", "type=rust"],
        ["type-not=rust", "type=c"], ["type-not=rust", "type=all"],
        ["type-add=custom:foo/*.rs", "type=custom"], ["type-add=custom:!x", "type=custom"],
        ["type-add=custom:!*.rs", "type=custom"],
        ["type-add=custom:*.rs", "type=custom", "type-clear=custom"],
        ["type=custom", "type-add=custom:*.rs"], ["type-clear=nonexistent"],
        ["type-clear=all"], ["type-clear=rust", "type=rust"],
        ["type=rust", "type-clear=rust", "type-add=rust:*.c"],
        ["type-add=all:*.b", "type=all"], ["type-add=:*.b"], ["type-add=é:*.b", "type=é"],
        ["type-add=abc:*.b:*.c"], ["type-add=abc:"], ["type-add=net:["],
        ["type-add=net:[", "type=net"], ["type-add=net:include:rust,c", "type=net"],
        ["type-add=net:include:rust,c", "type-clear=rust", "type=net"],
        ["type-add=net:include:missing"], ["type-add=rust:include:rust", "type=rust"],
        ["type-add=tree:*.rs", "type-add=tree:*.c", "type-not=rust", "type=tree"],
        ["type-add=net:*.oil", "type-not=all"], ["type-add=abc:*.c;*.log", "type=abc"],
        ["type-add=abc:*=2", "type=abc"], ["type-add=bad-name:*.oil"], ["type-add=bad_name:*"],
        ["type-add=net:include:rust,"], ["type-add=net:include:all"],
    ]:
        check(["files", "sort=path", *options], ".", cwd=root, exact=True)
    # types.h records the 16.0.0 catalog. Other releases add/remove builtins.
    if b"ripgrep 16.0.0 " in subprocess.check_output(["rg", "--version"]):
        for flags in [
            [], ["type-clear=rust"], ["type-add=rust:*.oil"], ["type=rust"],
            ["type-add=net:include:rust,py", "type-add=net:*.rs", "type-clear=py"],
            ["type-add=123:*.c", "type-add=123:*.b", "type-add=123:*.c"],
            ["type-add=é:*.油"], ["type-add=net:[", "type-clear=net"],
        ]:
            check(["type-list", *flags], cwd=root, exact=True)


def sorted_paths(check, root):
    # Deliberately interleave files in separate directories within one second.
    # Directory enumeration must not determine the global timestamp order.
    names = ["k/y", "b/z", "a", "a+", "k/x", "m", "b/x", "b/y", "k/z", "z"]
    for i, name in enumerate(names):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("match\n")
        os.utime(path, ns=(1_600_000_000 - i, 100_000_000 + i))
    for order in [
        "sort=path", "sortr=path", "sort=modified", "sortr=modified",
        "sort=accessed", "sortr=accessed", "sort-files",
    ]:
        for operands in [
            ["."], ["z", "a", "m"], ["k", "b", "z", "a"], ["b", "b/y", "k"],
            ["a", "m", "z", "-", "missing"], ["k", "k"], ["k", "./k"],
        ]:
            check(["files", order], *operands, cwd=root, exact=True)
    for flags in [
        ["sort=created", "sort=path"], ["sort-files", "sortr=modified"],
        ["sort=modified", "no-sort-files"], ["sortr=path", "sort-files"],
        ["sort=none", "sort=modified"], ["sort=invalid"], ["sort=access"],
        ["sort=name"], ["sort=size"], ["sort=last-modified"],
    ]:
        check(["files", *flags], ".", cwd=root, exact=True)
    for flags in [["line-number"], ["count"], ["files-with-matches"], ["no-filename"]]:
        for order in ["sortr=path", "sort=modified", "sortr=modified"]:
            check(["regexp=match", order, *flags], ".", cwd=root, exact=True)
    # The pinned 16.0 comparison build reports unavailable birth timestamps.
    created = subprocess.run(
        ["rg", "--no-config", "--files", "--sort=created", "."], cwd=root, capture_output=True
    )
    if created.returncode == 2:
        check(["files", "sort=created"], ".", cwd=root, exact=True)
        check(["files", "sortr=created"], ".", cwd=root, exact=True)


def binary_inputs(check, root):
    root.mkdir()
    # Directory files skip binary data by default, but an explicit path
    # still participates in counts and reports a binary match for display.
    (root / "hit").write_bytes(b"one\0one\n")
    (root / "early").write_bytes(b"one\nzzz\0xxx\n")
    (root / "absent").write_bytes(b"zzz\0xxx\n")
    (root / "utf16").write_bytes(b"\xff\xfe" + "one\n".encode("utf-16le"))
    (root / "text").write_bytes(b"one\n")
    common = ["regexp=one", "sort=path"]
    for extra in [
        [], ["fixed-strings"], ["count"], ["count-matches"], ["count", "fixed-strings"],
        ["count", "include-zero"], ["files-with-matches"], ["files-without-match"],
        ["count", "multiline"], ["count", "null-data"], ["count", "text"],
        ["binary"], ["binary", "count"], ["binary", "count", "fixed-strings"],
        ["binary", "files-without-match"], ["text", "binary", "count"],
        ["binary", "text", "count"], ["binary", "no-text", "count"],
        ["text", "no-binary", "count"], ["unrestricted"] * 3 + ["count"],
    ]:
        check([*common, *extra], ".", cwd=root, exact=True)
        check([*common, "with-filename", *extra], "hit", "early", "absent", cwd=root, exact=True)
    for order in ["sort=path", "sortr=path"]:
        for flags in [["count"], ["files-with-matches"], ["count", "binary"]]:
            check(["regexp=one", order, "threads=4", "with-filename", *flags], "early", ".", "early", cwd=root, exact=True)
    late = root / "late"
    late.mkdir()
    for offset in [65_535, 65_536, 70_000]:
        (late / "data").write_bytes(b"one\n" + b"z" * (offset - 4) + b"\0one\n")
        for flags in [
            [], ["fixed-strings"], ["count"], ["count", "fixed-strings"], ["quiet"],
            ["files-with-matches"], ["files-without-match"], ["count", "binary"],
        ]:
            check([*common, *flags], "late", cwd=root, exact=True)


def parallel_counts(check, root):
    root.mkdir()
    for i in range(32):
        path = root / f"g{i % 4}" / f"{i:03}.txt"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes([b"one\none one\n", b"none!\n", b"two\n", b""][i % 4])
    (root / "g0/odd\nname").write_bytes(b"one\n")
    (root / "g2/bom").write_bytes(b"\xff\xfe" + "one\n".encode("utf-16le"))
    (root / "g3/.ignore").write_text("*.txt\n")
    (root / "g0/link").symlink_to("../g2/bom")
    for flags in [
        ["count"], ["count", "include-zero"], ["count", "no-filename"],
        ["count-matches", "null"], ["count", "only-matching"],
        ["count", "path-separator=|"], ["count", "max-count=1"],
        ["files-with-matches"], ["files-without-match", "null"],
        ["count", "invert-match"], ["count", "fixed-strings"], ["count", "follow"],
        ["files-with-matches", "no-ignore"], ["count", "glob=*.txt"],
    ]:
        check(["regexp=one", "threads=4", "sort=path", *flags], ".", cwd=root, exact=True)
    for workers in ["0", "1", "2", "3", "7", "8", "16"]:
        opts = ["regexp=one", f"threads={workers}", "count", "sort=path"]
        check(opts, "g0", "g1", "g2", "g3", cwd=root, exact=True)
        check([*opts, "no-messages"], "g0", "missing", "g2", cwd=root, exact=True)
    check(["regexp=absent", "threads=4", "count", "sort=path"], ".", cwd=root, exact=True)
    check(["regexp=one", "threads=4", "count", "threads=1"], ".", cwd=root)
    (root / "g3/binary").write_bytes(b"one\x00one\n")
    check(["regexp=one", "threads=4", "count", "text", "sort=path"], ".", cwd=root, exact=True)


def redirection(check, root):
    root.mkdir()
    output = root / "output"
    output.touch()
    os.link(output, root / "alias")
    (root / "link").symlink_to("output")
    (root / "source").write_text("match\n")
    # A bounded count or filename report detects self-matches without
    # risking a stream that grows as fast as the search consumes it.
    for flags in [
        ["files"], ["files", "follow"], ["count"], ["count", "follow"],
        ["count", "glob=*"], ["files-with-matches"], ["files-without-match"],
        ["count", "follow", "sortr=path"],
    ]:
        options = ["sort=path", *flags]
        if "files" not in flags:
            options.append("regexp=match")
        check(options, ".", cwd=root, exact=True, redirect=output)
    check(["count", "regexp=match"], "output", cwd=root, exact=True, redirect=output)


def ignore_messages(check, root):
    root.mkdir()
    (root / "data").touch()
    (root / ".ignore").write_text("}bad\n")
    for flags in [
        [], ["no-ignore-messages"], ["ignore-messages"],
        ["no-ignore-messages", "ignore-messages"],
        ["no-messages", "ignore-messages"], ["messages", "no-ignore-messages"],
        ["no-ignore-messages", "messages"], ["ignore-file=missing", "no-ignore-messages"],
        ["no-ignore-messages", "ignore-file=missing"],
        ["no-ignore", "ignore-file=missing"], ["no-messages", "ignore-file=missing"],
    ]:
        check(["files", *flags], ".", cwd=root, messages=True)
    check(["files", "no-ignore-messages"], "missing", cwd=root, messages=True)


def verify():
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "tree"
        flags = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all"] if os.getenv("OGREP_SANITIZE") else []
        subprocess.run(
            ["clang", "-std=gnu11", "-O2", *flags, HERE / "test_tree.c", "-o", binary, "-lpcre2-8"],
            check=True,
        )
        root = Path(tmp) / "fixture"
        for rel in ["a.rs", ".hidden", "dir/b.rs", "dir/.skip/q", "dir/more/space file.txt"]:
            item = root / rel
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_bytes(b"before\nmatch\n")
        (root / "empty").touch()
        (root / "link").symlink_to("dir")
        (root / "dir/cycle").symlink_to("..")
        num = 0

        env = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=tmp + "/.config", LC_ALL="C")

        def check(options, *operands, exact=False, cwd=root, redirect=None, messages=False):
            nonlocal num
            num += 1

            def run(command):
                def invoke(stdout):
                    return subprocess.run(
                        [*command, "--", *operands],
                        cwd=cwd,
                        env=env,
                        stdout=stdout,
                        stderr=subprocess.PIPE,
                        stdin=subprocess.DEVNULL,
                        timeout=10,
                        check=False,
                    )

                if redirect:
                    with redirect.open("w+b") as output:
                        output.write(b"match\n")
                        output.flush()
                        result = invoke(output)
                        output.seek(0)
                        lines = output.read()
                else:
                    result = invoke(subprocess.PIPE)
                    lines = result.stdout
                if not exact:
                    lines = sorted(lines.split(b"\0" if "null" in options else b"\n"))
                return result.returncode, lines, messages and bool(result.stderr)

            ref = run(["rg", "--no-config", "--color=never", "-j1", *["--" + s for s in options]])
            actual = run([binary, *options])
            if actual != ref:
                raise AssertionError((options, operands, ref, actual))

        for options in [
            [],
            ["hidden"],
            ["hidden", "no-hidden"],
            ["null"],
            ["max-depth=1"],
            ["max-depth=0"],
            ["max-depth=2"],
            ["quiet"],
            ["follow"],
            ["follow", "no-follow"],
            ["threads=2"],
            ["max-depth=x"],
            ["no-messages", "follow"],
        ]:
            check(["files", *options], ".")
        check(["files"])
        check(["files", "sort=path"], ".", exact=True)
        check(["files", "sortr=path"], ".", exact=True)
        for operand in ["-", "missing", "link", "dir/", ".hidden", "a.rs"]:
            check(["files"], operand)
        for extra in [[], ["line-number"], ["no-filename"], ["files-with-matches"], ["count"]]:
            check(["regexp=match", *extra], "dir")
        check(["regexp=match"], "-")
        check(["regexp=missing"], ".")
        for opts in [
            ["glob=*.rs"],
            ["glob=!*.rs"],
            ["glob=*.rs", "glob=!a.rs"],
            ["glob=!*.rs", "glob=*.rs"],
            ["glob=*.{txt,rs}"],
            ["type=rust"],
            ["type-not=rust"],
            ["type=rust", "type=txt"],
            ["type=all"],
            ["type=unknownfixture"],
            ["iglob=*.RS"],
            ["glob=dir/**"],
            ["glob=dir/**/*.txt"],
            ["glob=/dir/*.rs"],
            ["glob=dir/*"],
            ["glob=[ab].rs"],
            ["glob=.*"],
            ["glob=?*.txt"],
            ["glob=["],
            ["max-filesize=0"],
            ["max-filesize=5k"],
            ["max-filesize=1M"],
            ["max-filesize=18446744073709551615G"],
        ]:
            check(["files", *opts], ".")
        check(["files", "glob=*.txt"], "a.rs")
        check(["regexp=match", "glob=*.rs"], ".")
        (root / ".gitignore").write_text("*.rs\\n")
        check(["files"], ".")
        check(["files", "no-require-git"], ".")
        (root / ".git/info").mkdir(parents=True)
        (root / ".git/info/exclude").write_text("/empty\\n")
        (root / ".ignore").write_text("# comment\\n!a.rs\\n*.txt\\n")
        (root / ".rgignore").write_text("a.rs\\n")
        (root / "dir/.ignore").write_text("!more/space file.txt\\n")
        (root / "manual").write_text("*.txt\\nempty\\n")
        for opts in [
            [],
            ["no-ignore"],
            ["no-ignore-vcs"],
            ["no-ignore-dot"],
            ["no-ignore-exclude"],
            ["hidden"],
            ["glob=*.rs"],
            ["ignore-file=manual"],
            ["no-ignore", "ignore-file=manual"],
            ["hidden", "no-ignore"],
            ["glob=!dir"],
            ["no-ignore", "ignore"],
            ["quiet"],
        ]:
            check(["files", *opts], ".")
        check(["files"], "dir")
        check(["files", "no-ignore-parent"], "dir")
        check(["files"], "a.rs")
        check(["regexp=match"], ".")
        (root / ".ignore").write_text("dir/\\n")
        check(["files"], ".")
        (root / ".ignore").write_text("*.TXT\\n")
        check(["files", "ignore-file-case-insensitive"], ".")
        repositories(check, Path(tmp) / "repository")
        glob_rules(check, Path(tmp) / "globs")
        literal_rules(check, Path(tmp) / "literals")
        grouped_rules(check, Path(tmp) / "grouped")
        physical_walk(check, Path(tmp) / "physical")
        displays(check, Path(tmp) / "display")
        device_boundaries(check, Path(tmp) / "device")
        custom_types(check, Path(tmp) / "types")
        sorted_paths(check, Path(tmp) / "sort")
        parallel_counts(check, Path(tmp) / "parallel")
        binary_inputs(check, Path(tmp) / "binary")
        redirection(check, Path(tmp) / "redirection")
        ignore_messages(check, Path(tmp) / "diagnostics")
        global_rules(check, Path(tmp))
        print(f"{num} traversal parity checks passed")


if __name__ == "__main__":
    verify()
