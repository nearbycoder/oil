#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
seeds=${1:-"$here/../../seeds"}
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Every valid combination of room, kind and value, including embedded NULs.
for room in {1..15}; do
    for value in {0..100}; do
        printf -v frame '\\x%02x\\x01\\x%02x\\x%02x' "$room" "$value" "$((room ^ 1 ^ value))"
        printf '%b' "$frame"
        topic=log
        if ((value >= 80)); then topic=alert; fi
        printf '%s/%d/humidity %d\n' "$topic" "$room" "$value" >&3
    done
    for value in 0 1; do
        printf -v frame '\\x%02x\\x02\\x%02x\\x%02x' "$room" "$value" "$((room ^ 2 ^ value))"
        printf '%b' "$frame"
    done
    printf 'log/%d/door closed\nalert/%d/door open\n' "$room" "$room" >&3
done >"$tmp/all" 3>"$tmp/all.out"

verify_files() {
    local name=$1 expected=$2 input=$3 output=$4 errors=$5 status=0
    timeout 10 "${run[@]}" <"$input" >"$tmp/out" 2>"$tmp/err" || status=$?
    if [[ $status != "$expected" ]] || ! diff -u "$output" "$tmp/out" || ! diff -u "$errors" "$tmp/err"; then
        echo "$target $name exited $status, expected $expected" >&2
        cat "$tmp/err" >&2
        exit 1
    fi
}

verify_invalid() {
    printf '%b' "$2" >"$tmp/input"
    printf '%b' "${4:-}" >"$tmp/output"
    printf '%s\n' "$3" >"$tmp/errors"
    verify_files "$1" 1 "$tmp/input" "$tmp/output" "$tmp/errors"
}

# Hold back the check byte and then keep stdin open until the reply arrives.
verify_live() {
    coproc { timeout 10 "${run[@]}" 2>"$tmp/live.err"; }
    local pid=$COPROC_PID input=${COPROC[1]} output=${COPROC[0]} line
    printf '\x03\x01\x50' >&"$input"
    if IFS= read -r -t 0.1 -u "$output" line || [[ -n $line ]]; then
        echo "$target emitted a partial frame" >&2
        exit 1
    fi
    printf '\x52' >&"$input"
    if ! IFS= read -r -t 5 -u "$output" line || [[ $line != 'alert/3/humidity 80' ]]; then
        echo "$target failed to route a split frame before EOF" >&2
        exit 1
    fi
    exec {input}>&-
    wait "$pid"
    [[ ! -s "$tmp/live.err" ]]
}

"$seeds/oil-$host" check "$here/main.oil"
if [[ -n $emulator ]]; then "$emulator" "$seeds/oil-$guest" check "$here/main.oil"; fi
for target in "$host" "$guest"; do
    "$seeds/oil-$host" build "$here/main.oil" -o "$tmp/$target" --target "$target"
    if [[ -n $emulator ]]; then
        "$emulator" "$seeds/oil-$guest" build "$here/main.oil" -o "$tmp/$target.cross" --target "$target"
        cmp "$tmp/$target" "$tmp/$target.cross"
    fi
    if [[ $target == "$host" ]]; then
        run=("$tmp/$target")
    elif [[ -n $emulator ]]; then
        run=("$emulator" "$tmp/$target")
    else
        echo "Built $guest. Set the guest QEMU path to compare seeds and run it."
        exit 0
    fi
    verify_files empty 0 /dev/null /dev/null /dev/null
    verify_files valid 0 "$tmp/all" "$tmp/all.out" /dev/null
    verify_live
    verify_invalid check '\x00\x00\x00\xff' 'bad check byte 255'
    verify_invalid low '\x00\x01\x00\x01' 'invalid room 0'
    verify_invalid high '\x10\x02\x00\x12' 'invalid room 16'
    verify_invalid kind '\x01\xff\x00\xfe' 'unknown reading 255'
    verify_invalid humidity '\x01\x01\x65\x65' 'invalid humidity 101'
    verify_invalid door '\x03\x02\x02\x03' 'invalid door state 2'
    verify_invalid truncated1 '\x03' 'incomplete frame, bytes received 1'
    verify_invalid truncated2 '\x03\x01' 'incomplete frame, bytes received 2'
    verify_invalid truncated3 '\x03\x01\x50' 'incomplete frame, bytes received 3'
    verify_invalid stop '\x03\x01\x4f\x4d\x01\x01\x64\x65\x03\x01\x50\x52' \
        'bad check byte 101' 'log/3/humidity 79\n'
    printf 'stdin error 21\n' >"$tmp/read.err"
    verify_files directory 2 "$tmp" /dev/null "$tmp/read.err"
    if [[ -c /dev/full ]]; then
        status=0
        timeout 10 "${run[@]}" <"$tmp/all" >/dev/full 2>"$tmp/err" || status=$?
        [[ $status == 2 && ! -s "$tmp/err" ]]
    fi
    echo "Verified 1545 valid frames, short reads and errors on $target"
done
