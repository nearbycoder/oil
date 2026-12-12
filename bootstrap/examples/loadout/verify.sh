#!/usr/bin/env bash
set -euo pipefail
unset CDPATH
here=$(cd -- "$(dirname -- "$0")" && pwd)
bootstrap=$here/../..
case $(uname -sm) in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
strict=(--strict-borrows --must-use)

expect() {
    if ! "${run[@]}" "$@" </dev/null >"$tmp/actual" 2>"$tmp/errors"; then
        echo "Failed to run loadout $*" >&2
        cat "$tmp/errors" >&2
        return 1
    fi
    diff -u /dev/null "$tmp/errors"
    diff -u - "$tmp/actual"
}

verify() {
    local cpu=$1 runner=$2 target
    local seed="$bootstrap/seeds/oil-$cpu" out="$tmp/$cpu"
    local -a prefix=() run
    if [[ -n $runner ]]; then prefix=("$runner"); fi
    mkdir "$out"
    OIL_SEED="$seed" OIL_RUNNER="$runner" "$bootstrap/tools/oarray/build.sh" "$out/oarray" "$cpu"
    "${prefix[@]}" "$out/oarray" <"$here/main.oil" >"$out/loadout.oil"
    "${prefix[@]}" "$seed" check "${strict[@]}" "$out/loadout.oil"
    for target in "$host" "$guest"; do
        "${prefix[@]}" "$seed" build "${strict[@]}" "$out/loadout.oil" -o "$out/$target" --target "$target"
    done
    run=("${prefix[@]}" "$out/$cpu")
    expect <<'OUT'
[compass, empty, radio] 300/600 g
OUT
    # Replace the radio, reach the limit exactly, then reject a heavier copy.
    expect 0 1 1=1 2=3 0=2 0 1 2 <<'OUT'
0 compass
1 empty
1 headlamp
2 flask
overweight 780 g
0 compass
1 headlamp
2 flask
[compass, headlamp, flask] 600/600 g
OUT
    expect 0=- 1=- 2=- <<'OUT'
0 empty
1 empty
2 empty
[empty, empty, empty] 0/600 g
OUT
    expect 0=- 2=- 1=0 1 <<'OUT'
0 empty
2 empty
1 compass
1 compass
[empty, compass, empty] 60/600 g
OUT
    # Bad reads, writes, IDs and syntax all leave later actions usable.
    expect 3 3=0 9=- 0=4 1=9 '' 00 1=00 2=x 2=1 <<'OUT'
unknown pocket 3
unknown pocket 3
unknown pocket 9
unknown item 4
unknown item 9
expected P, P=I or P=-
expected P, P=I or P=-
expected P, P=I or P=-
expected P, P=I or P=-
2 headlamp
[compass, empty, headlamp] 150/600 g
OUT
    echo "Verified loadout on $cpu"
}

verify "$host" ''
if [[ -n $emulator ]]; then
    verify "$guest" "$emulator"
    for file in loadout.oil "$host" "$guest"; do
        cmp "$tmp/$host/$file" "$tmp/$guest/$file"
    done
    echo 'Matched lowered Oil and both target binaries byte for byte'
else
    echo "Built $guest, skipped execution and comparisons (no emulator configured)"
fi
