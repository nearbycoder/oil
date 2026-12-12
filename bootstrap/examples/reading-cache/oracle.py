"""Check both indices before touching a dictionary of accepted readings."""
from itertools import product
from pathlib import Path
import subprocess
import sys

APP = sys.argv[1:]
MAX = 2**64 - 1
USAGE = b"usage: reading-cache count|alarm|note INDEX VALUE INDEX VALUE ...\n"


def encode(value):
    if value is None:
        return b"-"
    if isinstance(value, bytes):
        return value
    return str(value).lower().encode()


def display(value):
    if isinstance(value, bytes):
        return str(len(value)).encode() + b":" + value
    return encode(value)


def expected(batches):
    row = {}
    output = bytearray()
    for a, x, b, y in batches:
        for index in (a, b):
            if index not in range(4):
                status = b"invalid " + encode(index)
                break
        else:
            status = b"ok"
            for k, value in ((a, x), (b, y)):
                if value is None:
                    row.pop(k, None)
                else:
                    row[k] = value
        output += status + b" | " + b" ".join(display(row.get(k)) for k in range(4)) + b"\n"
    return output


def check(channel, batches, bad=None):
    args = [channel] if channel else []
    args.extend(encode(v) for batch in batches for v in batch)
    run = subprocess.run([*APP, *args, *(bad or [])], input=b"", capture_output=True, timeout=5)
    status, err = (0, b"") if bad is None else (2, USAGE)
    out = expected(batches)
    if (run.returncode, run.stderr) != (status, err):
        raise SystemExit(f"{channel} {bad}: expected exit {status}, {err!r}, "
                         f"got {run.returncode}, {run.stderr!r}")
    if run.stdout != out:
        i = next((i for i, (a, b) in enumerate(zip(out, run.stdout)) if a != b),
                 min(len(out), len(run.stdout)))
        raise SystemExit(f"{channel} stdout byte {i}: expected {out[i:i+60]!r}, got {run.stdout[i:i+60]!r}")
    return out


def scenarios(values):
    zero, other = values[:2]
    for a, b in product(range(4), repeat=2):
        for x, y in product([None, *values], repeat=2):
            yield a, x, b, y
        for bad in (4, 2**32 + a, 2**63 + b, MAX):
            yield a, zero, b, zero
            yield a, None, bad, other       # roll back a clear
            yield a, other, bad, None       # roll back a replacement
            yield bad, other, b, None
            yield bad, zero, 4, zero        # first error wins
            yield a, other, b, None         # retry


total = 0
for channel, values in [
    ("count", [0, MAX, 2**63, 42]),
    ("alarm", [False, True]),
    ("note", [b"", b"hot", b"two words", b"\xff:\n"]),
]:
    batches = list(scenarios(values))
    check(channel, batches)
    total += len(batches)

invalid = [
    [], ["other", 0, 0, 1, 1], ["alarm"], ["note", 0, "x", 1],
    ["count", -1, 0, 1, 1], ["count", 0, "", 1, 0], ["alarm", 0, "0", 1, "true"],
    ["note", 0, "", MAX + 1, "x"], ["count", 0, 0, 1, MAX + 1],
]
for args in invalid:
    check(None, [], list(map(str, args)))
check("alarm", [(0, False, 1, True)], ["2", "false", "3", "yes"])

demo = check("count", [(0, 0, 3, 42)])
demo += check("alarm", [(0, False, 3, True)])
demo += check("note", [(0, b"", 3, b"hot"), (3, None, 4, b"cold"), (3, None, 1, b"cold")])
if b"```text\n" + demo + b"```" not in Path(__file__).with_name("README.md").read_bytes():
    raise SystemExit("README transcript differs from the demo")
print(f"{Path(APP[-1]).name} passed {total} batches, {len(invalid) + 1} usage errors and the demo")
