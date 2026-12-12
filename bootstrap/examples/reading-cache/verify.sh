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
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
strict=(--must-use --strict-borrows)
inputs=("$here/slots.oil" "$boot"/lib/{ascii,parse_u64}.oil "$here/main.oil")

verify() {
    local cpu=$1 target
    shift
    local seed="$boot/seeds/oil-$cpu" oil="$tmp/oil-$cpu"
    "$@" "$seed" check "${strict[@]}" "$boot/oil.oil"
    "$@" "$seed" build "${strict[@]}" "$boot/oil.oil" -o "$oil" --target "$cpu"
    "$@" "$oil" check --json --all "${strict[@]}" "${inputs[@]}"
    for target in "$host" "$guest"; do
        "$@" "$oil" build "${strict[@]}" "${inputs[@]}" -o "$tmp/$cpu-$target" --target "$target"
        if [[ $cpu == "$guest" ]]; then
            cmp "$tmp/$host-$target" "$tmp/$guest-$target"
        fi
    done
    python3 -IB "$here/oracle.py" "$@" "$tmp/$cpu-$cpu"
}

verify "$host"
if [[ -n $emulator ]]; then
    verify "$guest" "$emulator"
    echo 'Both compilers produced identical images per target'
else
    echo "Built $guest, skipped execution (no emulator configured)"
fi
