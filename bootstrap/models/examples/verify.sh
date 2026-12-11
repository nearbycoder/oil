#!/usr/bin/env bash
# Exercise both sides of each regression with the published compiler.
set -euo pipefail
cd "$(dirname "$0")"
case "$(uname -sm)" in
    'Linux x86_64') target=linux-x64 ;;
    'Linux aarch64') target=linux-arm64 ;;
    *) echo 'Need a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac
oil="../../seeds/oil-$target"
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT

require_output() {
    if ! grep -Fq -- "$1" "$d/out"; then
        echo "Missing output: $1" >&2
        cat "$d/out" >&2
        exit 1
    fi
}

run_model() {
    local expected=$1 status=0
    shift
    "$@" >"$d/out" 2>"$d/err" || status=$?
    if [[ $status != "$expected" || -s "$d/err" ]]; then
        echo "Expected exit $expected, got $status running $*" >&2
        cat "$d/out" "$d/err" >&2
        exit 1
    fi
    require_output '"schema":"oil.model.v1"'
    if [[ $expected == 1 ]]; then
        require_output '"ok":false'
        require_output '"failure":"mismatch"'
    else
        require_output '"ok":true'
    fi
}

replay() {
    local events=${3##*.}
    run_model "$1" "$2" --replay "$3"
    require_output "\"runs\":1,\"checkedSteps\":$((${#events} / 5)),\"replay\":\"$3\",\"trace\":["
}

verify_example() {
    local example=$1 name=$2 observed=$3 expected=$4
    local bug="$d/$example-bug" fixed="$d/$example-fixed"
    local original reduced original_events events i version token
    original=$(<"$example/original.token")
    reduced=$(<"$example/reduced.token")
    original_events=${original##*.}
    events=${reduced##*.}
    if [[ $reduced != "oil1.$name."* || ${#events} -ge ${#original_events} ]]; then
        echo "Expected a shorter replay token for $name" >&2
        exit 1
    fi
    for version in bug fixed; do
        "$oil" check "$example/$version.oil" "$example/model.oil"
        "$oil" model "$example/$version.oil" "$example/model.oil" \
            -o "$d/$example-$version" --target "$target"
    done

    # Regenerate both tokens twice, including the complete reduced trace.
    local args=(--seed 152 --runs 100 --steps 32)
    run_model 1 "$bug" "${args[@]}"
    require_output "\"model\":\"$name\""
    require_output "\"runs\":1,\"checkedSteps\":$((${#original_events} / 5)),\"seed\":\"152\",\"stepsPerRun\":32"
    require_output "\"originalReplay\":\"$original\",\"shrinkComplete\":true,\"replay\":\"$reduced\""
    cp "$d/out" "$d/failure"
    run_model 1 "$bug" "${args[@]}"
    cmp "$d/failure" "$d/out"

    for token in "$original" "$reduced"; do
        replay 1 "$bug" "$token"
        require_output "\"observed\":\"$observed\",\"expected\":\"$expected\"}],\"failure\":\"mismatch\"}"
        if [[ $token == "$reduced" ]]; then
            sed 's/.*"trace"://' "$d/failure" >"$d/trace"
            sed 's/.*"trace"://' "$d/out" | cmp "$d/trace" -
        fi
        replay 0 "$fixed" "$token"
        require_output "\"observed\":\"$expected\",\"expected\":\"$expected\"}]}"
    done

    # Deleting any one event, including its delay, must clear the failure.
    for ((i = 0; i < ${#events}; i += 5)); do
        replay 0 "$bug" "oil1.$name.${events:0:i}${events:i+5}"
    done
    run_model 0 "$fixed" "${args[@]}"
    require_output '"runs":100,"checkedSteps":3200,"seed":"152","stepsPerRun":32'
    run_model 0 "$fixed" --seed 152 --runs 4096 --steps 256
    require_output '"runs":4096,"checkedSteps":1048576,"seed":"152","stepsPerRun":256'
}

verify_example queue BoundedQueue 123 23
# Empty pop, fill, rejected push, pop, wrap around and drain.
printf -v queue_edges %s oil1.BoundedQueue. 00010 00000 01000 02000 00000 00010 00000 00010 00010 00010
replay 0 "$d/queue-fixed" "$queue_edges"
require_output '"observed":"231","expected":"231"'
require_output '"observed":"0","expected":"0"}]}'

verify_example timeout RequestTimeout 4 6
# Ignore a foreign reply. Accept at age 9, time out at 11, reuse at 10.
printf -v timeout_edges %s oil1.RequestTimeout. 00000 01018 00011 01000 00029 01012 00000 01029 01001
replay 0 "$d/timeout-fixed" "$timeout_edges"
require_output '"time":9,"actor":0,"action":1,"state":"3"'
require_output '"time":20,"actor":1,"action":1,"state":"6"'
require_output '"time":30,"actor":1,"action":0,"state":"402"'
echo "Verified queue and timeout failures, shrinking, replay and fixes on $target"
