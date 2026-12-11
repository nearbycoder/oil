"""Compare real Linux directory walks with fd under a private fixture."""
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory


def write(path, data=b""):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def compare(cases, unordered=False):
    runners = [[sys.argv[1]]]
    if len(sys.argv) > 2:
        runners.append(sys.argv[2:])
    env = dict(os.environ, LC_ALL="C", NO_COLOR="1", HOME=os.getcwd(), XDG_CONFIG_HOME=os.getcwd())
    for args in cases:
        delimiter = b"\0" if "-0" in args or "-I0" in args or "--print0" in args else b"\n"
        def run(command):
            result = subprocess.run([*command, *args], capture_output=True, env=env,
                                    timeout=15, stdin=subprocess.DEVNULL)
            return result.returncode, sorted(result.stdout.split(delimiter)) if unordered else result.stdout

        expected = run(["fd"])
        for runner in runners:
            got = run(runner)
            if got != expected:
                raise AssertionError((runner, args, got[0], expected[0],
                                      got[1][-210:], expected[1][-210:]))
    print(f"Verified {len(cases)} fd comparisons on {len(runners)} Linux target(s)")


def regular():
    write("c/aaa.rs", b"abc")
    write("c/bb.RS")
    write("c/.rs")
    write("c/d/one.tar.GZ", b"def")
    write("c/d/Two.Rs", b"more")
    write("c/.hidden/Rs.tar.gz")
    write("z.md")
    write("c.a")
    write("c-z")
    write("a!/file")
    write("-flag")
    write("-path/entry")
    write("c/line\nbreak")
    write("odd-\udcfe")
    write("partial-\udce1\udc80")
    write("broken-\udcf0\udc80\udc80")
    write("unicode-Ω🙂")
    write("a file")
    write(".file.rs")
    write(".extra/next")
    write("x/alpha")
    write("x/[x2].rs")
    write("x/-leading")
    Path("x/alpha").chmod(0o755)
    Path("empty.rs").mkdir()
    Path("alias").symlink_to("c")
    Path("missing").symlink_to("gone")
    Path("link.rs").symlink_to("c/aaa.rs")
    Path("c/d/loop").symlink_to("../..")
    os.mkfifo("pipe")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.bind("socket")
        cases = [
            [], ["-H"], ["-u"], ["-HI"], ["-I", "", "."], ["--no-ignore", "", "c/"],
            ["-j", "1", "-H", "-I", "-t", "f", "", "."],
            ["--threads=1", "-H", "-I", "-t", "f", "-e", "rs", "", "."],
            ["-HI", "-0"], ["-0", "--strip-cwd-prefix"], ["--strip-cwd-prefix=never"],
            ["--print0", "", "c", "x"], ["--path-separator=::", "", "."],
            ["-HI", "--no-hidden"], ["-e", "rs"], ["-HIe.rs"], ["-HIe", "..rs"],
            ["-H", "--extension=.tar.gz"], ["-e", "RS", "-emd"], ["-s", "-e", "rs"],
            ["-I", "", "alias"], ["-I", "", "x", "c", "x"], ["-I", "", "c", "gone"],
            ["-I", "", "gone"], ["-I", "", "z.md"], ["-I0", "", "x"],
            ["-L"], ["-L", "-tf"], ["-Lt", "l"], ["-L", "-td"], ["-L", "-te"],
            ["-d1"], ["--exact-depth", "2"], ["--min-depth=2", "--max-depth=2"],
            ["--min-depth=2", "-d", "1"], ["-d0"], ["--prune", "c"], ["-L", "--no-follow"],
            ["-q", "none"], ["--has-results", "aaa"], ["-q", "hidden"], ["-qH", "hidden"],
            ["--exact", "aaa.rs"], ["-F", "[x2]"], ["-F", "--", "-leading"],
            ["-g", "a*.?s"], ["--glob", "*.rs"], ["-g", "??.??"], ["-gs", "*.rs"],
            ["^a"], [r"\.rs$"], ["^a.*s$"], [".*"], ["^$"], ["Rs"], ["-i", "Rs"],
            ["-i", "-s", "aaa.RS"], ["-s", "-i", "AAA.RS"], ["-j0"], ["-t", "xyz"],
            ["--max-depth=bad"], ["--extension"], ["--strip-cwd-prefix", "", "c"],
        ]
        for name in ["file", "directory", "empty", "executable", "pipe", "socket",
                     "block-device", "char-device", "symlink"]:
            cases.append(["--type", name])
        cases.extend([["-tf", "-td"], ["-tf", "-te"], ["-td", "-te"],
                      ["-tf", "-tl"], ["-t", "executable", "-td"]])
        compare(cases)


def formatting():
    for name in ["app/deep/x.tar.gz", "app/new\nline", "app/.env.local", "-dir/item",
                 "app/..item", "..item", "trailing.", "no-extension", ".env", "...item",
                 "file{1}.txt", "odd-\udcfe", "other/item", "-flag", "empty/folder/entry"]:
        write(name)
    all_fields = "{}|{/}|{//}|{.}|{/.}"
    compare([
        ["-Htf", "--format=" + all_fields], ["--format", all_fields],
        ["--format", "{{}} {{/}} {{{/}}} {unknown} {/.}"],
        ["--path-separator=::", "--format={//}/{/} [{}] {.}"],
        ["--format={/}", "-tf", "-0"], ["--format", all_fields, "-0"],
        ["--format=", "-tf"], ["-q", "--format=found {}", "-etxt"],
        ["--format", all_fields, "", "app"], ["--format", all_fields, "", "."],
        ["--format={}", "--format={/}"], ["--format", "λ {}/{{}} !"],
    ])


