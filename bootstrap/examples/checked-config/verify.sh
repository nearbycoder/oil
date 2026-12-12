#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac
compiler=${1:-${OIL:-$root/seeds/oil-$host}}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
sources=("$here/main.oil" "$here/port.oil" "$here/errors.oil" "$root/lib/effect/failure.oil")

reject() {
    local status=0
    printf '%s\n' "$1" >"$tmp/bad.oil"
    "$compiler" check "${sources[@]}" "$tmp/bad.oil" 2>"$tmp/message" || status=$?
    if [[ $status != 2 ]] || ! grep -Fq "$2" "$tmp/message"; then
        echo "Expected '$2' for $1" >&2
        cat "$tmp/message" >&2
        exit 1
    fi
}

"$compiler" check "${sources[@]}"
reject 'fn bad() -> result { config_error(5, 0) }' 'argument outside declared range'
reject 'fn bad() -> u64 { minimum_port(0, false) }' 'argument outside declared range'
reject 'fn bad() -> result { run(defer(check_port, 5), "port=80") }' 'missing second service'
reject 'fn bad() -> result { run(defer(check_port, 5), true, "port=80") }' 'wrong service type'

expect() {
    local want=$1 message=$2 status=0 output=stdout silent=stderr
    shift 2
    if [[ $want != 0 ]]; then output=stderr; silent=stdout; fi
    printf '%s\n' "$message" >"$tmp/expected"
    "${runner[@]}" "$tmp/$target" "$@" >"$tmp/stdout" 2>"$tmp/stderr" || status=$?
    if [[ $status != "$want" || -s $tmp/$silent ]] || ! cmp "$tmp/expected" "$tmp/$output"; then
        echo "$target $* expected status $want and '$message' on $output, got $status" >&2
        cat "$tmp/stdout" "$tmp/stderr" >&2
        exit 1
    fi
}

for target in "$host" "$guest"; do
    "$compiler" build "${sources[@]}" -o "$tmp/$target" --target "$target"
    runner=()
    if [[ $target == "$guest" ]]; then
        if [[ -z $emulator ]]; then echo "Built $target, skipping execution without QEMU"; continue; fi
        runner=("$emulator")
    fi
    expect 0 1024 port=1024
    expect 0 8080 port=08080
    expect 0 65535 port=65535
    expect 0 1 --allow-low port=1
    expect 0 80 --allow-low port=80
    expect 1 'ExpectedKey at byte 0' ''
    expect 1 'ExpectedKey at byte 2' pot=80
    expect 1 'ExpectedKey at byte 4' port
    expect 1 'ExpectedDigit at byte 5' port=
    expect 1 'ExpectedDigit at byte 5' port=-1
    expect 1 'ExpectedDigit at byte 6' $'port=1\xc2\xb0'
    expect 1 'ExpectedDigit at byte 7' port=80xy
    expect 1 'PortOutOfRange at byte 5' --allow-low port=0
    expect 1 'PortOutOfRange at byte 9' port=65536
    expect 1 'PortOutOfRange at byte 9' port=99999x
    expect 1 'PortOutOfRange at byte 10' port=000001
    expect 1 'LowPortDenied at byte 5' port=1023
    expect 1 'LowPortDenied at byte 5' port=80
    expect 2 'usage: checked-config [--allow-low] port=NUMBER'
    expect 2 'usage: checked-config [--allow-low] port=NUMBER' --allow-low
    echo "Verified checked-config on $target"
done
