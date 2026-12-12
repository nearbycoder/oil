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
sources=(../../lib/ascii.oil ../../lib/tasks/tasks.oil ../../lib/deadline/deadline.oil
         ../../lib/schedule/schedule.oil ../../lib/owned/{table,owner}.oil
         ../../lib/tasks/scope.oil ../../lib/schedule/scope.oil main.oil)

build() {
    local image=$1
    shift
    "$@" build --strict-borrows --must-use --map "$image.map" "${sources[@]}" -o "$image" --target "$target"
    test -s "$image.map"
}

for target in "$host" "$guest"; do
    image="$d/cancel-group-$target"
    build "$image" "../../seeds/oil-$host"
    if [[ -n $emulator ]]; then
        build "$image-cross" "$emulator" "../../seeds/oil-$guest"
        cmp "$image" "$image-cross"
        cmp "$image.map" "$image-cross.map"
    fi
    runner=()
    if [[ $target == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $guest. Set the guest QEMU path to run it and compare both seeds."
            continue
        fi
        runner=("$emulator")
    fi
    status=0
    timeout 15 "${runner[@]}" "$image" >"$d/out" 2>"$d/err" || status=$?
    if [[ $status != 0 || -s "$d/err" ]]; then
        echo "$target exited $status, expected success and empty stderr" >&2
        cat "$d/err" >&2
        exit 1
    fi
    diff -u expected.txt "$d/out"
    echo "Verified 21 joins and 42 handle retirements across three batches on $target"
done
if [[ -n $emulator ]]; then echo 'Both seeds produced identical images and maps for each target.'; fi
