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
printf '\000aB\377\n' >"$d/input"
printf '%4094sabc\000z\377A\n' '' >"$d/stream"
printf '%4094sABC\000Z\377A\n' '' >"$d/expected"

reject_call() {
    local effects=$1 call=$2 expected=$3 status=0
    printf 'fn main() -> unit needs { %s } { let r = %s; }\n' "$effects" "$call" >"$d/bad.oil"
    "${compiler[@]}" check --json regions.oil "$d/bad.oil" >"$d/error" || status=$?
    [[ $status == 2 ]] && grep -Fq "\"message\":\"$expected\"" "$d/error" ||
        { cat "$d/error" >&2; exit 1; }
}

for cpu in "$host" "$guest"; do
    compiler=("../../seeds/oil-$cpu")
    if [[ $cpu == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built both targets. Set the guest emulator path to run $guest too."
            continue
        fi
        compiler=("$emulator" "${compiler[@]}")
    fi
    reject_call stdout 'region_open(0,8)' 'missing effect'
    reject_call native 'region_read(1,0,1)' 'missing effect'
    reject_call native 'region_write(1,0,1)' 'missing effect'
    reject_call native 'region_finish(1,42)' 'invalid arguments'
    for name in tests upper; do
        for target in "$host" "$guest"; do
            bin="$d/$name-$target"
            "${compiler[@]}" build regions.oil "$name.oil" -o "$bin-$cpu" --target "$target"
            if [[ $cpu == "$guest" ]]; then cmp "$bin-$host" "$bin-$guest"; fi
        done
    done
    runner=()
    if [[ $cpu == "$guest" ]]; then runner=("$emulator"); fi
    "${runner[@]}" "$d/tests-$cpu-$cpu" <"$d/input" >"$d/actual"
    cmp "$d/input" "$d/actual"
    "${runner[@]}" "$d/tests-$cpu-$cpu" closed <&- >&-
    "${runner[@]}" "$d/upper-$cpu-$cpu" <"$d/stream" >"$d/actual"
    cmp "$d/expected" "$d/actual"
    "${runner[@]}" "$d/upper-$cpu-$cpu" </dev/null >"$d/actual"
    cmp /dev/null "$d/actual"
    echo "Verified region lifetimes, bounds and streams on $cpu"
done
