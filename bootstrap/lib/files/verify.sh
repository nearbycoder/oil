#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
seed="../../seeds/oil-$host"
d=$(mktemp -d "$PWD/.verify.XXXXXXXX")
trap 'rm -rf -- "$d"' EXIT

reject_call() {
    local source=$1 message=$2 status=0
    printf '%s\n' "$source" >"$d/bad.oil"
    "$seed" check --json files.oil "$d/bad.oil" >"$d/error" || status=$?
    [[ $status == 2 ]]
    grep -Fq 'bad.oil"' "$d/error"
    grep -Fq "\"message\":\"$message\"" "$d/error"
}
reject_call 'fn main() -> unit needs { native } { let r = files_read(".", "f", 0, 4095, 1); }' 'missing effect'
reject_call 'fn main() -> unit needs { fs } { let r = files_create(".", "f", 0, 4095, 1); }' 'missing effect'
reject_call 'fn main() -> unit needs { native, fs } { let r: result = files_create(".", "f", 0, 4095, 1); }' 'binding type mismatch'

for target in "$host" "$guest"; do
    mkdir -p "$d/$target/data/dir"
    for name in tests copy; do
        "$seed" build files.oil "$name.oil" -o "$d/$target/$name" --target "$target"
    done
    runner=()
    if [[ $target == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $target. Set its emulator path to run it too."
            continue
        fi
        runner=("$emulator")
    fi
    (
        cd "$d/$target"
        printf 'untouched\n' >escape
        ln -s ../escape data/link
        ln -s ../missing data/dangling
        "${runner[@]}" ./tests
        printf 'untouched\n' | cmp - escape
        [[ ! -e missing && ! -e data/bad && ! -e data/xx && -L data/link && -L data/dangling ]]

        printf 'A\000\377Z\000' >data/input
        "${runner[@]}" ./copy "$PWD/data" input output >count
        printf '5\n' | cmp - count
        cmp data/input data/output
        status=0
        "${runner[@]}" ./copy "$PWD/data" empty output 2>error || status=$?
        [[ $status == 1 ]]
        printf 'destination already exists\n' | cmp - error
        cmp data/input data/output
        echo "Verified application files and copy on $target"
    )
done
