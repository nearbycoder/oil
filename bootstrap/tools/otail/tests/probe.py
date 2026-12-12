"""Exercise seekable stdin without descriptor metadata on both Linux targets."""
import os
import subprocess
import sys
import tempfile


WINDOW = 65536
LIMIT = 16 * 1024 * 1024
COMMAND = sys.argv[1:]
cases = 0


def check(args, data, mode, read, start=0, *, overflow=False):
    global cases
    with tempfile.TemporaryFile() as source:
        source.write(data)
        source.seek(start)
        env = dict(os.environ, LC_ALL="C", OTAIL_TEST=mode, OTAIL_READ=str(read))
        result = subprocess.run([*COMMAND, *args], stdin=source, env=env,
                                capture_output=True, timeout=15)
        if overflow:
            correct = result.returncode == 1 and not result.stdout and b"16 MiB" in result.stderr
        else:
            expected = subprocess.run(["tail", *args], input=data[start:], capture_output=True,
                                      env=env, check=True, timeout=15)
            correct = not result.returncode and not result.stderr and result.stdout == expected.stdout
        if not correct or source.tell() != max(start, len(data)):
            raise AssertionError((args, mode, start, len(data), source.tell(), result.returncode,
                                  len(result.stdout), result.stderr))
        cases += 1


# Same byte counts as last_lines, with unique record numbers.
rows = b"".join(b"%05d " % i + b"x" * 35 + b"\n" for i in range(65537))
check(["-n", "1000"], rows, "hit", WINDOW)
for mode in ("short-eof", "error", "extra"):
    check(["-n1000"], rows, mode, WINDOW if mode == "extra" else 4093, 37)

for sep, flag in ((b"\n", "-n"), (b"\0", "-zn")):
    prefix = b"ignored" + sep + b"p" * WINDOW + sep
    for final in (b"", sep):
        # A delimiter at window byte zero is enough. One byte earlier
        # requires a retry, and the retry must honor the original offset.
        last = b"r" * (WINDOW - 1 - len(final)) + final
        check([flag + "1"], prefix + last, "hit", WINDOW)
        check([flag + "1"], prefix + b"s" + last, "retry", WINDOW)
        check([flag + "2"], prefix + last, "retry", WINDOW, 25)
        check([flag + "2"], prefix + last, "hit", 97, len(prefix + last) - 97)

check(["-n1"], rows, "skip", 0, len(rows) + 8)
check(["-n1"], rows[:WINDOW], "skip", 0)
check(["-n65536"], rows, "skip", 0)
check(["-c65536"], rows, "skip", 0)
check(["-n1"], b"before\n" + b"a" * LIMIT, "retry", WINDOW)
check(["-n1"], b"before\n" + b"a" * (LIMIT + 1), "retry", WINDOW, overflow=True)
print(f"otail passed {cases} missing-metadata cases on {COMMAND[-1]}")
