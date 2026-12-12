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
compiler="../../seeds/oil-$host"
sources=(failure.oil)

check_byte() {
    local expected=$1 status=$2 left=$3 right=$4 actual=0
    shift 4
    "$@" "$left" "$right" </dev/null >"$d/output" || actual=$?
    [[ $actual == "$status" ]]
    printf '%s\n' "$expected" | cmp - "$d/output"
}

verify() {
    local name=$1 target binary source=${2:-tests/$1.oil}
    local input=${3:-/dev/null}
    local -a run files=("${sources[@]}")
    if [[ $source != examples/* ]]; then files+=(tests/assert.oil); fi
    files+=("$source")
    for target in "$host" "$guest"; do
        binary="$d/$name-$target"
        "$compiler" build "${files[@]}" -o "$binary" --target "$target"
        if [[ -n $emulator ]]; then
            "$emulator" "../../seeds/oil-$guest" build "${files[@]}" -o "$binary-cross" --target "$target"
            cmp "$binary" "$binary-cross"
        fi
        if [[ $target == "$host" ]]; then
            run=("$binary")
        elif [[ -n $emulator ]]; then
            run=("$emulator" "$binary")
        else
            echo "Built $name for $guest. Set the guest emulator path to run it."
            continue
        fi
        if [[ $name == first-byte ]]; then
            check_byte 0 0 "$d/file" "$d/input" "${run[@]}"
            check_byte 97 0 "$d/empty" "$d/input" "${run[@]}"
            check_byte 0 0 "$d/missing" "$d/file" "${run[@]}"
            check_byte 'error 61' 1 "$d/empty" "$d/missing" "${run[@]}"
            check_byte 'error 2' 1 "$d/missing" "$d/empty" "${run[@]}"
        else
            "${run[@]}" "${@:4}" <"$input" >"$d/output"
            cmp /dev/null "$d/output"
        fi
        echo "Verified effect $name on $target"
    done
}
verify failure

sources+=(scope.oil)
verify scope

reject_effect() {
    local status=0
    printf '%s\n' "$1" >"$d/incomplete.oil"
    "$compiler" check --json "${sources[@]}" "$d/incomplete.oil" >"$d/check" || status=$?
    [[ $status == 2 ]]
    grep -Fq '"code":"effect"' "$d/check"
    grep -Fq 'incomplete.oil"' "$d/check"
}
reject_effect 'fn main()->unit needs{native}{let r=run(defer(fx_guard,1),1);}'
reject_effect 'fn main()->unit needs{clock}{let r=run(defer(fx_guard,1),1);}'

sources+=(schedule.oil)
python3 tests/schedule.py >"$d/schedule.oil"
verify schedule "$d/schedule.oil"

sources+=(retry.oil)
verify retry
reject_effect 'fn main()->unit{let r=fx_next(1,0);}'

sources+=(resource.oil)
printf '\0\377\nP' >"$d/file"
printf abcd >"$d/input"
verify resource tests/resource.oil "$d/input" "$d/file" "$d/missing"
reject_effect 'fn main()->unit needs{native,fs}{let r=run(defer(fx_input_open,0),"a");}'
reject_effect 'fn main()->unit needs{native,stdin}{let r=fx_input_close(1,ok(0));}'

sources+=(race.oil)
verify race
verify race_input tests/race_input.oil "$d/input" "$d/file"
reject_effect 'fn main()->unit{let r=fx_race_join(1);}'
: >"$d/empty"
verify first-byte examples/first-byte.oil

examples/stream-crc/verify.sh
