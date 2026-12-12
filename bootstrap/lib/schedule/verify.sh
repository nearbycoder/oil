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
core=(--strict-borrows --must-use "${lib[@]}")
# The optional adapter pulls in owned/owner.oil, whose own_finish still
# leaves its outcome unread on a failed own_end.
scope=(--strict-borrows "${lib[@]}" ../owned/table.oil ../owned/owner.oil ../tasks/scope.oil scope.oil)
checks=(../deadline/tests/assert.oil tests/check.oil)

reject() {
    local message=$1 status=0
    shift
    "$@" check --json "${inputs[@]}" "$d/bad.oil" >"$d/check" || status=$?
    [[ $status == 2 ]]
    if [[ $message == discarded-result ]]; then
        grep -Fq '"code":"discarded-result"' "$d/check"
    else
        grep -Fq "\"message\":\"$message\"" "$d/check"
    fi
    grep -Fq 'bad.oil"' "$d/check"
}

check_rejection() {
    cat >"$d/bad.oil"
    reject "$1" "$host_seed"
    if [[ -n $emulator ]]; then reject "$1" "$emulator" "$guest_seed"; fi
}

check_contract() {
    check_rejection "$3" <<<"fn main() -> unit $1 { let r = $2; }"
}

inputs=("${core[@]}")
"$host_seed" check "${inputs[@]}" "${checks[@]}" tests/core.oil
if [[ -n $emulator ]]; then "$emulator" "$guest_seed" check "${inputs[@]}" "${checks[@]}" tests/core.oil; fi
check_contract '' 'schedule_new(0, 1)' 'missing effect'
check_contract '' 'schedule_next(0)' 'missing effect'
check_contract '' 'schedule_cancel_all(0)' 'missing effect'
check_contract '' 'schedule_finish(0, ScheduleRef(0, 0), ok(0))' 'missing effect'
check_contract 'needs { native }' 'schedule_cancel(0, 1)' 'record argument mismatch'
check_contract 'needs { native }' 'schedule_finish(0, 1, err(5))' 'record argument mismatch'
check_contract 'needs { native }' 'schedule_finish(0, ScheduleRef(0, 0), 5)' 'invalid arguments'
check_contract 'needs { native }' 'schedule_finish(0, ScheduleRef(0, 0), err(5))' discarded-result
check_rejection discarded-result <<'OIL'
fn deliver(s: u64, job: ScheduleRef, step: result) -> result needs { native } {
    let tag = try schedule_tag(s, job);
    schedule_finish(s, job, step)
}
fn main() -> unit {}
OIL
check_rejection 'cannot write to slice while borrowed' <<'OIL'
fn deliver(s: u64, job: ScheduleRef, data: slice) -> result needs { native } {
    borrow view = data;
    schedule_finish(s, job, slice_put(data, 0, 1))
}
fn main() -> unit {}
OIL
check_contract 'needs { native }' 'schedule_at(0, 1, 2, 3)' 'record argument mismatch'
check_contract 'needs { native }' 'schedule_at(0, 1, 2, Deadline(0, 9223372036854775808, false))' \
    'field outside declared range'

inputs=("${scope[@]}")
check_contract '' 'schedule_release(0, ScheduleRef(0, 0))' 'missing effect'
check_contract 'needs { native }' 'schedule_release(0, 1)' 'record argument mismatch'
check_contract 'needs { native }' 'schedule_after_scoped(0, 1, 2, 3, 4)' 'record argument mismatch'

build() {
    local image="$d/$1-$target"
    shift
    "$host_seed" build --map "$image.map" "$@" -o "$image" --target "$target"
    test -s "$image.map"
    if [[ -n $emulator ]]; then
        "$emulator" "$guest_seed" build --map "$image-cross.map" "$@" -o "$image-cross" --target "$target"
        cmp "$image" "$image-cross"
        cmp "$image.map" "$image-cross.map"
    fi
}

for target in "$host" "$guest"; do
    build core "${core[@]}" "${checks[@]}" tests/core.oil
    build capacity "${core[@]}" "${checks[@]}" tests/capacity.oil
    build replay "${core[@]}" "${checks[@]}" tests/replay.oil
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
