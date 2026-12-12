"""Check exact terminal output, diagnostics and exit status for one executable."""
from pathlib import Path
import subprocess
import sys

COMMAND = sys.argv[1:]
USAGE = b"usage: charge-board SLOT PERCENT|get|clear [SLOT PERCENT|get|clear ...]\n"
MAX = 2**64 - 1
DEVICES = ("phone", "watch", "earbuds")


def check(args, expected, status=0):
    run = subprocess.run([*COMMAND, *map(str, args)], input=b"", capture_output=True, timeout=5)
    want = status, expected.encode(), USAGE if status else b""
    if (run.returncode, run.stdout, run.stderr) != want:
        raise SystemExit(f"{run}\nExpected status, stdout, stderr = {want!r}")


readme = Path(__file__).with_name("README.md").read_text()
demo = readme.split("commands=(", 1)[1].split(")", 1)[0].split()
check(demo, readme.split("```text\n", 1)[1].split("```", 1)[0])

# Start with three distinct known readings. Recheck all three after each
# rejected operation to catch writes to a different slot or a lost board.
initial = [0, 0, 1, 21, 2, 100]
query = [0, "get", 1, "get", 2, "get"]
known = "phone 0% (charge now)\nwatch 21%\nearbuds 100%\n"
for bad in (3, 2**32, 2**63 + 1, MAX):
    for action in ("get", "clear", 42):
        check(initial + [bad, action] + query, known + f"invalid slot {bad}\n" + known)
for bad in (101, 2**32, MAX):
    for slot in range(4):
        check(initial + [slot, bad] + query, known + f"invalid percentage {bad}\n" + known)

for slot, name in enumerate(DEVICES):
    missing = f"{name} no reading\n"
    zero = f"{name} 0% (charge now)\n"
    check([slot, "get", slot, "000", slot, "get", slot, "clear", slot, "get",
           slot, "clear", slot, 100], missing + zero * 2 + missing * 3 + f"{name} 100%\n")
    cleared = known.splitlines(keepends=True)
    cleared[slot] = missing
    check(initial + [slot, "clear"] + query, known + missing + "".join(cleared))
    args = [arg for n in range(101) for arg in (slot, n)]
    expected = "".join(f"{name} {n}% (charge now)\n" for n in range(21))
    expected += "".join(f"{name} {n}%\n" for n in range(21, 101))
    check(args, expected)

for args in ([], [0], [0, 42, 1]):
    check(args, "", 2)
for bad in ("", "-1", "+1", "1%", "x", MAX + 1):
    check(initial + [bad, "get"], known, 2)
    check(initial + [1, bad], known, 2)
