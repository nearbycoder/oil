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
seed="../../seeds/oil-$host"
other=("$emulator" "../../seeds/oil-$guest")
flags=(--strict-borrows --must-use)

reject() {
    local source=$1 message=$2 status=0
    shift 2
    echo "$source fn main() -> unit {}" > "$d/reject.oil"
    "$@" check --json "${flags[@]}" statistics.oil "$d/reject.oil" > "$d/log" || status=$?
    [[ $status == 2 ]]
    grep -Fq 'reject.oil"' "$d/log"
    grep -Fq "\"message\":\"$message" "$d/log"
}

contracts() {
    "$@" check "${flags[@]}" statistics.oil tests/probe.oil
    "$@" check "${flags[@]}" statistics.oil clock.oil
    reject 'fn bad()->Stats{Stats(9000000001,0,0,0)}' 'field outside declared range' "$@"
    reject 'fn bad()->Stats{Stats(1,-9000000000000001,0,0)}' 'field outside declared range' "$@"
    reject 'fn bad(s:Stats)->i64{s.total * 1025}' 'possible i64 overflow' "$@"
    reject 'fn bad(s:Stats)->i64{s.total / s.count}' 'possible division by zero' "$@"
    reject 'fn bad(x:u64)->result<Stats,u64>{stats_push(stats_empty(),x)}' 'expected i64 argument' "$@"
    reject 'fn bad()->unit{let s=stats_push(stats_empty(),1);}' 'discarded result' "$@"
}

build() {
    local image="$d/$1-$2" target=$2 source=$3
    "$seed" build "${flags[@]}" --map "$image.map" statistics.oil "$source" -o "$image" --target "$target"
    if [[ -n $emulator ]]; then
        "${other[@]}" build "${flags[@]}" --map "$image.cross.map" statistics.oil "$source" \
            -o "$image.cross" --target "$target"
        cmp "$image" "$image.cross"
        cmp "$image.map" "$image.cross.map"
    fi
}

contracts "$seed"
if [[ -n $emulator ]]; then contracts "${other[@]}"; fi
for target in "$host" "$guest"; do
    build probe "$target" tests/probe.oil
    build clock "$target" clock.oil
    runner=()
    if [[ $target == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $guest. Set the guest emulator path to run it and compare both seeds."
            continue
        fi
        runner=("$emulator")
    fi
    echo "Checking signed statistics on $target"
    python3 -IB tests/oracle.py "$d/probe-$target" "$d/clock-$target" "${runner[@]}"
done
if [[ -n $emulator ]]; then echo 'Both seeds emitted identical images and maps per target.'; fi
