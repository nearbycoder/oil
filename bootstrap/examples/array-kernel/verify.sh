#!/usr/bin/env bash
set -euo pipefail
unset CDPATH
here=$(cd -- "$(dirname -- "$0")" && pwd)
seeds=${1:-"$here/../../seeds"}
case $(uname -sm) in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
flags=(--must-use --strict-borrows "$here/main.oil")

verify() {
    local cpu=$1 target
    shift
    local compiler=("$@" "$seeds/oil-$cpu")
    "${compiler[@]}" check --json --all "${flags[@]}"
    for target in "$host" "$guest"; do
        "${compiler[@]}" build "${flags[@]}" -o "$tmp/$cpu-$target" --target "$target"
    done
    python3 -IB "$here/oracle.py" "$@" "$tmp/$cpu-$cpu"
    echo "Verified LED ring on $cpu"
}

verify "$host"
if [[ -n $emulator ]]; then
    verify "$guest" "$emulator"
    for target in "$host" "$guest"; do
        cmp "$tmp/$host-$target" "$tmp/$guest-$target"
    done
    echo 'Both seeds emitted identical binaries per target.'
else
    echo "Built $guest. Set the guest emulator path to run it and compare seeds."
fi
