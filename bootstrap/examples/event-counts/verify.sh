#!/usr/bin/env bash
set -euo pipefail
unset CDPATH
here=$(cd -- "$(dirname -- "$0")" && pwd)
case $(uname -sm) in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
seeds=${1:-}
flags=(--must-use --strict-borrows)

verify() {
    local cpu=$1 target
    shift
    local compiler=("$@" "${seeds:-$tmp}/oil-$cpu")
    if [[ -z $seeds ]]; then
        "$@" "$here/../../seeds/oil-$cpu" build "${flags[@]}" "$here/../../oil.oil" \
            -o "$tmp/oil-$cpu" --target "$cpu"
    fi
    "${compiler[@]}" check --json --all "${flags[@]}" "$here/main.oil"
    for target in "$host" "$guest"; do
        "${compiler[@]}" build "${flags[@]}" "$here/main.oil" -o "$tmp/$cpu-$target" --target "$target"
    done
    python3 -IB "$here/oracle.py" "$@" "$tmp/$cpu-$cpu"
    echo "Verified event counts on $cpu"
}

verify "$host"
if [[ -n $emulator ]]; then
    verify "$guest" "$emulator"
    for target in "$host" "$guest"; do
        cmp "$tmp/$host-$target" "$tmp/$guest-$target"
    done
    echo 'Both compilers emitted identical binaries per target.'
else
    echo "Built $guest. Set the guest emulator path to run it and compare compilers."
fi
