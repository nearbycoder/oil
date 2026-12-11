#!/usr/bin/env bash
# Build and replay each regression using its target's own seed.
set -euo pipefail
if [[ -n ${QEMU_AARCH64:-} && "$QEMU_AARCH64" != /* ]]; then
    QEMU_AARCH64=$(command -v "$QEMU_AARCH64")
    [[ $QEMU_AARCH64 == /* ]] || QEMU_AARCH64=$PWD/$QEMU_AARCH64
fi
cd "$(dirname "$0")"
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT

fail() {
    echo "$*" >&2
    cat "$d/out" "$d/err" >&2
    exit 1
}

# Check both the exit code and the JSON result. An unexpected signal or
# invalid token is never evidence that the bug was reproduced.
run() {
    local wanted=$1 status=0
    shift
    "${emulator[@]}" "$@" >"$d/out" 2>"$d/err" || status=$?
    [[ $status == "$wanted" && ! -s $d/err ]] || fail "Exit $status for $*"
    output=$(<"$d/out")
    local ok=true
    if [[ $wanted == 1 ]]; then ok=false; fi
    [[ $output == "{\"schema\":\"oil.model.v1\",\"model\":\"$model\",\"ok\":$ok,"* ]] || fail "Unexpected model result for $*"
}

build() {
    local version=$1
    local sources=("$example/$version.oil" "$example/model.oil")
    if [[ -f $example/handlers.oil ]]; then sources=("$example/handlers.oil" "${sources[@]}"); fi
    "${emulator[@]}" "$compiler" check "${sources[@]}"
    "${emulator[@]}" "$compiler" model "${sources[@]}" -o "$d/$target-$example-$version"
}

# Compare the entire generated report, replay both schedules, and
# independently drop each remaining event and its delay.
regression() {
    local version=$1 reason=$2
    local bug="$d/$target-$example-$version"
    local report original reduced events i token
    build "$version"
    run 1 "$bug" --seed 152
    cmp "$example/$version.json" "$d/out"
    report=$output
    original=${report#*\"originalReplay\":\"}
    original=${original%%\"*}
    reduced=${report#*\"replay\":\"}
    reduced=${reduced%%\"*}
    [[ $report == *'"shrinkComplete":true'* && ${#original} -gt ${#reduced} ]] || fail "Expected a reduced schedule"
    for token in "$original" "$reduced"; do
        run 1 "$bug" --replay "$token"
        [[ $output == *"\"failure\":\"$reason\"}" ]] || fail "Wrong failure for $token"
        if [[ $token == "$reduced" ]]; then
            [[ ${output#*\"trace\":} == "${report#*\"trace\":}" ]] || fail "Trace changed on replay"
        fi
        run 0 "$fixed" --replay "$token"
    done
    events=${reduced##*.}
    for ((i = 0; i < ${#events}; i += 5)); do
        run 0 "$bug" --replay "oil1.$model.${events:0:i}${events:i+5}"
    done
}

# Check a hand-written schedule against an independent final observation.
replay() {
    local expected=$1
    shift
    local token
    printf -v token '%s' "oil1.$model." "$@"
    run 0 "$fixed" --replay "$token"
    [[ $output == *"\"observed\":\"$expected\",\"expected\":\"$expected\"}]}" ]] || fail "Expected $expected for $token"
}

repair() {
    example=$1
    model=$2
    fixed="$d/$target-$example-fixed"
    build fixed
    run 0 "$fixed" --seed 152 --runs 4096 --steps 256
    [[ $output == *'"checkedSteps":1048576,'* ]] || fail "Incomplete search"
}

verify() {
    target=$1
    shift
    emulator=("$@")
    compiler="../../seeds/oil-$target"

    repair cancellation CancelCallback
    regression bug mismatch
    # Ignore a late callback even if its slot has since been re-armed.
    replay 4 00000 00010 00020 00030
    replay 1 00000 00010 00020 00000 00030
    replay 5 00000 00010 00020 00000 00030 00010 00030 00030
    # Actor 0 cancels. Actor 1 receives just its own callback.
    replay 54 00000 01000 00010 01010 00020 01030 00030

    repair retry RetryBudget
    regression bug mismatch
    # Exhaust all 36 pairs of retry allowances and initial failure counts.
    local budget failures
    for budget in {0..5}; do
        for failures in {0..5}; do
            if (( failures <= budget )); then
                replay $((101 + failures)) "0${budget}000" "0${failures}010"
            else
                replay $((201 + budget)) "0${budget}000" "0${failures}010"
            fi
        done
    done
    # Execution without a budget, reset, repeated request, reconfiguration.
    replay 0 00010 05000 00020 00010
    replay 201 00000 01010 00010
    replay 106 00000 01010 05000 05010

    repair release ReleaseOnce
    regression duplicate invariant
    regression leak invariant
    # Only the owner can complete a request or finish its recovery.
    replay 11 00000 01010 01020 01030
    replay 13 00000 00020 01030 00010
    # Repeated recovery cannot close a reused handle or replay cleanup.
    replay 22 00000 00020 00030 01000 00030
    replay 20 00000 00010 01000 01020 01030 01030

    repair deadline InclusiveDeadline
    regression bug mismatch
    # Same-tick completion, one tick early, on time, and one tick late.
    replay 54 00000 00010
    replay 14 00000 00014
    replay 4 00000 00015
    replay 7 00000 00016
    # Different start times and owners. A foreign completion is ignored.
    replay 5 01009 00029 01011
    replay 6 02000 00029 02016
    replay 8 01000 00029 00012 01010
    "${emulator[@]}" "$compiler" build deadline/fixed.oil deadline/clock.oil -o "$d/$target-clock"
    "${emulator[@]}" "$d/$target-clock" >"$d/out" 2>"$d/err"
    [[ ! -s $d/err ]] || fail "Unexpected diagnostic from the clock example"
    printf '%s\n' 'ok 0' 'err 1' 'ok 9223372036854775807' 'err 1' 'err 2' 'err 17' | cmp - "$d/out"

    echo "Verified lifecycle regressions and repairs on $target"
}

case "$(uname -sm)" in
    'Linux x86_64')
        verify linux-x64
        if [[ -n ${QEMU_AARCH64:-} ]]; then verify linux-arm64 "$QEMU_AARCH64"; fi
        ;;
    'Linux aarch64') verify linux-arm64 ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
