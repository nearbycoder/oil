"""Check the native usage engine against installed GNU du on the same tree."""

import os
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "out"


def verify():
    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        binary = Path(tmp) / "usage"
        subprocess.run(
            ["clang", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function",
             HERE / "test_usage.c", "-lm", "-o", binary],
            check=True,
        )
        work = Path(tmp) / "work"
        work.mkdir()
        env = {"PATH": os.environ["PATH"], "LC_ALL": "C", "TZ": "UTC"}
        checked = 0

        def run(command, data=b"", **variables):
            return subprocess.run(command, cwd=work, env=env | variables, input=data,
                                  capture_output=True, timeout=10)

        def check(options=(), paths=(), data=b"", **variables):
            nonlocal checked
            reference = run(["du", *["--" + o for o in options], "--", *paths], data, **variables)
            engine = run([binary, *options, "--", *paths], data, **variables)
            if (engine.returncode, engine.stdout) != (reference.returncode, reference.stdout):
                raise AssertionError((options, paths, variables, engine, reference))
            if reference.returncode:
                assert engine.stderr, (options, paths)
            checked += 1

        tree = work / "tree"
        deep = tree / "child" / "nested"
        deep.mkdir(parents=True)
        (tree / "empty").mkdir()
        (tree / "zero").touch()
        (tree / "file").write_bytes(b"abc")
        (tree / ".hidden").write_bytes(b"x" * 1025)
        (deep / "line\nbreak").write_bytes(b"\x00" * 4097)
        (deep / "link").symlink_to("../../file")
        with (deep / "hole").open("wb") as sparse:
            sparse.truncate(1_048_577)
        os.mkfifo(tree / "fifo")

        check()
        check(["all", "total", "null"])
        for options in ([], ["all"], ["bytes"], ["inodes"], ["apparent-size", "all"],
                        ["separate-dirs", "all"], ["summarize"], ["max-depth=0", "all"],
                        ["max-depth=1", "all"], ["max-depth=2", "inodes", "separate-dirs"],
                        ["summarize", "max-depth=0"], ["max-depth=3", "max-depth=1"]):
            check([*options, "total"], ["tree"])
        for paths in (["tree///"], ["tree/."], ["tree//child///nested"],
                      ["tree/file", "tree/empty", "tree/zero"], ["missing", "tree/file"],
                      ["tree/file/"], [""], ["", "tree/empty"], ["tree", "/dev/null"]):
            check(["bytes", "all", "total"], paths)
        for options in (["all", "summarize"], ["max-depth=1", "summarize"],
                        ["max-depth=-1"], ["max-depth="], ["max-depth=bad"],
                        ["max-depth=9223372036854775808"], ["unknown"], ["all=1"]):
            check(options)
        protected = work / "protected"
        protected.mkdir()
        protected.chmod(0)
        try:
            check(["inodes", "total"], ["protected", "tree/file"])
        finally:
            protected.chmod(0o700)
        links = work / "links"
        nested = links / "sub"
        nested.mkdir(parents=True)
        (links / "original").write_bytes(b"12345")
        (nested / "hard").hardlink_to(links / "original")
        (nested / "single").write_bytes(b"text")
        (nested / "parent").symlink_to("..")
        (links / "self").symlink_to(".")
        (links / "alias").symlink_to("sub")
        (links / "file-link").symlink_to("sub/single")
        (work / "root-link").symlink_to("links")
        (work / "broken").symlink_to("absent")
        (work / "loop").symlink_to("loop")
        os.link(links / "file-link", links / "hard-link", follow_symlinks=False)
        for options in ([], ["count-links"], ["dereference-args"], ["dereference"],
                        ["dereference", "count-links"], ["dereference", "no-dereference"],
                        ["dereference", "dereference-args"], ["dereference-args", "dereference"]):
            for paths in (["links"], ["root-link"], ["root-link/"], ["links", "root-link"],
                          ["links/sub/single", "links/sub/single", "links"],
                          ["links/alias", "links/sub"], ["broken", "loop", "tree/file"]):
                check([*options, "all", "bytes", "total"], paths)
            check([*options, "all", "inodes", "separate-dirs", "total"], ["links", "links"])
        devices = work / "devices"
        devices.mkdir()
        (devices / "null").symlink_to("/dev/null")
        if Path("/proc").is_dir() and os.stat("/proc").st_dev != devices.stat().st_dev:
            (devices / "other").symlink_to("/proc")
        check(["inodes", "all", "one-file-system", "dereference", "total"],
              ["devices", "/dev/null"])
        many = work / "many"
        many.mkdir()
        for i in range(250):
            (many / str(i)).touch()
            (many / (str(i) + "-copy")).hardlink_to(many / str(i))
        check(["inodes", "all", "total"], ["many"])
        check(["inodes", "total"], ["many", "many/0", "many"])
        # Descendant paths can exceed PATH_MAX even when the argument is short.
        long_root = work / "long"
        long_root.mkdir()
        fd = os.open(long_root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            name = "d" * 230
            for _ in range(20):
                os.mkdir(name, dir_fd=fd)
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY, dir_fd=fd)
                os.close(fd)
                fd = child
            check(["inodes"], ["long"])
        finally:
            os.close(fd)
        if Path("/dev/full").exists():
            with open("/dev/full", "wb") as full:
                failed = subprocess.run([binary, "--", "tree"], cwd=work, stdout=full,
                                        stderr=subprocess.PIPE, timeout=10)
                assert failed.returncode == 1 and failed.stderr
        reuse = run([binary, "--test-reuse"])
        assert reuse.returncode == 0
        assert reuse.stdout == run(["du", "-b", "tree"]).stdout + run(["du", "tree"]).stdout
        print(f"{checked} du parity checks and API reuse passed")


if __name__ == "__main__":
    verify()
