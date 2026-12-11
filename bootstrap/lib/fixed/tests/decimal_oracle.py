"""Independent exact decimal parsing and canonical output checks."""
from decimal import Decimal, localcontext
from itertools import product
from pathlib import Path
from random import Random
import re
import subprocess
import sys


def expected(text):
    match = re.fullmatch(r"[+-]?[0-9]+(?:\.([0-9]+))?", text)
    if len(text.encode()) > 32 or not match:
        return "e6"
    if len(match.group(1) or "") > 6:
        return "e7"
    with localcontext() as context:
        context.prec = 40
        n = Decimal(text)
        if abs(n) > 10**6:
            return "e2"
        canonical = format(n.normalize(), "f") if n else "0"
        return f"{10**12 + int(n * 10**6)} {canonical}"


def samples():
    yield from ("", "-", "+", ".", "1.", ".5", "+.1", "--1", "+-0", "1.2.3",
                "1_000", "0x1", "1e-6", "NaN", "inf", " 0", "0 ", "0\n", "−2",
                "١", "４", "0" * 32, "0" * 33, "9" * 32, "18446744073709551616")
    for sign, whole, fraction in product(
        ("", "+", "-"),
        ("0", "01", "0000000", "9", "10", "99", "100", "1000", "10000", "100000",
         "999999", "1000000", "1000001"),
        ("", ".0", ".1", ".000001", ".000100", ".90009", ".999999", ".0000000"),
    ):
        yield sign + whole + fraction
    rng = Random(9289)
    for _ in range(1024):
        ticks = rng.randint(-10**12, 10**12)
        whole, fraction = divmod(abs(ticks), 10**6)
        sign = "-" if ticks < 0 else "+"
        yield f"{sign}{whole:08d}.{fraction:06d}"


def run(command, values):
    for offset in range(0, len(values), 128):
        group = values[offset:offset+128]
        proc = subprocess.run([*command, *group], text=True, capture_output=True,
                              timeout=15, check=True)
        if proc.stderr:
            raise AssertionError(proc.stderr)
        for original, output in zip(group, proc.stdout.splitlines(), strict=True):
            wanted = expected(original)
            if output != wanted:
                raise AssertionError(f"{original!r} got {output!r}, expected {wanted!r}")


if __name__ == "__main__":
    values = list(samples())
    command = sys.argv[1:]
    run(command, values)
    canonical = [s.split()[1] for text in values if " " in (s := expected(text))]
    run(command, canonical)
    print(f"{len(values)} decimal and {len(canonical)} canonical round-trip checks "
          f"passed for {Path(command[-1]).name}")
