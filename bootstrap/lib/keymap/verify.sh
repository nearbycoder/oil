#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    "Linux x86_64") host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    "Linux aarch64") host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Expected Linux x64 or ARM64" >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
lib=(../collections/arena.oil keymap.oil)
seed=("../../seeds/oil-$host")
other=("$emulator" "../../seeds/oil-$guest")

check_program() {
    local name=$1 target output
    shift
    for target in "$host" "$guest"; do
        output="$d/$name-$target"
        "${seed[@]}" build "${lib[@]}" "$@" -o "$output" --target "$target"
        if [[ -n $emulator ]]; then
            "${other[@]}" build "${lib[@]}" "$@" -o "$output.cross" --target "$target"
            cmp "$output" "$output.cross"
        fi
        if [[ $target == "$host" ]]; then
            run=("$output")
        elif [[ -n $emulator ]]; then
            run=("$emulator" "$output")
        else
            echo "Built $name for $guest. Set the emulator to compare seeds and run this target."
            continue
        fi
        if [[ $name == occurrences ]]; then
            check_lines
        else
            "${run[@]}" </dev/null > "$d/out"
            cmp /dev/null "$d/out"
        fi
        echo "Verified $name on $target"
    done
}

expect_failure() {
    local status=0
    "${run[@]}" < "$d/input" > "$d/out" 2> "$d/err" || status=$?
    [[ $status == 1 ]]
    cmp "$d/expected" "$d/out"
    printf '%s\n' "$1" | cmp - "$d/err"
}

check_lines() {
    "${run[@]}" </dev/null > "$d/out"
    cmp /dev/null "$d/out"
    printf 'x\n\000x\nx\n\n\377\n\n\000x\nx\r\n%032d\n%032d\n\377' 0 0 > "$d/input"
    "${run[@]}" < "$d/input" > "$d/out"
    printf '1\n1\n2\n1\n1\n2\n2\n1\n1\n2\n2\n' | cmp - "$d/out"
    printf 'first\n%033d\n' 0 > "$d/input"
    printf '1\n' > "$d/expected"
    expect_failure 'line too long 33'
    printf '%s\n' {1..128} 128 129 > "$d/input"
    { for _ in {1..128}; do echo 1; done; echo 2; } > "$d/expected"
    expect_failure 'too many distinct lines 128'
}

reject_call() {
    local source=$1 message=$2 status=0
    shift 2
    printf '%s\n' "$source" > "$d/bad.oil"
    "$@" check --json "${lib[@]}" "$d/bad.oil" > "$d/check" || status=$?
    [[ $status == 2 ]]
    grep -Fq 'bad.oil"' "$d/check"
    grep -Fq "\"message\":\"$message\"" "$d/check"
}

check_types() {
    reject_call 'fn main()->unit needs{native}{let r=keymap_len(0);}' 'record argument mismatch' "$@"
    reject_call 'fn main()->unit needs{native}{let r=keymap_get(KeyMap(0,1),"hello");}' 'invalid arguments' "$@"
    reject_call 'fn main()->unit{let r=keymap_get(KeyMap(0,1),packed_slice(0,1));}' 'missing effect' "$@"
    reject_call 'fn main()->unit needs{native}{let r:result=keymap_len(KeyMap(0,1));}' 'binding type mismatch' "$@"
}

sed -nE '/^fn keymap_/ { s/ \{$//; p; }' keymap.oil > "$d/api.txt"
diff -u api.txt "$d/api.txt"
check_program contracts tests/contracts.oil tests/model.oil
check_program occurrences occurrences.oil
check_types "${seed[@]}"
if [[ -n $emulator ]]; then check_types "${other[@]}"; fi
echo "Verified map, key, result and effect diagnostics"
