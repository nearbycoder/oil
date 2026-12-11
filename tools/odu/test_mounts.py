"""Check mount boundaries in a private namespace without changing host mounts."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path


def compare():
    # The same-device bind mount must remain visible with -x. The tmpfs
    # subtree belongs to a different device, even when reached by a link.
    assert os.path.samefile("local", "same")
    assert os.stat(".").st_dev != os.stat("remote").st_dev
    Path("remote/branch").mkdir()
    Path("remote/branch/file").write_bytes(b"other device")
    Path("remote/branch/alias").hardlink_to("remote/branch/file")
    Path("remote/back").symlink_to("../local")
    checked = 0
    for paths in (["."], ["remote"], [".", "remote"], ["remote", "."],
                  ["link", "leaf"], ["local", "same"], ["local", "link", "remote"]):
        for args in (["-abc"], ["-abcx"], ["-abcxl"], ["-acx", "--inodes"],
                     ["-aHbcx"], ["-aLbcx"], ["-aLbcxl"], ["-aLbc"], ["-aLbcl"],
                     ["-aLcx0", "--inodes"], ["-aLxcS"], ["-cxd1", "--apparent-size"]):
            def run(executable):
                return subprocess.run([executable, *args, "--", *paths], capture_output=True,
                                      timeout=5)

            reference = run("du")
            oil = run("/odu")
            assert reference.returncode == 0, (args, paths, reference)
            assert (oil.returncode, oil.stdout) == (0, reference.stdout), (args, paths, oil, reference)
            checked += 1
    print(f"{checked} odu mount and symlink comparisons with GNU du passed")


def verify():
    from test_cli import HERE, OUT, build

    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="odu-mounts.", dir=OUT) as tmp:
        root = Path(tmp)
        tree = root / "tree"
        for name in ("local", "same", "remote"):
            (tree / name).mkdir(parents=True)
        (tree / "local/data").write_bytes(b"local file")
        (tree / "link").symlink_to("remote/branch")
        (tree / "leaf").symlink_to("remote/branch/file")
        build(HERE / "usage.h", root / "odu")
        cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--clearenv",
               "--setenv", "LC_ALL", "C", "--setenv", "PATH", "/usr/bin",
               "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
               "--ro-bind", tree, "/tree", "--ro-bind", tree / "local", "/tree/same",
               "--tmpfs", "/tree/remote", "--ro-bind", root / "odu", "/odu",
               "--ro-bind", Path(__file__).resolve(), "/verify.py", "--chdir", "/tree"]
        for lib in ("/lib", "/lib64"):
            if Path(lib).exists():
                cmd.extend(["--ro-bind", lib, lib])
        subprocess.run([*cmd, "--", "/usr/bin/python3", "-B", "/verify.py", "--inside"],
                       check=True, timeout=60)
        assert not list((tree / "remote").iterdir())


if __name__ == "__main__":
    if sys.argv[1:] == ["--inside"] and Path(__file__) == Path("/verify.py"):
        compare()
    else:
        verify()
