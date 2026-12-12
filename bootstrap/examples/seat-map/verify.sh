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
strict=(--must-use --strict-borrows)
source_file=${OIL_SOURCE:-$bootstrap/oil.oil}

# Keep the shipped seven-seat layout intact. Only the layout varies.
for width in {1..6}; do
    {
        printf 'const SEATS: u64 = %d;\nfn empty_row() -> [u64; SEATS] { [0' "$width"
        for ((i = 1; i < width; i++)); do printf ', 0'; done
        printf '] }\n'
    } > "$tmp/$width.oil"
done

verify() {
    local mode=$1 cpu=$2 runner=$3 width row target
    local out="$tmp/$mode-$cpu" seed="$bootstrap/seeds/oil-$cpu"
    local -a prefix=() inputs compiler
    if [[ -n $runner ]]; then prefix=("$runner"); fi
    mkdir "$out"
    if [[ $mode == lowered ]]; then
        OIL_RUNNER="$runner" OIL_SEED="$seed" "$bootstrap/tools/oarray/build.sh" "$out/oarray" "$cpu"
        compiler=("${prefix[@]}" "$seed")
    else
        "${prefix[@]}" "$seed" check "${strict[@]}" "$source_file"
        "${prefix[@]}" "$seed" build "${strict[@]}" "$source_file" -o "$out/oil" --target "$cpu"
        compiler=("${prefix[@]}" "$out/oil")
    fi
    for width in {1..7}; do
        row="$tmp/$width.oil"
        if [[ $width == 7 ]]; then row="$here/row.oil"; fi
        inputs=("$row" "$bootstrap"/lib/{ascii,parse_u64}.oil "$here/main.oil")
        if [[ $mode == lowered ]]; then
            cat "${inputs[@]}" | "${prefix[@]}" "$out/oarray" > "$out/$width.oil"
            inputs=("$out/$width.oil")
            if [[ $cpu == "$guest" ]]; then cmp "$tmp/$mode-$host/$width.oil" "${inputs[0]}"; fi
        fi
        "${compiler[@]}" check "${strict[@]}" "${inputs[@]}"
        for target in "$host" "$guest"; do
            "${compiler[@]}" build "${strict[@]}" "${inputs[@]}" -o "$out/$width-$target" --target "$target"
            if [[ $cpu == "$guest" ]]; then cmp "$tmp/$mode-$host/$width-$target" "$out/$width-$target"; fi
        done
    done
    python3 -IB "$here/oracle.py" "$out" "$cpu" "${prefix[@]}"
}

verify lowered "$host" ''
if [[ -n $emulator ]]; then verify lowered "$guest" "$emulator"; fi
if [[ -n ${OIL_SOURCE:-} ]] || grep -q '"array_set"' "$source_file"; then
    verify native "$host" ''
    if [[ -n $emulator ]]; then verify native "$guest" "$emulator"; fi
else
    echo 'Compiler predates native array_set. Set OIL_SOURCE to test a newer compiler.'
fi
if [[ -z $emulator ]]; then echo "Built $guest, skipped execution (no emulator configured)"; fi