def roots():
    write(".ignore", b"/app/generated/\n")
    write("app/generated/item")
    write("app/nested/generated/item")
    write("app/left/one")
    write("app/right/two")
    write("app/-option")
    write("app/-sub/file")
    write("app/file")
    write("app/rules", b"one\n")
    write("left/outside")
    compare([
        ["-Capp"], ["-Capp", "-0"], ["-Capp", "--no-ignore-parent"],
        ["-Capp", "--no-ignore-parent", "--ignore-parent", "-tf"],
        ["--base-directory", "app", "-d", "1"], ["-Capp", "--ignore-file=rules"],
        ["-Capp", "--search-path=left", "--search-path=./right", "-tf"],
        ["-Capp", "", "left", "right"], ["-Capp", "--search-path=."],
        ["-Capp", "", "left", str(Path("left").resolve())], ["-Capp", "-C."],
        ["--search-path", "app", "file"], ["--search-path=./app"], ["", "././"],
        ["-td", "--exact-depth", "2", "--search-path", "app", "--search-path", "left"],
        ["--search-path=app", "--strip-cwd-prefix"], ["--search-path=app", "", "left"],
        ["--search-path="], ["", ""], ["-C", ""], ["-Capp/file"], ["-Cmissing"],
    ])


def sizes():
    for name, size in [("empty", 0), ("one", 1), ("below", 999), ("decimal", 1000),
                       ("binary", 1024), ("more", 1025), ("data/sparse", 1 << 32)]:
        write(name)
        with open(name, "wb") as f:
            f.truncate(size)
    os.link("binary", "hardlink")
    os.mkfifo("fifo")
    Path("link").symlink_to("one")
    Path("absent").symlink_to("missing")
    Path("alias").symlink_to("data")
    Path("data/cycle").symlink_to("..")
    compare([
        ["-S+0b"], ["-S0b"], ["-S1B"], ["-S3b"], ["-S-1KiB"], ["-S+1k", "--size", "-1KiB"],
        ["--size=4GiB"], ["-S1KI"], ["-S+1M"], ["-S-1TB"], ["-S1g", "-S2GiB"],
        ["-Ltf", "-S1b"], ["-tlS3b"], ["-tdS+0b"],
        ["--one-file-system", "-Ltf"], ["--one-file-system"], ["-S"], ["-S1"], ["-S1.2g"],
        ["--size=1z"], ["--size=1bB"], ["--size=1kii"], ["--size=1i"], ["--size=kb"],
        ["--max-results=2", "-q"], ["-q", "--max-results=0"], ["-q1"], ["-q", "--max-results=2", "-1"],
        ["--exact-depth=2", "--min-depth=1"], ["-d1", "--exact-depth=1"],
        ["--exact-depth=2", "--exact-depth=1"],
    ])


def ignores():
    write(".git/info/exclude", b"private/\n")
    write(".gitignore", b"*.o\n!keep.o\n")
    write(".ignore", b"\xef\xbb\xbf*.log\r\n/root.txt\n!.private/\n# comment\n\\#ignored\n")
    write(".fdignore", b"!allowed.log\nkeep.o\nsub/**/build/\ntemp-[0-3]?\n")
    write("src/.ignore", b"!keep.log\n")
    write("rules", b"*.tmp\n/drop.txt\n")
    for name in ["src/keep.log", "src/drop.log", "src/allowed.log", "src/drop.txt",
                 "root.txt", "drop.txt", ".private/file", ".private/.secret", "hidden.o",
                 "keep.o", "private/secret", "sub/build/a", "sub/deeper/build/b",
                 "sub/root.txt", "sub/.skip", "#ignored", "temp-1a", "temp-4a",
                 "vendor/one", "vendor/two", "data.tmp", "nested/hidden.o"]:
        write(name)
    Path("nested/.git").mkdir()
    compare([
        [], ["-tf"], ["-tf", "-H"], ["--no-ignore-vcs"], ["-u"], ["-I", "--ignore"],
        ["--no-ignore-vcs", "--ignore-vcs"], ["-uE", "vendor", "--exclude", "*.tmp"],
        ["-E", "src/*.log"], ["-E", "s*/**/build/"], ["--ignore-file=rules"],
        ["-I", "--ignore-file", "rules"], ["-H", "--ignore-contain=.skip"],
        ["--ignore-contain", "missing", "--ignore-contain", ".skip"], ["", "src"],
        ["--no-ignore-parent", "", "src"], ["--no-ignore-parent", "--ignore-parent", "", "src"],
        ["-I", "-E*.log", "-E!allowed.log"], ["--no-require-git"],
    ])


def ordering():
    for i in reversed(range(999)):
        write(f"key-{i:05}")
    compare([["-j1"]])
    write("one-more")
    compare([["-j1"]])
    write("stream")
    compare([["-j1"]], unordered=True)
    for i in range(20):
        write(f"-more/child-{i:04}")
        write(f"-leaf-{i:04}")
    compare([["-j1", "--print0"], ["-j1"], ["-j1", "--format", "{/}"],
             ["-j1", "--path-separator=::"]],
            unordered=True)


def benchmark():
    # The same cardinalities, filenames and arguments as bench/run.py.
    for i in range(128):
        for j in range(128):
            suffix = ("rs", "md", "oil", "txt")[(i + j) % 4]
            write(f"pkg{i:03}/part{j:03}.{suffix}", b"x" * ((11 * j + i) % 128))
    flags = ["-j", "1", "-H", "-I", "-t", "f"]
    compare([[*flags, "", "."], [*flags, "-e", "rs", "", "."]], unordered=True)


if __name__ == "__main__":
    for check in [regular, formatting, roots, sizes, ignores, ordering, benchmark]:
        with TemporaryDirectory() as temp:
            origin = Path.cwd()
            try:
                os.chdir(temp)
                check()
            finally:
                os.chdir(origin)
