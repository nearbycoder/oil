"""Validate both seats against the committed map before changing either one."""
from itertools import product
from pathlib import Path
import subprocess
import sys

OUT = Path(sys.argv[1])
CPU = sys.argv[2]
RUNNER = sys.argv[3:]
MAX = 2**64 - 1
USAGE = b"usage: seat-map PARTY FIRST SECOND [PARTY FIRST SECOND ...]\n"


def expected(width, requests):
    owners = {}
    lines = []
    for party, first, second in requests:
        for seat in (first, second):
            if seat >= width:
                status = f"invalid seat {seat}"
                break
            if seat in owners and owners[seat] != party:
                status = f"blocked at {seat} by {owners[seat]}"
                break
        else:
            owners[first] = owners[second] = party
            status = f"holds {first} {second}"
        row = " ".join(str(owners.get(i, ".")) for i in range(width))
        lines.append(f"party {party} {status} | {row}\n")
    return "".join(lines).encode()


def check(width, requests, bad=None):
    args = [str(n) for request in requests for n in request]
    if bad is not None:
        args.extend(bad)
    run = subprocess.run([*RUNNER, OUT / f"{width}-{CPU}", *args], input=b"",
                         capture_output=True, timeout=5)
    stdout = expected(width, requests)
    status, stderr = (0, b"") if bad is None else (2, USAGE)
    if (run.returncode, run.stdout, run.stderr) != (status, stdout, stderr):
        raise SystemExit(f"{run}\nExpected status {status}, stdout {stdout!r}, stderr {stderr!r}")
    return stdout


def scenarios(width):
    # Extend an existing hold one seat at a time, then retry on a full row.
    yield [(42, 0, i) for i in range(width)] + [(42, width - 1, 0)]
    for a, b in product(range(width), repeat=2):
        # Fail after a tentative hold, then claim both seats and retry.
        misses = (width, 2**32 + a, 2**63 + b, MAX)
        yield ([(1, a, i) for i in misses] + [(2, i, b) for i in misses] +
               [(MAX, a, b), (MAX, a, b), (MAX, b, a), (3, a, MAX)])
    for taken in range(width):
        # Each failed second choice must leave the first seat free for resale.
        yield ([(7, taken, taken)] +
               [(8, i, taken) for i in range(width)] +
               [(2**63 + i, i, i) for i in range(width)])


count = 0
for width in range(1, 8):
    for requests in scenarios(width):
        check(width, requests)
        count += len(requests)

bad_inputs = [[], ["1", "0"], ["0", "0", "0"], ["", "0", "0"], ["1", "-1", "0"],
              ["1", "0", "x"], ["1", "0", str(MAX + 1)], [str(MAX + 1), "0", "0"]]
for bad in bad_inputs:
    check(7, [], bad)
check(7, [(1, 0, 6)], ["2", "1", "+2"])

readme = Path(__file__).with_name("README.md").read_text()
args = list(map(int, readme.split("requests=(", 1)[1].split(")", 1)[0].split()))
demo = [args[i:i+3] for i in range(0, len(args), 3)]
transcript = check(7, demo).decode()
if "```text\n" + transcript + "```" not in readme:
    raise SystemExit("README transcript differs from the verified demo")
print(f"{OUT.name} passed {count} requests across widths 1..7, "
      f"{len(bad_inputs) + 1} usage errors and the README demo")
