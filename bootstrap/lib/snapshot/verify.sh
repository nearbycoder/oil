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

reject_call() {
    local effects=$1 call=$2 expected=$3 status=0
    printf 'fn main() -> unit %s { let r = %s; }\n' "$effects" "$call" >"$d/bad.oil"
    "${compiler[@]}" check --json snapshot.oil "$d/bad.oil" >"$d/error" || status=$?
    [[ $status == 2 ]] && grep -Fq 'bad.oil"' "$d/error" &&
        grep -Fq "\"message\":\"$expected\"" "$d/error" ||
        { cat "$d/error" >&2; exit 1; }
}

for cpu in "$host" "$guest"; do
    runner=()
    if [[ $cpu == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built both targets. Set the guest emulator path to run $guest too."
            continue
        fi
        runner=("$emulator")
    fi
    compiler=("${runner[@]}" "../../seeds/oil-$cpu")
    reject_call '' 'snapshot_take(packed_slice(0, 1), 1, 2)' 'missing effect'
    reject_call '' 'snapshot_unpack(Snapshot.Encoded("AA"), 1, 2)' 'missing effect'
    reject_call '' 'snapshot_get("AA", 0)' 'record argument mismatch'
    reject_call 'needs { native }' 'snapshot_take("AA", 1, 2)' 'invalid arguments'
    reject_call 'needs { native }' 'slice_put(Snapshot.Encoded("AA"), 0, 1)' 'record argument mismatch'
    for name in tests reuse; do
        for target in "$host" "$guest"; do
            bin="$d/$name-$target"
            "${compiler[@]}" build snapshot.oil "$name.oil" -o "$bin-$cpu" --target "$target"
            if [[ $cpu == "$guest" ]]; then cmp "$bin-$host" "$bin-$guest"; fi
        done
    done
    "${runner[@]}" "$d/tests-$cpu-$cpu" >"$d/output"
    cmp /dev/null "$d/output"
    "${runner[@]}" "$d/reuse-$cpu-$cpu" >"$d/output"
    printf 'live byte 7\nsaved byte 255\nsaved NUL 0\n' | cmp - "$d/output"
    echo "Verified immutable binary snapshots, limits and diagnostics on $cpu"
done
