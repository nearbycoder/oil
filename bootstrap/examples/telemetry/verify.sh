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

verify_files() {
    local name=$1 expected=$2 input=$3 output=$4 errors=$5 status=0
    timeout 10 "${run[@]}" <"$input" >"$tmp/out" 2>"$tmp/err" || status=$?
    if [[ $status != "$expected" ]] || ! diff -u "$output" "$tmp/out" || ! diff -u "$errors" "$tmp/err"; then
        echo "$target $name exited $status, expected $expected" >&2
        cat "$tmp/out" "$tmp/err" >&2
        exit 1
    fi
}

verify_text() {
    printf '%b' "$3" >"$tmp/input"
    printf '%b' "$4" >"$tmp/output"
    printf '%b' "$5" >"$tmp/errors"
    verify_files "$1" "$2" "$tmp/input" "$tmp/output" "$tmp/errors"
}

# Keep stdin open until the heartbeat response arrives.
verify_live() {
    coproc { timeout 10 "${run[@]}" 2>"$tmp/live.err"; }
    local pid=$COPROC_PID input=${COPROC[1]} output=${COPROC[0]} line
    printf 'R,5,13,1\nH,6\n' >&"$input"
    if ! IFS= read -r -t 5 -u "$output" line || [[ $line != '6,1,0,13,13' ]]; then
        echo "$target failed to report the heartbeat before EOF" >&2
        exit 1
    fi
    exec {input}>&-
    wait "$pid"
    [[ ! -s "$tmp/live.err" ]]
}

verify_delta() {
    local expected=$1 output=$2 error=$3 status=0
    shift 3
    timeout 10 "${delta[@]}" "$@" >"$tmp/delta.out" 2>"$tmp/delta.err" || status=$?
    if [[ $status != "$expected" ]] ||
        ! diff -u <(printf '%b' "$output") "$tmp/delta.out" ||
        ! diff -u <(printf '%b' "$error") "$tmp/delta.err"; then
        echo "$target deltas $* exited $status, expected $expected" >&2
        exit 1
    fi
}

verify_deltas() {
    # Use the streaming program's actual count and mean columns.
    local fields=() time count failed mean peak
    timeout 10 "${run[@]}" <"$here/requests.csv" >"$tmp/windows"
    while IFS=, read -r time count failed mean peak; do
        fields+=("$count" "$mean")
    done <"$tmp/windows"
    verify_delta 0 "$(<"$here/deltas/requests.out")\n" '' "${fields[@]}"
    verify_delta 0 'windows 1\nmin delta ms 37\nmax delta ms 37\nmean delta us 37000\n' '' --busy "${fields[@]}"
    verify_delta 0 'windows 1\nmin delta ms -20\nmax delta ms -20\nmean delta us -20000\n' '' 1 0
    verify_delta 0 'windows 1\nmin delta ms 0\nmax delta ms 0\nmean delta us 0\n' '' "$max" 20
    verify_delta 0 'windows 3\nmin delta ms -100\nmax delta ms 999980\nmean delta us 666619667\n' '' 1 1000000 1 999999 1 0
    verify_delta 0 'no matching windows\n' '' 0 0
    verify_delta 0 'no matching windows\n' '' --busy 2 11 1 23
    verify_delta 1 '' 'expected COUNT MEAN_MS pairs, got fields 0\n'
    verify_delta 1 '' 'expected COUNT MEAN_MS pairs, got fields 3\n' 1 12 2
    verify_delta 1 '' 'invalid request count at window 0\n' 18446744073709551616 0
    verify_delta 1 '' 'invalid mean at window 1\n' 1 12 2 -1
    verify_delta 1 '' 'invalid mean at window 0\n' --busy 2 1000001
    verify_delta 1 '' 'nonzero mean for empty window 1\n' 1 12 0 5
    verify_delta 1 '' 'missing budget for window 3\n' "${fields[@]}" 0 0
}

# A pair is 18 bytes, so the 4 KiB reads split records.
for ((i=0; i<750; i++)); do printf 'R,11,2,1\nR,11,7,0\n'; done >"$tmp/many"
printf '11,1500,750,4,7\n' >"$tmp/many.out"
printf 'stdin error 21\n' >"$tmp/directory.err"
printf -v full 'H,%062d' 3
max=18446744073709551615

"$seeds/oil-$host" check "$here/main.oil"
OIL_SEED="$seeds/oil-$host" "$here/deltas/lower.sh" >"$tmp/deltas.oil"
strict=(--strict-borrows --must-use)
"$seeds/oil-$host" check "${strict[@]}" "$tmp/deltas.oil"
for target in "$host" "$guest"; do
    "$seeds/oil-$host" build "$here/main.oil" -o "$tmp/$target" --target "$target"
    build_delta=(build "${strict[@]}" "$tmp/deltas.oil")
    "$seeds/oil-$host" "${build_delta[@]}" -o "$tmp/$target.delta" --target "$target"
    if [[ -n $emulator ]]; then
        "$emulator" "$seeds/oil-$guest" build "$here/main.oil" -o "$tmp/$target.cross" --target "$target"
        cmp "$tmp/$target" "$tmp/$target.cross"
        "$emulator" "$seeds/oil-$guest" "${build_delta[@]}" -o "$tmp/$target.delta.cross" --target "$target"
        cmp "$tmp/$target.delta" "$tmp/$target.delta.cross"
    fi
    if [[ $target == "$host" ]]; then
        run=("$tmp/$target")
        delta=("$tmp/$target.delta")
    elif [[ -n $emulator ]]; then
        run=("$emulator" "$tmp/$target")
        delta=("$emulator" "$tmp/$target.delta")
    else
        echo "Built $guest. Set the guest QEMU path to run it and compare both seeds."
        exit 0
    fi
    verify_live
    verify_files requests 0 "$here/requests.csv" "$here/requests.out" /dev/null
    verify_files late 1 "$here/late.csv" "$here/late.out" "$here/late.err"
    verify_files refills 0 "$tmp/many" "$tmp/many.out" /dev/null
    verify_files directory 2 "$tmp" /dev/null "$tmp/directory.err"
    verify_text empty 0 '' '' ''
    verify_text last 0 'R,0,17,0' '0,1,1,17,17\n' ''
    verify_text maximum 0 "R,$max,$max,1\nH,$max" "$max,1,0,$max,$max\n" ''
    verify_text full 0 "$full\n" '3,0,0,0,0\n' ''
    verify_text oversized 1 "${full}0" '' '64-byte limit exceeded on line 1\n'
    verify_text blank 1 '\n' '' 'expected R or H event on line 1\n'
    verify_text unknown 1 'X,12\n' '' 'expected R or H event on line 1\n'
    verify_text short 1 'R' '' 'expected R or H event on line 1\n'
    verify_text missing 1 'R,2\n' '' 'expected decimal on line 1\n'
    verify_text nul 1 'R,1,4,1\nH,1\0\n' '' 'expected decimal on line 2\n'
    verify_text flag 1 'R,2,15,2\n' '' 'expected success flag 0 or 1 on line 1\n'
    verify_text extra 1 'R,2,15,0,1\n' '' 'expected success flag 0 or 1 on line 1\n'
    verify_text older 1 'R,2,3,1\nH,1\n' '' 'timestamp went backwards on line 2\n'
    verify_text overflow 1 'H,18446744073709551616\n' '' 'integer overflow on line 1\n'
    verify_text sum 1 "R,1,$max,1\nR,2,1,1\n" '' 'integer overflow on line 2\n'
    verify_deltas
    echo "Verified telemetry on $target"
done
