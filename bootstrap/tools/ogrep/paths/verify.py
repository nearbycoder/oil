"""Compare traversal order, selection and status with a single-threaded ripgrep."""
import os
import platform
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEEDS = HERE.parents[2] / "seeds"
ENV = {"PATH": os.environ["PATH"], "LC_ALL": "C", "HOME": "/nonexistent"}
if "LD_LIBRARY_PATH" in os.environ:
    ENV["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]


def programs(tmp):
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    runners = {host: []}
    if host == "x64" and os.environ.get("QEMU_AARCH64"):
        runners["arm64"] = [os.environ["QEMU_AARCH64"]]
    if host == "arm64" and os.environ.get("QEMU_X86_64"):
        runners["x64"] = [os.environ["QEMU_X86_64"]]
    sources = [HERE / "driver.oil", HERE.parent / "paths.oil", HERE / "entry.oil"]
    result = {}
    images = {}
    for machine, runner in runners.items():
        for arch in ("x64", "arm64"):
            output = tmp / f"{machine}-{arch}"
            subprocess.run([*runner, SEEDS / f"oil-linux-{machine}", "build", *sources,
                            "-o", output, "--target", f"linux-{arch}"], check=True)
            assert images.setdefault(arch, output.read_bytes()) == output.read_bytes()
            if arch == machine:
                result[arch] = [*runner, output]
    return result


def run(folder, command):
    return subprocess.run(command, cwd=folder, env=ENV, input=b"", capture_output=True, timeout=10)


def verify(tmp):
    engines = programs(tmp)
    count = 0
    version = int(run(tmp, ["rg", "--version"]).stdout.split()[1].split(b".")[0])

    def check(*operands, files=None, dirs=(), links=None, expected16=None, exhaust=False):
        nonlocal count
        count += 1
        work = tmp / str(count)
        work.mkdir()
        for directory in dirs:
            (work / directory).mkdir(parents=True, exist_ok=True)
        for name, data in (files or {}).items():
            path = work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        for name, target in (links or {}).items():
            (work / name).symlink_to(target)
        mode = [] if "--files" in operands else ["-Fl", "X"]
        order = [] if "--sortr=path" in operands else ["--sort=path"]
        roots = operands[:-1] if operands[-1] == "" else operands
        ref = run(work, ["rg", "--no-config", *order, *mode, *roots])
        expected = (ref.returncode, ref.stdout)
        if expected16 is not None:
            if version >= 16:
                assert expected == (0, expected16)
            expected = (0, expected16)
        for arch, command in engines.items():
            setup = ["--test-no-arena"] if exhaust else []
            got = run(work, [*command, *setup, *operands])
            assert (got.returncode, got.stdout) == expected, (
                count, arch, operands, got, ref
            )

    # The set of built-in extensions is versioned. Compare the complete
    # database only when the installed oracle supplies the targeted catalog.
    if version == 16:
        for flags in [(), ("--type-add", "AAA:*.x"), ("--type-clear", "rust"),
                      ("--type-add", "code:include:rust,py", "--type-add", "code:*.rs"),
                      ("--type-add", "custom:*.z", "--type-add", "custom:*.a"),
                      ("--type-clear", "rust", "--type-add", "rust:*.oil"), ("-t", "notARealLanguage")]:
            args = ["--type-list", *flags]
            ref = run(tmp, ["rg", "--no-config", *args])
            for command in engines.values():
                got = run(tmp, [*command, *args])
                assert (got.returncode, got.stdout) == (ref.returncode, ref.stdout), args
            count += 1
    tree = {"data/b/z": b"X", "data/b/a": b"X", "data/b_.txt": b"X",
            "data/a": b"X", "data/c": b"none", "data/d": b"", "data/q/t": b"X",
            "data/Ä": b"X", "data/a b": b"X", "data/new\nline": b"X"}
    check("data", files=tree)
    check("--files", "data", files=tree)
    check("--files", "", files=tree)
    check("--files", "-0", "data", files={"data/" + os.fsdecode(b"bad-\xff"): b"X"})
    check("--files", "-0", "data", files=tree)
    check("--files", "-q", "data", files=tree)
    check("--files", "-L", "data", files=tree, links={"data/link": "a"})
    check("--files", "data", files={"data/none": b"", "data/zero": b"\0"})
    check("--files", "data", dirs=["data"])
    check("--files", "--path-separator", "|", "data", files=tree)
    check("--files", "-0", "--path-separator", ":", "./data", files=tree)
    for depth in ("0", "1", "2", "4"):
        check("--max-depth", depth, "data", files=tree)
    check("--files", "--max-depth", "1", "data", "other", files={**tree, "other/f": b"X"})
    sizes = {"s/empty": b"", "s/one": b"X", "s/exact": "Xé".encode(),
             "s/large": b"X123", "s/sub/n": b"X!"}
    for size in ("0", "1", "3", "4"):
        check("--files", "--max-filesize", size, "s", files=sizes)
    check("-L", "--max-filesize", "3", "s", files=sizes, links={"s/z": "large", "s/b": "exact"})
    typed = {"r/src/lib.rs": b"X", "r/src/.dot.rs": b"X", "r/.hidden/test.rs": b"X",
             "r/ignore.rs": b"X", "r/.ignore": b"ignore.rs\n!x.md\n", "r/x.md": b"X", "r/check.py": b"X",
             "r/a.H": b"X", "r/a.cc": b"X", "r/a.cpp.in": b"X", "r/other": b"X", "r/GNUmakefile": b"X",
             "r/empty.c": b"", "r/T.cs": b"X", "r/.vimrc": b"X", "r/n.json": b"X", "r/composer.lock": b"X"}
    for kind in ["rust", "py", "cpp", "c", "make", "cs", "vim", "json", "all", "notARealLanguage"]:
        check("--files", "-t", kind, "r", files=typed)
    for flags in [("-T", "json"), ("-T", "all"), ("-t", "rust", "-t", "py"), ("-t", "rust", "-T", "rust"),
                  ("-T", "rust", "-t", "rust"), ("-t", "rust", "-g", "*.py"), ("-T", "rust", "-g", "*.rs"),
                  ("-t", "rust", "--hidden"), ("-t", "rust", "--no-ignore"), ("-t", "py", "-T", "rust")]:
        check("--files", *flags, "r", files=typed)
    check("-t", "rust", "r", files=typed)
    check("-T", "json", "r", files=typed)
    typed["r/source.oil"] = b"X"
    for flags in [("--type-add", "oil:*.oil", "-t", "oil"), ("-t", "oil", "--type-add", "oil:*.oil"),
                  ("--type-add", "rust:*.oil", "-t", "rust"), ("--type-clear", "rust", "-t", "rust"),
                  ("--type-clear", "rust", "--type-add", "rust:*.oil", "-t", "rust"),
                  ("--type-add", "oil:*.oil", "--type-clear", "oil", "-t", "oil"),
                  ("--type-clear", "unused"), ("--type-add", "code:*.{oil,rs}", "-t", "code"),
                  ("--type-add", "code:src/*.rs", "-t", "code"), ("--type-add", "code:**/*.rs", "-t", "code"),
                  ("--type-add", "code:*.oil", "--type-add", "code:*.py", "-T", "code")]:
        check("--files", *flags, "r", files=typed)
    for spec in ["missing", ":", "empty:", ":*", "a_b:*", "foo-bar:x", "all:*", "a:b:c"]:
        check("--files", "--type-add", spec, "r", files=typed)
    check("--files", "--type-add", "bad:[", "-t", "bad", "r", files=typed)
    for flags in [("--type-add", "code:include:rust,py", "-t", "code"),
                  ("--type-add", "code:include:rust,py", "-t", "code", "-T", "py"),
                  ("--type-add", "code:include:rust", "--type-clear", "rust", "-t", "code"),
                  ("--type-add", "code:include:rust", "--type-add", "rust:*.py", "-t", "code"),
                  ("--type-add", "oil:*.oil", "--type-add", "code:include:rust,oil", "-t", "code"),
                  ("--type-add", "oil:*.oil", "--type-add", "oil:include:oil", "-t", "oil"),
                  ("--type-add", "one:include:rust", "--type-add", "two:include:one,py", "-t", "two")]:
        check("--files", *flags, "r", files=typed)
    for invalid in ["", "noSuchType", "all", "rust,", "rust,,py", "code", "rust,code", "py:rust"]:
        check("--files", "--type-add", "code:include:" + invalid, "r", files=typed)
    worktree = {"work/.git": b"gitdir: store/tree\n", "store/tree/commondir": b"../common\n",
                "store/common/info/exclude": b"*.obj\n/src/temp\n", "work/src/temp": b"X",
                "work/src/good": b"X", "work/keep": b"X", "work/src/cache.obj": b"X"}
    for flags in [(), ("--no-ignore-exclude",), ("--no-ignore-vcs",), ("--no-ignore",)]:
        check("--files", *flags, "work", files=worktree)
    check("--files", "work/src", files=worktree)
    check("--files", "--no-ignore-parent", "work/src", files=worktree)
    check("--files", "work", files={**worktree, "work/.gitignore": b"!*.obj\n"})
    for text in [b"gitdir: store/tree\r\n", b"gitdir: store/tree\nextra", b"gitdir:store/tree", b"gitdir: missing"]:
        check("--files", "work", files={**worktree, "work/.git": text})
    manual = {"r/ex": b"/src/tmp/\n*.old\n!keep.old\n", "src/tmp/no": b"X", "src/d/tmp/yes": b"X",
              "src/keep.old": b"X", "src/n.old": b"X", "src/t": b"X", "other/n.old": b"X"}
    for flags in [(), ("--no-ignore",), ("--no-ignore-files",), ("--no-ignore-parent",)]:
        check("--files", "--ignore-file", "r/ex", *flags, "src", files=manual)
    check("--files", "--ignore-file", "r/ex", "./src", "other", files=manual)
    check("--files", "--ignore-file", "missing", "src", files=manual)
    check("--ignore-file", "r/ex", "src", files=manual)
    manual["extra"] = b"!n.old\nkeep.old\n"
    check("--files", "--ignore-file", "r/ex", "--ignore-file", "extra", "src", files=manual)
    check("--files", "--ignore-file", "extra", "--ignore-file", "r/ex", "src", files=manual)
    manual["src/.ignore"] = b"!n.old\nkeep.old\n"
    check("--files", "--ignore-file", "r/ex", "src", files=manual)
    check("--files", "--ignore-file", "r/ex", "--no-ignore-files", "src", files=manual)
    check("--files", "--ignore-file", "r/ex", "-g", "*.old", "src", files=manual)
    check("--files", "--ignore-file", "r/ex", "src", dirs=["src/.git"], files={**manual, "src/.gitignore": b"t\n"})
    globs = {"src/f.rs": b"X", "src/ab.rs": b"X", "src/X.RS": b"X", "src/file.c": b"X",
             "src/.a.rs": b"X", "src/dir/x.rs": b"X", "src/.d/y.rs": b"X", "src/?.c": b"X"}
    if version >= 16:
        names = {**globs, "src/!ab.rs": b"X", "src/#file": b"X"}
        for pattern in ("*.rs", "!*.rs", "!!ab.rs", r"\!ab.rs", "#file", "!#file", "dir/", ""):
            check("--files", "-G", pattern, "src", files=names)
    for flags in [("-g", "*.rs"), ("--iglob", "*.rs"), ("-g", "?.rs"), ("-g", "!?*.c"),
                  ("-g", r"\?.c"), ("-g", "no-match"), ("-g", "!dir"),
                  ("-g", "*", "-g", "!*.rs", "-g", "x.rs"), ("-g", ".d", "-g", "*.rs")]:
        check("--files", *flags, "src", files=globs)
    check("--files", "--glob-case-insensitive", "-g", "*.Rs", "-g", "!F*", "src", files=globs)
    check("--files", "-g", "*.RS", "--glob-case-insensitive", "src", files=globs)
    check("--files", "--glob-case-insensitive", "-g", "*.RS", "--no-glob-case-insensitive", "src", files=globs)
    check("--files", "--iglob", "*.RS", "--no-glob-case-insensitive", "src", files=globs)
    for flags in [("--iglob", "*.rs", "-g", "!*.rs"), ("-g", "!*.rs", "--iglob", "*.rs"),
                  ("--iglob", "!*.rs", "-g", "*.rs"), ("--iglob", "*.rs", "-g", "!*.rs", "--iglob", "!a.*"),
                  ("--iglob", "*.rs", "-g", "!*.rs", "--glob-case-insensitive"),
                  ("--iglob", "!*.rs", "-g", "*.rs", "--glob-case-insensitive")]:
        check("--files", *flags, "src", files=globs)
    for flags in [("--ignore-file", "ex", "--ignore-file-case-insensitive"),
                  ("--ignore-file-case-insensitive", "--ignore-file", "ex")]:
        check("--files", *flags, "src", files={**globs, "ex": b"*.rs\n"})
    globs["src/sub/dir/t.rs"] = b"X"
    globs["src/dir/deep/file.rs"] = b"X"
    for pattern in ("src/*.rs", "/src/*.rs", "src/**/x.rs", "src/**/f.rs", "src/**/dir/**",
                    "dir/*.rs", "!**/dir/**", "!dir/", "!src/sub/", "**/*.rs", "src/*/*.rs"):
        check("--files", "-g", pattern, "src", files=globs)
    check("--files", "-g", "src/*.rs", "./src", files=globs)
    classes = {"src/A": b"X", "src/7": b"X", "src/a": b"X", "src/abc": b"X",
               "src/b": b"X", "src/]": b"X", "src/-": b"X", "src/m": b"X"}
    for pattern in ("[a-c]", "[!A-Z]", "[^a-z0-9]", "[]a]", "[-7]", "[7-]", "[ab]*",
                    "a[b-c]c", "[", "[]", "[z-a]"):
        check("--files", "-g", pattern, "src", files=classes)
    check("--files", "--iglob", "[A-C]", "src", files=classes)
    braces = {**globs, "src/b.py": b"X", "src/a,b": b"X", "src/{": b"X"}
    for pattern in ("*.{rs,c}", "!*.{rs,c}", "*.{rs,{py,c}}", "{f,b}.{rs,py}", "src/{dir,sub}/**",
                    "{a\\,b,f.rs}", "[{]", "f{,.rs}", "{oops", "oops}"):
        check("--files", "-g", pattern, "src", files=braces)
    check("--files", "-g", "*.{rs,c}", "-g", "!f.rs", "src", files=braces)
    check("-g", "*.c", "src", files=globs)
    ignored = {"d/.ignore": b"# local rules\r\n*.o\r\n/sealed\ncache/\n!keep.o",
               "d/drop.o": b"X", "d/keep.o": b"X", "d/cache/file": b"X", "d/sealed": b"X",
               "d/sub/sealed": b"X", "d/sub/a.o": b"X", "d/sub/.ignore": b"!a.o\n",
               "d/sibling/a.o": b"X", "d/sub/keep.o": b"X", "d/live": b"X"}
    for args in [(), ("--hidden",), ("--no-ignore",), ("-g", "*.o"), ("-g", "!keep.o")]:
        check("--files", *args, "d", files=ignored)
    check("d", files=ignored)
    check("--files", "d", files={"d/.ignore": b"!hide\nhide\n", "d/hide": b"X"})
    check("--files", "d", files={"d/.ignore": b"dir/**/temp?.log\n", "d/dir/temp1.log": b"X",
                                 "d/dir/a/temp2.log": b"X", "d/other/temp1.log": b"X"})
    local = {"r/.rgignore": b"*.rs\n!keep.rs\n", "r/.ignore": b"keep.rs\n*.md\n",
             "r/sub/.ignore": b"!sub.rs\n", "r/sub/sub.rs": b"X", "r/keep.rs": b"X",
             "r/sub/keep.rs": b"X", "r/doc.md": b"X", "r/more.rs": b"X"}
    for opts in [(), ("--no-ignore",), ("-g", "*.rs")]:
        check("--files", *opts, "r", files=local)
    check("r", files={**local, "r/sub/.rgignore": b"!sub.rs\n"})
    vcs = {"r/.gitignore": b"*.tmp\n*.log\n", "r/src/.gitignore": b"!a.tmp\n",
           "r/src/a.tmp": b"X", "r/src/b.log": b"X", "r/src/nest/c.tmp": b"X",
           "r/src/nest/.gitignore": b"*.md\n", "r/src/nest/readme.md": b"X"}
    check("--files", "r", files=vcs)
    for marker in (".git", ".jj"):
        check("--files", "r", files=vcs, dirs=[f"r/{marker}", f"r/src/nest/{marker}"])
    check("--files", "r", files={**vcs, "r/.ignore": b"!*.log\n"}, dirs=["r/.git"])
    check("--files", "--no-ignore", "r", files=vcs, dirs=["r/.git"])
    layers = {"r/.git/info/exclude": b"a\nf\n", "r/.gitignore": b"b\n!f\n",
              "r/.rgignore": b"c\n", "r/.ignore": b"d\n", **{f"r/{c}": b"X" for c in "abcdefA"}}
    for flags in [(), ("--no-ignore-vcs",), ("--no-ignore-dot",), ("--no-ignore-exclude",),
                  ("--ignore-file-case-insensitive",), ("--no-ignore",)]:
        check("--files", *flags, "r", files=layers)
    check("--files", "--no-require-git", "r", files=vcs)
    check("--files", "--sortr=path", "data", files=tree)
    check("--sortr=path", "data", files=tree)
    check("--files", "--one-file-system", "data", files=tree)
    check("--one-file-system", "-L", "data", files=tree, links={"data/alias": "b"})
    if os.access("/dev/shm", os.W_OK) and tmp.stat().st_dev != Path("/dev/shm").stat().st_dev:
        with tempfile.TemporaryDirectory(dir="/dev/shm") as external:
            leaf = Path(external) / "file"
            leaf.write_bytes(b"X")
            check("--files", "--one-file-system", "-L", "data", files={"data/a": b"X"},
                  links={"data/d": external, "data/leaf": leaf})
    for root in ("r/src", "./r/src", "r/src/nest"):
        check("--files", root, files=vcs, dirs=["r/.git"])
    check("--files", "--no-ignore-parent", "r/src", files=vcs, dirs=["r/.git"])
    parent = {".ignore": b"/r/s/one\n", "r/.ignore": b"/s/two\n", "r/s/one": b"X",
              "r/s/two": b"X", "r/s/three": b"X", "r/t/two": b"X"}
    check("--files", "r/s", files=parent)
    check("--files", "r/s", "r/t", files=parent)
    check("--files", "--no-ignore-parent", "r/s", files=parent)
    special = {f"r/{key}": b"X" for key in [" x", "x", "x ", "x  ", "#x", "!x", "[", "foo\t", "foo"]}
    for text in (r"\#x", r"\!x", "x  ", " x", "x\\ ", "x\\  ", "foo\t", "[", "\ufeffx", "\ufeff#x"):
        # Version 16 fixed trimming of escaped spaces and tabs. Retain
        # those two expectations even when the installed oracle is older.
        omit = {"x\\  ": "r/x ", "foo\t": "r/foo\t"}.get(text)
        expected = None
        if omit:
            expected = b"".join(name.encode() + b"\n" for name in sorted(special) if name != omit)
        check("--files", "r", files={**special, "r/.ignore": (text + "\r\n").encode()},
              expected16=expected)
    check("data/", files=tree)
    check("./data", files=tree)
    check(".", files=tree)
    check("empty", dirs=["empty"])
    check("absent")
    check("data", files={"data/miss": b"no", "data/d/miss": b"no"})
    check("data", files={"data/.a": b"X", "data/.dir/entry": b"X", "data/.git/config": b"X"})
    check("--hidden", "data", files={"data/.a": b"X", "data/.dir/entry": b"X", "data/.git/config": b"X"})
    check("data", files={"data/plain": b"X"}, links={"data/alias": "plain", "data/missing": "gone"})
    check("-L", "data", files={"data/d/file": b"X"}, links={"data/alias": "d", "data/alias2": "d"})
    check("-L", "data", files={"data/file": b"X"}, links={"data/a": "file", "data/z": "a"})
    check("-L", "data", files={"data/file": b"X"}, links={"data/gone": "missing"})
    check("-L", "data", files={"data/d/x": b"X"}, links={"data/d/cycle": ".."})
    check("-L", "data", files={"data/file": b"X"}, links={"data/self": "self"})
    check("-q", "-L", "data", files={"data/z": b"X"}, links={"data/a": "absent"})
    check("link", files={"folder/file": b"X"}, links={"link": "folder"})
    check("-q", "no-file", "data", files=tree)
    check("data", "no-file", files=tree)
    check("first", "second", files={"first/one": b"X", "second/two": b"X"})
    check("deep", files={"deep/" + "x/" * 120 + "leaf": b"X"})
    check("wide", files={f"wide/{k * 713 % 1024:04d}": b"X" for k in range(1024)})
    batches = {f"batch/{k:04d}-" + "A" * (k % 90): b"" for k in range(512)}
    batches["other/next"] = b""
    check("--files", "--path-separator", "|", "-0", "batch", "other", files=batches)
    check("--files", "--sortr=path", "batch", "missing", files=batches)
    prefixes = {"words/" + "x" * length + tail: b"" for length in range(1, 34)
                for tail in ("", "a", "ab", "b", "ÿ", os.fsdecode(b"\xff"))}
    check("--files", "words", files=prefixes)
    check("--files", "--sortr=path", "words", files=prefixes)
    siblings = {f"src/{c}/{k}.rs": b"X" for c in ["a", "b", "c"] for k in range(8)}
    siblings["src/a/nested/a.rs"] = b"X"
    siblings["src/a/zzz.rs"] = b"X"
    check("--files", "--path-separator", "|", "src", files=siblings)
    check("--files", "-g", "*.rs", "-0", "src", files=siblings)
    check("--files", "src/a", "src/b", "src/c", files=siblings)
    suffixes = {"src/.rs": b"", "src/x.rs": b"", "src/long.RS": b"", "src/s": b"",
                "src/sub/extra.rs": b"", "src/sub/name": b"", "src/name": b"", "src/sub/name.old": b""}
    for rule in ["*.rs", "name", "*name", "*s", "*", "/*.rs", "**/name", "?ame", "x.*s", "name*"]:
        check("--files", "--iglob", rule, "src", files=suffixes)
    check("--files", "--ignore-file-case-insensitive", "src",
          files={**suffixes, "src/.ignore": b"*.rs\nname\n!x.rs\n"})
    for width in (7, 8, 9, 64, 223):
        same = {"same/" + "y" * width + suffix: b"" for suffix in ("", "x", "z", "xxx", "A", "â")}
        check("--files", "same", files=same)
        check("--files", "--sortr=path", "same", files={**same, "same/b": b""})
    parts = {"p/" + key: b"X" for key in ["a", "aa", "aaa", "aA", "a.log", "a.b.log", "ab.log",
                                             "ax.LOG", "b.log", "b.t", "dir/a.log", "dir/ab.txt"]}
    for rule in ["a*a", "aa*a", "a*aa", "a*.log", "a.b*", "b.*", "a**a", "a*?*", "a.*g", "a*l*g"]:
        check("--files", "--iglob", rule, "p", files=parts)
    check("--files", "p", files={**parts, "p/.ignore": b"*.log\n!a*.log\n"})
    # Exceed the old 800000-cell ceiling with one packed directory.
    large = {"large/" + "a" * 197 + f"{k:04d}.rs": b"" for k in range(4000)}
    large["large/nested/inner.rs"] = b"X"
    large["large/.ignore"] = b"*.tmp\n"
    large["large/skipped.tmp"] = b"X"
    check("--files", "-0", "large", files=large)
    check("--files", "--no-ignore", "large", files=large, exhaust=True)
    # Freestanding limits are local policy. Oversized work must report
    # status 2 instead of silently treating the traversal as complete.
    guarded = tmp / "bounds"
    guarded.mkdir()
    (guarded / "r").mkdir()
    (guarded / "r" / "present").touch()
    ignored = guarded / "r" / ".ignore"
    ignored.write_bytes(b"x" * 800001)
    for command in engines.values():
        got = run(guarded, [*command, "--files", "r"])
        assert got.returncode == 2 and not got.stdout, got
    ignored.unlink()
    for command in engines.values():
        for args in [["a" * 4096], ["-g", "?" * 4096, "r"],
                     ["-g", "{a,b}" * 15, "r"]]:
            got = run(guarded, [*command, "--files", *args])
            assert got.returncode == 2 and not got.stdout, got
    os.mkfifo(ignored)
    os.mkfifo(guarded / "r" / "not-regular")
    for command in engines.values():
        got = run(guarded, [*command, "--files", "r"])
        assert got.returncode == 0 and got.stdout == b"r/present\n", got
    for command in engines.values():
        got = run(guarded, [*command, "--files", "--test-no-arena", "r"])
        assert got.returncode == 0 and got.stdout == b"r/present\n", got
    child = guarded / "r" / "sub"
    child.mkdir()
    (child / "leaf").touch()
    (guarded / "r" / "alias").symlink_to("sub")
    for command in engines.values():
        args = ["--files", "--test-no-arena", "-L", "--one-file-system", "--max-filesize", "10", "r"]
        got = run(guarded, [*command, *args])
        assert got.returncode == 0 and got.stdout == b"r/alias/leaf\nr/present\nr/sub/leaf\n", got
        got = run(guarded, [*command, "--test-no-arena", "r"])
        assert got.returncode == 2 and not got.stdout, got
    print(f"{count} path cases and 8 safety checks passed on {', '.join(engines)}")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
