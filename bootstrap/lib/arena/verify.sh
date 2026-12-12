#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
sources=(arena.oil buffer.oil io.oil)
tests=(tests/check.oil tests/owner.oil tests/slots.oil tests/buffer.oil tests/malformed.oil tests/model.oil tests/main.oil)

verify_program() {
    local name=$1
    shift
    local target binary
    local -a run
    for target in "$host" "$guest"; do
        binary="$d/$name-$target"
        "../../seeds/oil-$host" build "${sources[@]}" "$@" -o "$binary" --target "$target"
        if [[ -n $emulator ]]; then
            "$emulator" "../../seeds/oil-$guest" build "${sources[@]}" "$@" -o "$binary-cross" --target "$target"
            cmp "$binary" "$binary-cross"
        fi
        if [[ $target == "$host" ]]; then
            run=("$binary")
        elif [[ -n $emulator ]]; then
            run=("$emulator" "$binary")
        else
            echo "Compiled $guest. Set the guest emulator path for execution checks."
            continue
        fi
        case "$name" in
            allocator|limits)
                "${run[@]}" </dev/null >"$d/output"
                cmp /dev/null "$d/output"
                ;;
            streams)
                printf '\000ABC\377' >"$d/input"
                printf '\000ABC\377Z\000ABC\377' >"$d/expected"
                "${run[@]}" <"$d/input" >"$d/output"
                cmp "$d/expected" "$d/output"
                "${run[@]}" closed <&- >&-
                ;;
            hex)
                printf '%4096s\000V\377abc' '' >"$d/input"
                printf '20%.0s' {1..4096} >"$d/expected"
                printf '0056ff616263\n' >>"$d/expected"
                "${run[@]}" <"$d/input" >"$d/output"
                cmp "$d/expected" "$d/output"
                "${run[@]}" </dev/null >"$d/output"
                printf '\n' | cmp - "$d/output"
                ;;
            manifest)
                "${run[@]}" >"$d/output"
                cmp examples/manifest.txt "$d/output"
                ;;
        esac
        echo "Verified $name on $target"
    done
}

verify_program allocator "${tests[@]}"
verify_program limits tests/check.oil tests/limits.oil
verify_program streams tests/check.oil tests/streams.oil
verify_program hex examples/hex.oil
verify_program manifest examples/manifest.oil
