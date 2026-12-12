#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; key=QEMU_AARCH64 ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; key=QEMU_X86_64 ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
emulator=${!key:-}
tmp=$(mktemp -d /tmp/oil-kv.XXXXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
build=(build ../../lib/tasks/tasks.oil ../../lib/reactor/{timers,scheduler,reader,writer,reactor}.oil
       ../../lib/{ascii,parse}.oil store.oil main.oil -o)

reject() {
    local status=0
    timeout 5 "$@" >"$tmp/out" 2>"$tmp/err" || status=$?
    if [[ $status != 2 || -s $tmp/out || ! -s $tmp/err ]]; then
        echo "Expected rejection from $*" >&2
        cat "$tmp/out" "$tmp/err" >&2
        exit 1
    fi
}

for target in "$host" "$guest"; do
    timeout 30 "../../seeds/oil-$host" "${build[@]}" "$tmp/$target" --target "$target"
    if [[ -n $emulator ]]; then
        timeout 30 "$emulator" "../../seeds/oil-$guest" "${build[@]}" "$tmp/$target-cross" --target "$target"
        cmp "$tmp/$target" "$tmp/$target-cross"
    fi
    command=("$tmp/$target")
    if [[ $target == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $guest. Set $key to run it and compare both seeds."
            continue
        fi
        command=("$emulator" "$tmp/$target-cross")
    fi

    reject "${command[@]}"
    reject "${command[@]}" "$tmp/socket" 0 1000
    reject "${command[@]}" "$tmp/socket" 65537 1000
    reject "${command[@]}" "$tmp/socket" 1 60001
    reject "${command[@]}" "$tmp/socket" 1 0
    reject "${command[@]}" "$tmp/socket" 1 1x
    [[ ! -e $tmp/socket ]]
    printf 'keep\n' >"$tmp/occupied"
    reject "${command[@]}" "$tmp/occupied" 1 1000
    printf 'keep\n' | cmp - "$tmp/occupied"

    python3 -B test_kv.py "${command[@]}"
    echo "Verified kv arguments, binary commands and 16-client Unix sockets on $target"
done
