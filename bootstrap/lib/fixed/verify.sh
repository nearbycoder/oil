#!/usr/bin/env bash
# Only the tests use Python. Production code needs the self-hosted seed alone.
set -euo pipefail
cd "$(dirname "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Expected a Linux x64 or ARM64 host" >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
seed="../../seeds/oil-$host"
verify_program() {
    local name=$1
    shift
    local target out
    for target in "$host" "$guest"; do
        out="$d/$name-$target"
        "$seed" build "$@" -o "$out" --target "$target"
        if [[ -n $emulator ]]; then
            "$emulator" "../../seeds/oil-$guest" build "$@" -o "$out-cross" --target "$target"
            cmp "$out" "$out-cross"
        fi
    done
}
verify_program arithmetic fixed.oil tests/common.oil tests/probe.oil
verify_program geometry fixed.oil geometry.oil motion.oil splines.oil angles.oil tests/common.oil tests/geometry.oil
verify_program quadrant fixed.oil angles.oil tests/quadrant.oil
verify_program headings fixed.oil angles.oil tests/headings.oil
verify_program decimal fixed.oil decimal.oil tests/decimal.oil
verify_program slider fixed.oil decimal.oil example.oil
verify_program bounce fixed.oil decimal.oil geometry.oil motion.oil examples/bounce.oil
verify_program pick fixed.oil decimal.oil geometry.oil motion.oil angles.oil examples/pick.oil
verify_program track fixed.oil decimal.oil geometry.oil motion.oil splines.oil examples/track.oil
cat >"$d/expected" <<'OUTPUT'
pointer -6.85
target -6.875
frame 0 -12.25
frame 1 -10.90625
frame 2 -9.5625
frame 3 -8.21875
frame 4 -6.875
OUTPUT
run_programs() {
    local target=$1
    shift
    python3 tests/oracle.py "$@" "$d/arithmetic-$target"
    python3 -B tests/math_oracle.py "$@" "$d/geometry-$target"
    python3 tests/quadrant.py "$@" "$d/quadrant-$target"
    test "$("$@" "$d/headings-$target")" = 10731898171073495040
    python3 tests/decimal_oracle.py "$@" "$d/decimal-$target"
    python3 tests/bounce.py "$@" "$d/bounce-$target"
    python3 -B tests/pick.py "$@" "$d/pick-$target"
    python3 -B tests/track.py "$@" "$d/track-$target"
    "$@" "$d/slider-$target" >"$d/example-output"
    cmp "$d/expected" "$d/example-output"
}
run_programs "$host"
if [[ -n $emulator ]]; then
    run_programs "$guest" "$emulator"
else
    echo "Compiled $guest. Set the guest QEMU path for cross-seed and execution checks."
fi
