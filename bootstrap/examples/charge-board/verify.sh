#!/usr/bin/env bash
set -euo pipefail
unset CDPATH
here=$(cd -- "$(dirname -- "$0")" && pwd)
boot=$here/../..
case $(uname -sm) in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 2 ;;
esac
if (( $# > 1 )); then echo "usage: $0 [COMPILER_DIR]" >&2; exit 2; fi
compilers=${1:-}
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
strict=(--must-use --strict-borrows)

verify() {
    local cpu=$1 mode=$2 runner=$3 target
    local out=$tmp/$mode-$cpu oil=$boot/seeds/oil-$cpu
    local -a run=() inputs=("$boot"/lib/{ascii,parse_u64}.oil "$here/main.oil")
    if [[ -n $runner ]]; then run=("$runner"); fi
    if [[ $mode == lowered ]]; then
        OIL_SEED="$oil" OIL_RUNNER="$runner" "$boot/tools/oarray/build.sh" "$out-oarray" "$cpu"
        cat "${inputs[@]}" | "${run[@]}" "$out-oarray" > "$out.oil"
        inputs=("$out.oil")
        if [[ $cpu == "$guest" ]]; then cmp "$tmp/$mode-$host.oil" "$out.oil"; fi
    else
        oil=$compilers/oil-$cpu
    fi
    "${run[@]}" "$oil" check "${strict[@]}" "${inputs[@]}"
    for target in "$host" "$guest"; do
        "${run[@]}" "$oil" build "${strict[@]}" "${inputs[@]}" -o "$out-$target" --target "$target"
        if [[ $cpu == "$guest" ]]; then cmp "$tmp/$mode-$host-$target" "$out-$target"; fi
    done
    python3 -IB "$here/oracle.py" "${run[@]}" "$out-$cpu"
    echo "Verified $mode charge-board on $cpu"
}

verify "$host" lowered ''
if [[ -n $emulator ]]; then verify "$guest" lowered "$emulator"; fi
if [[ -n $compilers ]]; then
    verify "$host" native ''
    if [[ -n $emulator ]]; then verify "$guest" native "$emulator"; fi
else
    echo 'Pass a compiler directory to also verify native option arrays.'
fi
if [[ -z $emulator ]]; then echo "Built $guest, skipped execution (no emulator configured)"; fi
