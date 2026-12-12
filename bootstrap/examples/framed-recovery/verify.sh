#!/usr/bin/env bash
set -euo pipefail
unset CDPATH
cd -- "$(dirname -- "$0")"
case $(uname -sm) in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 2 ;;
esac
(cd ../.. && sha256sum -c SHA256SUMS)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
flags=(--must-use --strict-borrows)
sources=(../../lib/wire/wire.oil ../../lib/frames/frames.oil pad.oil main.oil)

verify() {
    local cpu=$1 target
    shift
    local -a seed=("$@" "../../seeds/oil-$cpu")
    "${seed[@]}" check "${flags[@]}" "${sources[@]}"
    for target in "$host" "$guest"; do
        "${seed[@]}" build "${flags[@]}" "${sources[@]}" -o "$tmp/$cpu-$target" --target "$target"
    done
    python3 -IB oracle.py "$@" "$tmp/$cpu-$cpu"
    echo "Verified framed recovery on $cpu"
}

verify "$host"
if [[ -n $emulator ]]; then
    verify "$guest" "$emulator"
    for target in "$host" "$guest"; do cmp "$tmp/$host-$target" "$tmp/$guest-$target"; done
    echo 'Both seeds emitted identical images per target.'
else
    echo "Built $guest. Set the guest emulator path to run it and compare seeds."
fi
