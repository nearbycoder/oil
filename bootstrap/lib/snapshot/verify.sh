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
flags=(--must-use --strict-borrows)

reject() {
    local effects=$1 body=$2 expected=$3 status=0
    printf 'fn main() -> unit %s { %s }\n' "$effects" "$body" >"$d/bad.oil"
    "${compiler[@]}" check --json "${flags[@]}" snapshot.oil "$d/bad.oil" >"$d/error" || status=$?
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
    reject '' 'let r = snapshot_take(packed_slice(0, 1), 1, 2);' 'missing effect'
    reject '' 'let r = snapshot_take_packed(0, 1, 1, 2);' 'missing effect'
    reject '' 'let r = snapshot_unpack(Snapshot.Encoded("AA"), 1, 2);' 'missing effect'
    reject '' 'let r = snapshot_get("AA", 0);' 'record argument mismatch'
    reject 'needs { native }' 'let r = snapshot_take("AA", 1, 2);' 'invalid arguments'
    reject 'needs { native }' 'let r = slice_put(Snapshot.Encoded("AA"), 0, 1);' 'record argument mismatch'
    reject 'needs { native }' 'let r = snapshot_take_packed(0, 1, 1, 2);' \
        'discarded result (use it on every path or bind with let _discard_REASON)'
    reject 'needs { native }' \
        'let s = packed_slice(0, 3); borrow payload = subslice(s, 1, 2); let r = slice_put(s, 2, 7);' \
        'cannot write to slice while borrowed'
    for name in tests reuse; do
        sources=(snapshot.oil "$name.oil")
        "${compiler[@]}" check --json --all "${flags[@]}" "${sources[@]}" >"$d/check" ||
            { cat "$d/check" >&2; exit 1; }
        for target in "$host" "$guest"; do
            bin="$d/$name-$target"
            "${compiler[@]}" build "${flags[@]}" "${sources[@]}" -o "$bin-$cpu" --target "$target"
            if [[ $cpu == "$guest" ]]; then cmp "$bin-$host" "$bin-$guest"; fi
        done
        "${runner[@]}" "$d/$name-$cpu-$cpu" >"$d/$name.out" 2>"$d/error" ||
            { cat "$d/error" >&2; exit 1; }
        cmp /dev/null "$d/error"
    done
    cmp /dev/null "$d/tests.out"
    printf 'live byte 7\nsaved byte 255\nsaved NUL 0\n' | cmp - "$d/reuse.out"
    echo "Verified immutable binary snapshots, limits and diagnostics on $cpu"
done
