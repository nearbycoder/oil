#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if (( $# > 1 )) || [[ $# == 1 && $1 != --clock ]]; then
    echo "usage: $0 [--clock]" >&2
    exit 2
fi
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
host_seed="../../seeds/oil-$host"
guest_seed="../../seeds/oil-$guest"

reject() {
    local code=$1 status=0
    shift
    "$@" check --json deadline.oil clock.oil "$d/bad.oil" >"$d/check" || status=$?
    [[ $status == 2 ]]
    grep -Fq "\"code\":\"$code\"" "$d/check"
    grep -Fq 'bad.oil"' "$d/check"
}

check_contract() {
    printf 'fn main() -> unit { let d = %s; }\n' "$2" >"$d/bad.oil"
    reject "$1" "$host_seed"
    if [[ -n $emulator ]]; then reject "$1" "$emulator" "$guest_seed"; fi
}

check_contract effect 'deadline_start(1)'
check_contract effect 'deadline_sample(Deadline(0, 1, false))'
check_contract range 'Deadline(9223372036854775808, 0, false)'
check_contract range 'Deadline(0, 9223372036854775808, false)'

build() {
    local image=$1
    shift
    "$host_seed" build deadline.oil "$@" -o "$image" --target "$target"
    if [[ -n $emulator ]]; then
        "$emulator" "$guest_seed" build deadline.oil "$@" -o "$image-cross" --target "$target"
        cmp "$image" "$image-cross"
    fi
}

for target in "$host" "$guest"; do
    build "$d/core-$target" tests/assert.oil tests/core.oil
    build "$d/example-$target" ../effect/schedule.oil ../tasks/tasks.oil example.oil
    build "$d/clock-$target" clock.oil tests/assert.oil tests/clock.oil
    runner=()
    if [[ $target == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $guest. Set the guest emulator path to run it and compare seeds."
            continue
        fi
        runner=("$emulator")
    fi
    "${runner[@]}" "$d/core-$target" | cmp /dev/null -
    "${runner[@]}" "$d/example-$target" >"$d/output"
    printf '%s\n' 'success at 6' 'cancelled with 110' 'cancelled with 125' 'cancelled with 125' |
        cmp - "$d/output"
    echo "Verified deadline boundaries, 65,536 waits, 8,192 retries and task replay on $target"
    if [[ ${1:-} == --clock ]]; then
        "${runner[@]}" "$d/clock-$target" | cmp /dev/null -
        echo "Verified monotonic sampling on $target"
    fi
done
if [[ -n $emulator ]]; then echo 'Both seeds produced identical images for each target.'; fi
