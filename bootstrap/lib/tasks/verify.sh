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
host_seed="../../seeds/oil-$host"
guest_seed="../../seeds/oil-$guest"
core=(--strict-borrows --must-use tasks.oil)
# The optional adapter pulls in owned/owner.oil, whose own_finish still
# leaves its outcome unread on a failed own_end.
scope=(--strict-borrows tasks.oil ../owned/table.oil ../owned/owner.oil scope.oil)
suite_sources=(tests/tasks.oil tests/replay.oil tests/main.oil)

reject_caller() {
    local expected=$1 status=0
    shift
    "$@" check --json "${inputs[@]}" "$d/bad.oil" >"$d/check" || status=$?
    [[ $status == 2 ]]
    if [[ $expected == discarded-result ]]; then
        grep -Fq '"code":"discarded-result"' "$d/check"
    else
        grep -Fq "\"message\":\"$expected\"" "$d/check"
    fi
    if [[ $expected == 'missing effect' ]]; then grep -Fq '"code":"effect"' "$d/check"; fi
    grep -Fq 'bad.oil"' "$d/check"
}
check_rejection() {
    cat >"$d/bad.oil"
    reject_caller "$1" "$host_seed"
    if [[ -n $emulator ]]; then reject_caller "$1" "$emulator" "$guest_seed"; fi
}
check_contract() {
    check_rejection "$3" <<<"fn main() -> unit needs { $1 } { let r = $2; }"
}
inputs=("${core[@]}")
"$host_seed" check "${inputs[@]}" "${suite_sources[@]}"
if [[ -n $emulator ]]; then "$emulator" "$guest_seed" check "${inputs[@]}" "${suite_sources[@]}"; fi
check_contract stdout 'task_group(0, 1)' 'missing effect'
check_contract stdout 'task_next_until(0, 1, 2)' 'missing effect'
check_contract stdout 'task_finish(0, 1, ok(0))' 'missing effect'
check_contract native 'task_finish(0, 1, 5)' 'invalid arguments'
check_contract native 'task_finish(0, 1, err(5))' discarded-result
check_rejection discarded-result <<'OIL'
fn deliver(g: u64, t: u64, step: result) -> result needs { native } {
    let state = try task_state(g, t);
    task_finish(g, t, step)
}
fn main() -> unit {}
OIL
check_rejection 'cannot write to slice while borrowed' <<'OIL'
fn deliver(g: u64, t: u64, data: slice) -> result needs { native } {
    borrow view = data;
    task_finish(g, t, slice_put(data, 0, 1))
}
fn main() -> unit {}
OIL

inputs=("${scope[@]}")
check_contract stdout 'task_join_scoped(0, 1)' 'missing effect'
check_contract native 'task_borrow(0, 1, 2, 0)' 'invalid arguments'

build_program() {
    local target=$1 binary=$2
    shift 2
    "$host_seed" build --map "$binary.map" "$@" -o "$binary" --target "$target"
    test -s "$binary.map"
    if [[ -n $emulator ]]; then
        "$emulator" "$guest_seed" build --map "$binary-cross.map" "$@" -o "$binary-cross" --target "$target"
        cmp "$binary" "$binary-cross"
        cmp "$binary.map" "$binary-cross.map"
    fi
}

check_scan() {
    local expected_status=$1 output=$2 status=0
    shift 2
    "${runner[@]}" "$scan" "$@" >"$d/output" || status=$?
    if [[ $status != "$expected_status" ]]; then
        echo "Expected exit $expected_status, got $status for $*" >&2
        exit 1
    fi
    if [[ -z $output ]]; then
        cmp /dev/null "$d/output"
    else
        printf '%s\n' "$output" | cmp - "$d/output"
    fi
}

: >"$d/empty"
printf 'abc\377' >"$d/text"
printf '\0' >"$d/zero"
printf 'a\0z' >"$d/one"
printf '%4095s\0' '' >"$d/edge"
printf '%4096s\0' '' >"$d/next"
printf '%4096s\0\0' '' >"$d/tie"
printf '%262143s\0' '' >"$d/last"
printf '%262145s' '' >"$d/oversize"

for target in "$host" "$guest"; do
    suite="$d/suite-$target"
    scoped="$d/scoped-$target"
    lookup="$d/lookup-$target"
    scan="$d/first-zero-$target"
    build_program "$target" "$suite" "${core[@]}" "${suite_sources[@]}"
    build_program "$target" "$scan" "${core[@]}" examples/first-zero.oil
    build_program "$target" "$scoped" "${scope[@]}" tests/tasks.oil tests/scope.oil
    build_program "$target" "$lookup" "${scope[@]}" examples/lookup.oil
    runner=()
    if [[ $target == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $guest. Set the guest emulator path to execute and compare both seeds."
            continue
        fi
        runner=("$emulator")
    fi
    "${runner[@]}" "$suite" >"$d/output"
    cmp /dev/null "$d/output"
    "${runner[@]}" "$scoped" >"$d/output"
    cmp /dev/null "$d/output"
    "${runner[@]}" "$lookup" >"$d/output"
    printf 'value 17\nerror 5\ncancelled 110\n' | cmp - "$d/output"
    check_scan 1 '' "$d/empty" "$d/text"
    check_scan 0 "$d/zero 0" "$d/one" "$d/zero"
    check_scan 0 "$d/edge 4095" "$d/next" "$d/edge" "$d/last"
    check_scan 0 "$d/next 4096" "$d/last" "$d/next" "$d/tie"
    check_scan 0 "$d/tie 4096" "$d/tie" "$d/next"
    check_scan 0 "$d/last 262143" "$d/empty" "$d/text" "$d/text" "$d/text" \
        "$d/empty" "$d/empty" "$d/text" "$d/last"
    check_scan 2 "$d/missing error 2" "$d/zero" "$d/missing" "$d/text"
    check_scan 2 "$d/oversize error 27" "$d/oversize"
    check_scan 2 '' 2>"$d/diagnostic"
    printf 'expected 1 to 8 files, got 0\n' | cmp - "$d/diagnostic"
    check_scan 2 '' {1..9} 2>"$d/diagnostic"
    printf 'expected 1 to 8 files, got 9\n' | cmp - "$d/diagnostic"
    echo "Verified task groups, scoped cleanup, replay and first-zero on $target"
done
if [[ -n $emulator ]]; then echo 'Both seeds produced identical images and maps for each target.'; fi
