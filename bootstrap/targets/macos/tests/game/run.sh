#!/bin/sh
# Rebuild the original game and raster demos on either native host.
set -eu
if [ "$#" -lt 1 ] || [ "$#" -gt 2 ] || [ ! -x "$1" ]; then
    echo 'Usage: run.sh OIL_COMPILER [BOOTSTRAP_LIB]' >&2
    exit 2
fi
compiler=$1
case "$compiler" in
    */*) ;;
    *) compiler=./$compiler ;;
esac
lib=${2:-"$(dirname "$0")/../../../../lib"}
game=$lib/game
raster=$lib/raster
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
host=$(uname -s)

build() {
    name=$1
    shift
    env -i "$compiler" build "$@" -o "$tmp/$name"
    if [ "$host" = Darwin ]; then
        codesign --verify --strict "$tmp/$name"
    fi
}

build ferry "$game/clock.oil" "$game/input.oil" "$game/nav.oil" \
    "$game/random.oil" "$game/replay.oil" "$game/sweep.oil" "$game/example.oil"
python3 -IB "$game/tests/oracle.py" ferry "$tmp/ferry"
echo 'Verified Firefly Ferry inputs, collisions, navigation and replay across all nine game seeds'

set -- "$raster/surface.oil" "$raster/shapes.oil" "$raster/paint.oil" "$raster/sprites.oil"
build dusk "$@" "$raster/ppm.oil" "$raster/dusk.oil"
build solstice "$@" "$raster/layers.oil" "$raster/smooth.oil" \
    "$raster/sampling.oil" "$raster/ppm.oil" "$raster/solstice.oil"

# The two Linux reference hashes come from bootstrap/lib/raster/verify.sh.
python3 -IB - "$tmp" <<'PY'
import hashlib
from pathlib import Path
import subprocess
import sys

for demo, width, height, expected in (
    ("dusk", 480, 270, "a22fda9811c7a135fd323eb6e39a64ac82ae13cbd43191580b5e2e95282d6e13"),
    ("solstice", 640, 360, "b665dc5d152bca6f7d765a757a29906e8ce48aacfa6c05e9f1f15d81ab1473ba"),
):
    run = subprocess.run([Path(sys.argv[1]) / demo], capture_output=True, timeout=30)
    if run.returncode or run.stderr:
        raise SystemExit(f"{demo} exited {run.returncode}, stderr {run.stderr[:100]!r}")
    header = f"P6\n{width} {height}\n255\n".encode()
    if not run.stdout.startswith(header) or len(run.stdout) != len(header) + 3 * width * height:
        raise SystemExit(f"{demo} produced an invalid {width} × {height} PPM frame")
    digest = hashlib.sha256(run.stdout).hexdigest()
    if digest != expected:
        raise SystemExit(f"{demo} frame mismatch, got SHA-256 {digest}, expected {expected}")
    print(f"Verified {demo} ({width} × {height} RGB) against Linux SHA-256 {digest}")
PY
