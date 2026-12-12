#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if (( $# > 1 )) || [[ $# == 1 && $1 != --loopback ]]; then
    echo 'usage: verify.sh [--loopback]' >&2
    exit 2
fi
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; key=QEMU_AARCH64 ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; key=QEMU_X86_64 ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
emulator=${!key:-}
tmp=$(mktemp -d /tmp/oil-http-client.XXXXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
http=(../../lib/http/{core,request,headers,trailers,framing,chunks,parser,etag}.oil)
app=(../../lib/http/errors.oil client.oil local.oil main.oil)
tests=(../../lib/http/{date,conditions,ranges,response,emit,range_writer,retrieval,tests/assertions}.oil
       client.oil tests.oil)

build() {
    local out=$1
    shift
    timeout 30 "../../seeds/oil-$host" build "${http[@]}" "$@" -o "$out" --target "$target"
    if [[ -n $emulator ]]; then
        timeout 30 "$emulator" "../../seeds/oil-$guest" build "${http[@]}" "$@" -o "$out-cross" --target "$target"
        cmp "$out" "$out-cross"
    fi
}

reject() {
    local status=0
    timeout 5 "${command[@]}" "$@" >"$tmp/out" 2>"$tmp/err" || status=$?
    [[ $status == 2 && ! -s $tmp/out ]]
    printf 'usage: http-client --loopback\n' | cmp - "$tmp/err"
}

for target in "$host" "$guest"; do
    build "$tmp/$target" "${app[@]}"
    build "$tmp/$target-tests" "${tests[@]}"
    runner=()
    if [[ $target == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $guest. Set $key to execute it and compare both seeds."
            continue
        fi
        runner=("$emulator")
    fi
    timeout 10 "${runner[@]}" "$tmp/$target-tests"
    command=("${runner[@]}" "$tmp/$target")
    reject
    reject 127.0.0.1
    reject --loopback 8080
    reject --loopback --external
    reject --connect http://example.invalid/
    echo "Verified $target in-process retrieval, malformed replies and opt-in guard"
    if (( $# == 1 )); then
        timeout 30 python3 -B service.py --loopback --test "${command[@]}"
    fi
done
