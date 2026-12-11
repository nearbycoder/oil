"""Check the full sine quadrant against the host math library."""
import math
from pathlib import Path
import subprocess
import sys

samples = subprocess.check_output(sys.argv[1:], timeout=20)
if len(samples) != 3*250001:
    raise AssertionError(f"unexpected table length {len(samples)}")
previous = 0
for i in range(250001):
    value = int.from_bytes(samples[3*i:3*i+3], "little")
    expected = round(1_000_000 * math.sin(math.tau*i/1_000_000))
    if value != expected or value < previous:
        raise AssertionError(f"sine at tick {i}: {value}, expected {expected}")
    previous = value
print(f"250001 first-quadrant samples matched for {Path(sys.argv[-1]).name}")
