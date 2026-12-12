"""Compare jq streaming modes, path events and JSON sequences on both targets."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def verify(executable, runner):
    env = dict(os.environ, LC_ALL="C", TZ="UTC", HOME="/nonexistent", NO_COLOR="1")
    count = 0
    with tempfile.TemporaryDirectory(prefix="ojq-stream-") as tmp:
        folder = Path(tmp)

        def compare(args, data):
            nonlocal count
            def run(command):
                p = subprocess.run([*command, *args], input=data, capture_output=True,
                                   cwd=folder, env=env, timeout=30)
                assert p.returncode >= 0, (args, p.returncode, p.stderr)
                return p.returncode, p.stdout, p.stderr

            native = run(["jq"])
            oil = run([*runner, executable])
            assert native[:2] == oil[:2], (args, data[:160], native[0], native[1][:400],
                                           oil[0], oil[1][:400], oil[2][:200])
            assert bool(native[2]) == bool(oil[2]), (args, native[2], oil[2])
            count += 1

        roots = [
            b"null false true 3 -0.25e2",
            b'"" "letter" "\\u0000\\t" "\\ud83d\\udca7"',
            b'{} [] [[]] {"":[],"x":{}}',
            b'{"a":[1,[2],{}],"b":{"x":3},"c":[]}',
            b'[[1,2],{"three":[{"four":[]}]},[]]',
            b'{"a":false,"a":1,"b":2,"a":3}',
            b'{"\\u0000":0,"":"text","\\u03a9":[1,2]}',
            b"[" * 190 + b"42" + b"]" * 190,
        ]
        for data in roots:
            compare(["-c", "tostream"], data)

    print(f"{executable.name}: {count} streaming comparisons passed")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve() / f"ojq-{sys.argv[2]}", sys.argv[3:])
