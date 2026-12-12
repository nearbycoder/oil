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

verify() {
    local name=$1 target binary source=${2:-tests/$1.oil}
    local input=${3:-/dev/null}
    local -a run
    for target in "$host" "$guest"; do
        binary="$d/$name-$target"
        "$compiler" build "${sources[@]}" tests/assert.oil "$source" -o "$binary" --target "$target"
        if [[ $target == "$host" ]]; then
            run=("$binary")
        elif [[ -n $emulator ]]; then
            run=("$emulator" "$binary")
        else
            echo "Built $name for $guest. Set the guest emulator path to run it."
            continue
        fi
        "${run[@]}" "${@:4}" <"$input" >"$d/output"
        cmp /dev/null "$d/output"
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

examples/stream-crc/verify.sh
