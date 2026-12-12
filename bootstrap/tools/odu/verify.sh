#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac

d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
(cd ../.. && sha256sum -c SHA256SUMS)
compiler="../../seeds/oil-$host"
build() {
    local name=$1
    local -a strict=()
    local -a sources=(inodes.oil "$name.oil")
    if [[ $name == test_zone ]]; then
        sources=(inodes.oil zone.oil test_zone.oil)
    fi
    if [[ $name == walk ]]; then
        sources=(../../lib/time/calendar.oil inodes.oil zone.oil walk.oil)
        strict=(--must-use --strict-borrows)
        "$compiler" check --json --all "${strict[@]}" "${sources[@]}"
        if [[ -n $emulator ]]; then
            "$emulator" "../../seeds/oil-$guest" check --json --all "${strict[@]}" "${sources[@]}"
        fi
    fi
    for target in "$host" "$guest"; do
        "$compiler" build "${strict[@]}" "${sources[@]}" -o "$d/$name-$target" --target "$target"
        if [[ -n $emulator ]]; then
            "$emulator" "../../seeds/oil-$guest" build "${strict[@]}" "${sources[@]}" \
                -o "$d/$name-$target-cross" --target "$target"
            cmp "$d/$name-$target" "$d/$name-$target-cross"
        fi
    done
}

build main
build walk
build test
build test_zone
build million
verify() {
    local target=$1
    shift
    timeout 30 "$@" "$d/test-$target" >"$d/output"
    printf 'inode tests passed\n' | cmp - "$d/output"
    timeout 60 "$@" "$d/million-$target" >"$d/output"
    printf '1000000\n500000500000\n3000008\n' | cmp - "$d/output"
    python3 -B check_zone.py "$@" "$d/test_zone-$target"
    python3 check_cli.py "$@" "$d/main-$target"
    python3 -B check_walk.py "$@" "$d/walk-$target"
    echo "Verified inode accounting and 1,000,000-pair replay on $target"
}
verify "$host"
if [[ -n $emulator ]]; then
    verify "$guest" "$emulator"
fi
