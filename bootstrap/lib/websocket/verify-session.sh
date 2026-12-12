#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
sources=(../codec/common.oil ../codec/wire.oil ../utf8/codec.oil frame.oil session.oil session-tests.oil)
for cpu in "$host" "$guest"; do
    runner=()
    if [[ $cpu == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built both targets. Set the guest emulator path to run $guest too."
            continue
        fi
        runner=("$emulator")
    fi
    for target in "$host" "$guest"; do
        bin="$d/tests-$target"
        "${runner[@]}" "../../seeds/oil-$cpu" build "${sources[@]}" -o "$bin-$cpu" --target "$target"
        if [[ $cpu == "$guest" ]]; then cmp "$bin-$host" "$bin-$guest"; fi
    done
    "${runner[@]}" "$d/tests-$cpu-$cpu" > "$d/output"
    cmp /dev/null "$d/output"
    echo "Verified WebSocket message reassembly on $cpu"
done
