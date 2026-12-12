#!/usr/bin/env bash
# Build both targets on every host. An emulator also enables cross-seed checks.
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
sources=(arena.oil stack.oil deque.oil heap.oil table.oil bitset.oil)
tests=(tests/assert.oil tests/arena.oil tests/stack.oil tests/deque.oil tests/heap.oil tests/table.oil tests/bitset.oil tests/differential.oil tests/main.oil)
verify_program() {
    local name=$1 expected=$2
    shift 2
    local target binary
    for target in "$host" "$guest"; do
        binary="$d/$name-$target"
        "../../seeds/oil-$host" build "${sources[@]}" "$@" -o "$binary" --target "$target"
        if [[ -n $emulator ]]; then
            "$emulator" "../../seeds/oil-$guest" build "${sources[@]}" "$@" -o "$binary-cross" --target "$target"
            cmp "$binary" "$binary-cross"
        fi
        if [[ $target == "$host" ]]; then
            "$binary" >"$d/output"
        elif [[ -n $emulator ]]; then
            "$emulator" "$binary" >"$d/output"
        else
            echo "Compiled $guest. Set the guest emulator path to execute and compare builds."
            continue
        fi
        cmp "$expected" "$d/output"
        echo "Verified $name on $target"
    done
}
verify_program collections /dev/null "${tests[@]}"
verify_program route examples/route.txt examples/route.oil
