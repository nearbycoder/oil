#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
export LC_ALL=C
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
sources=(../../lib/streams/{page,input,records}.oil ../../lib/utf8/{codec,validate,packed,packed_scan}.oil
         ../../lib/tasks/tasks.oil ../../lib/channel/channel.oil main.oil)

# Each case supplies exact stdin, stdout, stderr and status. Limit a stalled
# dispatch loop so a missing wakeup cannot hang the suite.
check_case() {
    local name=$1 status=$2 input=$3 output=$4 errors=$5 actual=0
    shift 5
    printf '%b' "$input" > "$d/input"
    printf '%b' "$output" > "$d/output"
    printf '%b' "$errors" > "$d/errors"
    timeout 15 "${run[@]}" "$@" < "$d/input" > "$d/out" 2> "$d/err" || actual=$?
    if [[ $actual != "$status" ]] || ! diff -u "$d/output" "$d/out" || ! diff -u "$d/errors" "$d/err"; then
        echo "$target $name exited $actual (expected $status)" >&2
        cat "$d/err" >&2
        exit 1
    fi
}

printf -v full '%1024s' ''
printf -v many '%s\n' {1..5000}
for target in "$host" "$guest"; do
    binary="$d/workers-$target"
    "../../seeds/oil-$host" build "${sources[@]}" -o "$binary" --target "$target"
    if [[ -n $emulator ]]; then
        "$emulator" "../../seeds/oil-$guest" build "${sources[@]}" -o "$binary-cross" --target "$target"
        cmp "$binary" "$binary-cross"
    fi
    if [[ $target == "$host" ]]; then
        run=("$binary")
    elif [[ -n $emulator ]]; then
        run=("$emulator" "$binary")
    else
        echo "Compiled $guest. Set the guest QEMU path for execution and cross-seed checks."
        continue
    fi
    check_case empty 0 '' '0\n' ''
    check_case scalars 0 'A\0☃🌻\n\n123\n' '4\n' ''
    check_case refills 0 "${many}longest" '7\n' ''
    check_case slots 0 'a\n☃🌻\n\nhi\n3\nlatte' 'paused at byte 11
worker 1 at byte 0
worker 2 at byte 2
paused at byte 16
worker 1 at byte 10
worker 2 at byte 11
closed with 2
joined 0 ok 0
worker 1 at byte 14
worker 2 at byte 16
joined 1 ok 1
joined 2 ok 5
5
' '' --trace
    check_case bytes 0 "${full}\n${full}\nx\n" 'paused at byte 2050
worker 1 at byte 0
worker 2 at byte 1025
closed with 1
joined 0 ok 0
worker 1 at byte 2050
joined 2 ok 1024
joined 1 ok 1024
1024
' '' --trace
    # Malformed input fails a worker while its sibling is ready and the
    # reader is parked. Replay the same schedule and verify every join.
    for replay in 1 2; do
        check_case "cancel-$replay" 2 'Ö\xff\none\ntwo\nthree\n' 'paused at byte 12
worker 1 at byte 0
joined 1 failed 84
dropped 2
joined 2 cancelled 84
joined 0 cancelled 84
' 'invalid UTF-8 at byte 2\n' --trace
    done
    check_case drain 2 'A\n\xff\nb\n' 'closed with 3
joined 0 ok 0
worker 1 at byte 0
worker 2 at byte 2
joined 2 failed 84
dropped 1
joined 1 cancelled 84
' 'invalid UTF-8 at byte 2\n' --trace
    check_case reader 2 "a\n${full}x\n" 'joined 0 failed 3
dropped 1
joined 2 cancelled 3
joined 1 cancelled 3
' 'oversized line at byte 2\n' --trace
    check_case truncated 2 'good\nx\xe2\x98' '' 'invalid UTF-8 at byte 6\n'
    check_case usage 2 '' '' 'usage: workers [--trace]\n' --invalid
    echo "Verified workers on $target"
done
