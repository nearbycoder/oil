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
host_seed="../../seeds/oil-$host"
guest_seed="../../seeds/oil-$guest"
lib=(../tasks/tasks.oil ../deadline/deadline.oil schedule.oil)
scope=(../owned/table.oil ../owned/owner.oil ../tasks/scope.oil scope.oil)
checks=(../deadline/tests/assert.oil tests/check.oil)

reject() {
    local message=$1 status=0
    shift
    "$@" check --strict-borrows --json "${lib[@]}" "${scope[@]}" "$d/bad.oil" >"$d/check" || status=$?
    [[ $status == 2 ]]
    grep -Fq "\"message\":\"$message\"" "$d/check"
    grep -Fq 'bad.oil"' "$d/check"
}

check_contract() {
    printf 'fn main() -> unit %s { let r = %s; }\n' "$1" "$2" >"$d/bad.oil"
    reject "$3" "$host_seed"
    if [[ -n $emulator ]]; then reject "$3" "$emulator" "$guest_seed"; fi
}

check_contract '' 'schedule_new(0, 1)' 'missing effect'
check_contract '' 'schedule_next(0)' 'missing effect'
check_contract '' 'schedule_cancel_all(0)' 'missing effect'
check_contract '' 'schedule_release(0, ScheduleRef(0, 0))' 'missing effect'
check_contract 'needs { native }' 'schedule_cancel(0, 1)' 'record argument mismatch'
check_contract 'needs { native }' 'schedule_release(0, 1)' 'record argument mismatch'
check_contract 'needs { native }' 'schedule_after_scoped(0, 1, 2, 3, 4)' 'record argument mismatch'
check_contract 'needs { native }' 'schedule_at(0, 1, 2, 3)' 'record argument mismatch'
check_contract 'needs { native }' 'schedule_at(0, 1, 2, Deadline(0, 9223372036854775808, false))' \
    'field outside declared range'

build() {
    local image="$d/$1-$target"
    shift
    "$host_seed" build --strict-borrows --map "$image.map" "${lib[@]}" "$@" -o "$image" --target "$target"
    test -s "$image.map"
    if [[ -n $emulator ]]; then
        "$emulator" "$guest_seed" build --strict-borrows --map "$image-cross.map" \
            "${lib[@]}" "$@" -o "$image-cross" --target "$target"
        cmp "$image" "$image-cross"
        cmp "$image.map" "$image-cross.map"
    fi
}

for target in "$host" "$guest"; do
    build core "${checks[@]}" tests/core.oil
    build capacity "${checks[@]}" tests/capacity.oil
    build replay "${checks[@]}" tests/replay.oil
    build group "${scope[@]}" "${checks[@]}" tests/group.oil
    build replicas "${scope[@]}" ../codec/common.oil ../codec/checksum.oil example.oil
    runner=()
    if [[ $target == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $guest. Set the guest emulator path to run it and compare both seeds."
            continue
        fi
        runner=("$emulator")
    fi
    for program in core capacity replay group replicas; do
        "${runner[@]}" "$d/$program-$target" | cmp /dev/null -
    done
    echo "Verified 419,428 expiries and cancellations, 10,000 fair turns, 49,152 calendar polls, scoped releases and replicas on $target"
done
if [[ -n $emulator ]]; then echo 'Both seeds produced identical images and maps for each target.'; fi
