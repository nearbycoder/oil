#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Expected a Linux x64 or ARM64 host" >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
build() {
    local name=$1 target=$2
    shift 2
    local binary="$d/$name-$target"
    "../../seeds/oil-$host" build grid.oil "$@" -o "$binary" --target "$target"
    if [[ -n $emulator ]]; then
        "$emulator" "../../seeds/oil-$guest" build grid.oil "$@" -o "$binary-cross" --target "$target"
        cmp "$binary" "$binary-cross"
    fi
}
for target in "$host" "$guest"; do
    build tests "$target" tests.oil
    build chart "$target" ../raster/{surface,shapes,paint,ppm}.oil chart.oil
    run=()
    if [[ $target != "$host" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $guest. Set the emulator path to run the guest tests."
            continue
        fi
        run=("$emulator")
    fi
    "${run[@]}" "$d/tests-$target"
    "${run[@]}" "$d/chart-$target" 23059451 >"$d/chart.ppm"
    echo "c65699cc9d6544e2f7b76190f028f6d64c11538e14176dc0c5984393aac21320  $d/chart.ppm" | sha256sum -c -
    status=0
    "${run[@]}" "$d/chart-$target" 2305945x >"$d/bad" 2>"$d/error" || status=$?
    [[ $status == 1 && ! -s $d/bad && -s $d/error ]]
    echo "Verified grids and chart on $target"
done
