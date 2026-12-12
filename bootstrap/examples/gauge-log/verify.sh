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
compilers=${1:-}
strict=(--must-use --strict-borrows)

verify() {
    local cpu=$1 target
    shift
    local oil="${compilers:-$tmp}/oil-$cpu" seed="$boot/seeds/oil-$cpu"
    if [[ -z $compilers ]]; then
        "$@" "$seed" check "${strict[@]}" "$boot/oil.oil"
        "$@" "$seed" build "${strict[@]}" "$boot/oil.oil" -o "$oil" --target "$cpu"
    fi
    "$@" "$oil" check --json --all "${strict[@]}" "$here/main.oil"
    for target in "$host" "$guest"; do
        "$@" "$oil" build "${strict[@]}" "$here/main.oil" -o "$tmp/$cpu-$target" --target "$target"
    done
    python3 -IB "$here/oracle.py" "$@" "$tmp/$cpu-$cpu"
    echo "Verified gauge-log on $cpu"
}

verify "$host"
if [[ -n $emulator ]]; then
    verify "$guest" "$emulator"
    for target in "$host" "$guest"; do cmp "$tmp/$host-$target" "$tmp/$guest-$target"; done
    echo 'Both compilers emitted identical images per target.'
else
    echo "Built $guest, skipped execution (no emulator configured)"
fi
