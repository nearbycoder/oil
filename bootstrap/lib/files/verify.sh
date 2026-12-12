#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
seed="../../seeds/oil-$host"
flags=(--strict-borrows --must-use)
text_lib=(../utf8/codec.oil ../utf8/validate.oil text.oil)
d=$(mktemp -d "$PWD/.verify.XXXXXXXX")
trap 'rm -rf -- "$d"' EXIT

check_failure() {
    local message=$1 status=0
    shift
    "$@" check "${flags[@]}" --json files.oil "${text_lib[@]}" "$d/bad.oil" >"$d/error" || status=$?
    [[ $status == 2 ]]
    grep -Fq 'bad.oil"' "$d/error"
    grep -Fq "\"message\":\"$message\"" "$d/error" || { cat "$d/error" >&2; exit 1; }
}

reject_call() {
    printf '%s\n' "$1" >"$d/bad.oil"
    check_failure "$2" "$seed"
    if [[ -n $emulator ]]; then check_failure "$2" "$emulator" "../../seeds/oil-$guest"; fi
}

reject_call 'fn main() -> unit needs { native } { let r = files_read(".", "f", 0, 4095, 1); }' 'missing effect'
reject_call 'fn main() -> unit needs { fs } { let r = files_create(".", "f", 0, 4095, 1); }' 'missing effect'
reject_call 'fn main() -> unit needs { native, fs } { let r: result = files_create(".", "f", 0, 4095, 1); }' 'binding type mismatch'
reject_call 'fn step(a: u64, b: u64) -> u64 needs { native } { cell(b) }
fn main() -> unit needs { native, fs } { let r = files_fold(".", "f", 0, 4095, 1, 0, step); }' 'callback must be pure'
reject_call 'fn main() -> unit needs { native } { let r = files_read_text(".", "f", 0, 4095, 1); }' 'missing effect'
reject_call 'fn main() -> unit { let r = files_decode_text(0, 1); }' 'missing effect'
reject_call 'fn main() -> unit needs { native, fs } { let r: result<bytes, FileError> = files_read_text(".", "f", 0, 4095, 1); }' 'binding type mismatch'
reject_call 'fn main() -> unit needs { native, fs } { let r = files_read_text(".", "f", 0, 4095, 1); }' \
    'discarded result (use it on every path or bind with let _discard_REASON)'

build() {
    local image="$d/$target/$1"
    shift
    "$seed" build "${flags[@]}" --map "$image.map" files.oil "$@" -o "$image" --target "$target"
    test -s "$image.map"
    if [[ -n $emulator ]]; then
        "$emulator" "../../seeds/oil-$guest" build "${flags[@]}" --map "$image.cross.map" \
            files.oil "$@" -o "$image.cross" --target "$target"
        cmp "$image" "$image.cross"
        cmp "$image.map" "$image.cross.map"
    fi
}

for target in "$host" "$guest"; do
    mkdir -p "$d/$target/data/dir"
    build tests tests.oil
    build text_tests "${text_lib[@]}" text_tests.oil
    build copy copy.oil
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
        printf 'Aé雪🙂\r\n' >data/t
        printf 'A\000\377' >data/nul
        printf 'AB\342\000' >data/split
        printf 'AB\355\240\200' >data/surrogate
        printf '%4095s\360\237\231' '' >data/short
        head -c 4190209 /dev/zero | LC_ALL=C tr '\000' x >data/max
        (ulimit -Sn 32; printf 'A\000\377' | "${runner[@]}" ./text_tests)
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
        echo "Verified binary folds, UTF-8 reads, recovery, limits and copy on $target"
    )
done
if [[ -n $emulator ]]; then echo 'Both seeds produced identical images and maps for each target.'; fi
