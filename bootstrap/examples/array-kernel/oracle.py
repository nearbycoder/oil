"""Check the LED ring by distributing each input's light to its neighbors."""
import itertools
import subprocess
import sys


def spread(frame, backward, stay, forward):
    sums = [0] * len(frame)
    for i, value in enumerate(frame):
        sums[i - 1] += backward * value
        sums[i] += stay * value
        sums[(i + 1) % len(frame)] += forward * value
    total = backward + stay + forward
    return [int(value / total + 0.5) for value in sums]


def render(frame):
    shades = "".join(" .:-=+*#%@"[round(value * 9 / 255)] for value in frame)
    return f"|{shades}|" + "".join(f"{value:4}" for value in frame) + "\n"


def expected(pattern):
    start = [round(int(digit) * 255 / 9) for digit in pattern]
    frame = spread(start, 1, 2, 1)
    output = render(start) + render(frame)
    for _ in range(8):
        frame = spread(frame, 1, 1, 14)
        output += render(frame)
    return output.encode()


def check(args, stdout, stderr=b"", status=0):
    run = subprocess.run([*sys.argv[1:], *args], capture_output=True, timeout=5)
    if (run.returncode, run.stdout, run.stderr) != (status, stdout, stderr):
        raise SystemExit(f"{run}\nExpected status {status}, stdout {stdout!r}, stderr {stderr!r}")


check([], expected("99000000"))
patterns = ["".join(digits) for digits in itertools.product("09", repeat=8)]
patterns += [digit * 8 for digit in "12345678"]
patterns += ["01234567", "98765432", "39105286"]
for pattern in patterns:
    check([pattern], expected(pattern))

bad = [[""], ["1234567"], ["123456789"], ["/0000000"], ["0000000:"], ["12345678", "9"]]
for args in bad:
    check(args, b"", b"Pass eight brightness digits, for example 90000000.\n", 2)
print(f"Verified {1 + len(patterns)} ten-frame runs and {len(bad)} invalid inputs")
