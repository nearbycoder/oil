"""Integration tests for opt-in ogrep directory jobs and ordered output."""

import os
import resource
import select
import subprocess
import sys
import tempfile
from pathlib import Path


DEFAULT = Path(__file__).resolve().parents[2] / "out/bin/ogrep"


def low_descriptors():
    # Leave room for normal I/O but too few descriptors for seven pipes.
    _, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (7, hard))


def verify(binary):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        batch = root / "batch"
        batch.mkdir()
        # More than one full scheduling batch. The output from a single
        # worker can exceed pipe capacity; a wait-before-read would deadlock.
        for i in range(1121):
            name = f"{i:04}-{'x' * 192}.txt"
            (batch / name).write_bytes(b"one two one\n" if i % 5 else b"two\n")
            when = 1_700_000_000_000_000_000 + (i * 211 % 1121) * 1_000_000
            os.utime(batch / name, ns=(when, when))
        (root / "first").write_text("one\n")
        (root / "last").write_text("one\none\n")
        (batch / "odd\nline").write_bytes(b"one\n")
        (batch / "odd\udcff").write_bytes(b"one\n")
        (batch / "-").write_bytes(b"one\n")
        (batch / "alias").symlink_to("odd\nline")
        (batch / "missing").symlink_to("missing-target")
        small = root / "small"
        small.mkdir()
        for i in range(8):
            (small / str(i)).write_bytes(b"one\n" * 2048)
        env = dict(os.environ, LC_ALL="C", HOME=tmp, XDG_CONFIG_HOME=tmp)
        common = ["--sort=path", "--no-ignore-parent", "--no-messages"]
        count = 0

        def check(args, *, workers=4, limited=False, observe=False):
            nonlocal count
            options = [*common, *args]
            stdin = b"one\n"
            ref = subprocess.run(
                ["rg", "--no-config", "-j1", *options], cwd=root, input=stdin,
                env=env, capture_output=True, timeout=30,
            )
            probe = observe and Path("/proc/self/task").is_dir() and sys.platform == "linux"
            with subprocess.Popen(
                [binary, f"-j{workers}", *options], cwd=root, env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                preexec_fn=low_descriptors if limited else None,
                pipesize=4096 if probe else -1,
            ) as proc:
                try:
                    if probe:
                        # Observe actual children with output backpressure.
                        # Workers may already finish or fall back under limits.
                        assert select.select([proc.stdout], [], [], 10)[0], args
                        children = Path(f"/proc/{proc.pid}/task/{proc.pid}/children")
                        if children.exists():
                            running = children.read_text().split()
                            if observe == "serial":
                                assert not running, (workers, running)
                            else:
                                assert 0 < len(running) <= min(workers, 8) - 1, (workers, running)
                    out, err = proc.communicate(stdin, timeout=30)
                finally:
                    if proc.poll() is None:
                        proc.kill()
            if (proc.returncode, out, err) != (ref.returncode, ref.stdout, ref.stderr):
                raise AssertionError((args, workers, proc.returncode, ref.returncode,
                                      len(out), len(ref.stdout), err[:256]))
            count += 1

        check(["-c", "one", "batch"], workers=2, observe=True)
        check(["-l", "one", "batch"], workers=9, observe=True)
        check(["--files-without-match", "-0", "one", "batch"], workers=3)
        check(["--count-matches", "--include-zero", "one", "batch"], workers=7)
        check(["-c", "one", "batch"], workers=8, limited=True)
        check(["-c", "absent", "batch"], workers=8, limited=True)
        check(["-c", "one", "first", "batch", "last"])
        check(["-c", "one", "first", "batch", "-", "last"])
        check(["-c", "one", "batch", "missing", "batch"])
        check(["-cL", "one", "batch"])
        check(["-c", "--path-separator=|", "one", "batch"])
        check(["-c", "--line-buffered", "one", "batch"])
        check(["-c", "-q", "one", "batch", "missing"])
        check(["-c", "absent", "batch"])
        check(["-n", "one", "batch"], workers=4, observe=True)
        check(["-n", "one", "small"], workers=4, observe="serial")
        check(["-Fnb", "one", "batch"])
        check(["-o", "--column", "one", "batch"])
        check(["--replace=[$1]", "(one)", "batch"])
        check(["-v", "one", "batch"])
        check(["-U", "one two", "batch"])
        check(["-n", "one", "first", "batch", "last"])
        check(["--heading", "-n", "one", "batch"])
        check(["-C1", "-n", "one", "batch"])
        check(["-n", "one", "batch"], workers=8, limited=True)
        for order in ["--sortr=path", "--sort=modified", "--sortr=modified"]:
            check([order, "-c", "one", "batch"], workers=3, observe=True)
            check([order, "-n", "one", "first", "batch", "last"], workers=4)
            check([order, "-l", "one", "first", "-", "batch", "last"], workers=4)
        # Count semantics depend on the complete operand set, including
        # paths expanded from lists, regardless of the argument order.
        (root / "bin").write_bytes(b"one\x00one\n")
        (root / "symlink").symlink_to("bin")
        mixed = root / "mixed"
        mixed.mkdir()
        (mixed / "data").write_bytes(b"one\x00one\n")
        (mixed / "text").write_text("one\n")
        for args in [
            ["bin"], ["bin", "symlink"], ["bin", "missing"], ["bin", "-"],
            ["bin", "mixed"], ["mixed", "bin"], ["bin", "mixed", "bin"],
            ["bin"] * 10, ["bin"] * 11,
        ]:
            for flags in [
                ["-c"], ["-Fc"], ["--count-matches", "-x"], ["-c", "--binary"],
                ["-c", "--text"], ["-c", "--null-data"], ["-c", "--sortr=path"],
            ]:
                check([*flags, "one", *args])
        check(["bin", "-c", "-e", "one", "mixed"])
        check(["-c", "--", "one", "bin", "mixed"])
        if b"--in=INPUTFILE" in subprocess.check_output(["rg", "--no-config", "--help"]):
            (root / "both").write_text("bin\nmixed\n")
            (root / "two").write_text("bin\nsymlink\n")
            (root / "many").write_bytes(b"bin\x00" * 11)
            (root / "zero").touch()
            for args in [
                ["--in=both"], ["--in", "two"], ["--in0=many"],
                ["--in=zero", "--in=both"], ["--in=both", "--in=zero"],
                ["--in=two", "mixed"], ["bin", "--in=both", "--in=two", "last"],
            ]:
                check(["-Fc", "one", *args])
        print(f"{count} ordered directory worker checks passed")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT)
