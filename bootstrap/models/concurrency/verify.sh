#!/usr/bin/env bash
# Native tests and optional ARM64 runs. All scheduling runs in Oil.
set -euo pipefail
if [[ -n ${QEMU_AARCH64:-} && "$QEMU_AARCH64" != /* ]]; then
    QEMU_AARCH64=$(command -v "$QEMU_AARCH64")
    [[ $QEMU_AARCH64 == /* ]] || QEMU_AARCH64=$PWD/$QEMU_AARCH64
fi
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
if (( $# == 0 )); then
    set -- */model.oil
    set -- "${@%/model.oil}"
fi

fail() {
    echo "$name on $target: $*" >&2
    cat "$tmp/out" "$tmp/err" >&2
    exit 1
}

runner() {
    local want=$1 rc=0
    shift
    "${emulator[@]}" "$@" >"$tmp/out" 2>"$tmp/err" || rc=$?
    [[ $rc == "$want" && ! -s $tmp/err ]] || fail "expected $want, got $rc from $*"
    output=$(<"$tmp/out")
    local ok=true
    if [[ $want == 1 ]]; then ok=false; fi
    [[ $output == "{\"schema\":\"oil.model.v1\",\"model\":\"$model\",\"ok\":$ok,"* ]] || fail "unexpected result from $*"
}

replay() {
    local bug=$1 fixed=$2 report original reduced events token i expected
    runner 1 "$bug" --seed 152
    cmp "$name/failure.json" "$tmp/out"
    report=$output
    original=${report#*\"originalReplay\":\"}
    original=${original%%\"*}
    reduced=${report#*\"replay\":\"}
    reduced=${reduced%%\"*}
    [[ $report == *'"shrinkComplete":true'* ]] || fail "incomplete shrink"
    for token in "$original" "$reduced"; do
        runner 1 "$bug" --replay "$token"
        if [[ $token == "$reduced" ]]; then
            [[ ${output#*\"trace\":} == "${report#*\"trace\":}" ]] || fail "trace changed"
        fi
        runner 0 "$fixed" --replay "$token"
    done
    events=${reduced##*.}
    for ((i = 0; i < ${#events}; i += 5)); do
        runner 0 "$bug" --replay "oil1.$model.${events:0:i}${events:i+5}"
    done
    # Each remaining line is an expected final observation and its events.
    while read -r expected events; do
        [[ -z $expected || $expected == '#'* ]] && continue
        token="oil1.$model.${events// /}"
        runner 0 "$fixed" --replay "$token"
        [[ $output == *"\"observed\":\"$expected\",\"expected\":\"$expected\"}]}" ]] || fail "expected $expected for $token"
    done < <(tail -n +2 "$name/checks.txt")
}

explore() {
    local prefix=$1 depth delays minimum actions actors initial paths level
    local variant shortest exe rc token
    read -r depth delays minimum <"$name/checks.txt"
    read -r initial actions actors < <(awk '/^    (initial|actions|actors) / {printf "%d ", $2} END {print ""}' "$name/model.oil")
    (( depth > 0 && depth <= 10 && delays > 0 && delays <= 10 )) || fail "invalid search bounds"
    paths=1
    for ((level=0; level<depth; level++)); do
        paths=$((paths * actions * actors * delays))
        (( paths > 0 && paths <= 1000000 )) || fail "limit the exhaustive search to one million schedules"
    done
    # Reuse the exact transition functions, replacing the model declaration
    # with a bounded exhaustive driver. A failure produces a replay token.
    sed '/^model /,$d' "$name/model.oil" >"$tmp/transitions.oil"
    for variant in bug fixed; do
        shortest=false
        if [[ $variant == bug ]]; then shortest=true; fi
        printf 'fn main() -> unit needs {native,stdout} { explore("%s",%d,%d,%d,%d,%d,%s) }\n' \
            "$model" "$initial" "$actors" "$actions" "$delays" "$depth" "$shortest" >"$tmp/main.oil"
        exe="$prefix-$variant-exhaustive"
        "${emulator[@]}" "$compiler" build "${common[@]}" "$name/$variant.oil" "$tmp/transitions.oil" \
            explore.oil "$tmp/main.oil" -o "$exe"
        rc=0
        "${emulator[@]}" "$exe" >"$tmp/out" 2>"$tmp/err" || rc=$?
        [[ ! -s $tmp/err ]] || fail "bounded search error"
        if [[ $variant == bug ]]; then
            token=$(<"$tmp/out")
            [[ $rc == 1 && $token == "oil1.$model."* ]] || fail "missing bounded counterexample"
            runner 1 "$prefix-bug" --replay "$token"
            [[ $output == *"\"checkedSteps\":$minimum,\"replay\":\"$token\""* ]] || fail "unexpected shortest schedule"
            runner 0 "$prefix-fixed" --replay "$token"
        else
            [[ $rc == 0 && $(<"$tmp/out") == "$paths" ]] || fail "incomplete bounded search"
        fi
    done
    echo "$target  $model  $paths schedules of $depth events, 1,048,576 seeded steps, shortest failure $token"
}

verify() {
    local target=$1 name model compiler base variant
    shift
    local -a emulator=() common
    if [[ $target == linux-arm64 && $(uname -m) == x86_64 ]]; then emulator=("$QEMU_AARCH64"); fi
    compiler=../../seeds/oil-$target
    for name in "$@"; do
        [[ $name =~ ^[a-z]+$ && -f $name/model.oil ]] || { echo "No such example: $name" >&2; exit 2; }
        model=$(awk '/^model / {print $2}' "$name/model.oil")
        base="$tmp/$target-$name"
        common=()
        if [[ -f $name/helpers.oil ]]; then common+=("$name/helpers.oil"); fi
        for variant in bug fixed; do
            "${emulator[@]}" "$compiler" model "${common[@]}" "$name/$variant.oil" "$name/model.oil" -o "$base-$variant"
        done
        replay "$base-bug" "$base-fixed"
        runner 0 "$base-fixed" --seed 152 --runs 4096 --steps 256
        [[ $output == *'"checkedSteps":1048576,'* ]] || fail "incomplete seeded search"
        explore "$base"
    done
}

case "$(uname -sm)" in
    'Linux x86_64')
        verify linux-x64 "$@"
        if [[ -n ${QEMU_AARCH64:-} ]]; then verify linux-arm64 "$@"; fi
        ;;
    'Linux aarch64') verify linux-arm64 "$@" ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
