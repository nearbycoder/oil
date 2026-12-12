#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d "$PWD/.verify.XXXXXXXX")
trap 'rm -rf -- "$d"' EXIT

build_both() {
    local name=$1 target image
    shift
    for target in "$host" "$guest"; do
        image="$d/$name-$target"
        "../../seeds/oil-$host" build "$@" -o "$image" --target "$target"
        if [[ -n $emulator ]]; then
            "$emulator" "../../seeds/oil-$guest" build "$@" -o "$image-cross" --target "$target"
            cmp "$image" "$image-cross"
        fi
    done
}

reject_layout() {
    local message=$1 width=$2 height=$3 status=0
    shift 3
    "$@" "$width" "$height" >"$d/out" 2>"$d/err" || status=$?
    [[ $status == 2 ]]
    cmp /dev/null "$d/out"
    printf '%s\n' "$message" | cmp - "$d/err"
}

verify_target() {
    local target=$1
    shift
    echo "Checking unsigned arithmetic on $target"
    python3 -B tests/oracle.py "$@" "$d/probe-$target"
    "$@" "$d/progress-$target" >"$d/out"
    printf '%s\n' '80%' '100%' '99%' '100%' 'unknown total' | cmp - "$d/out"
    "$@" "$d/layout-$target" 641 480 | cmp - "$d/normal.oil"
    "$@" "$d/layout-$target" 1 1152921504606846971 | cmp - "$d/large.oil"
    "$@" "$d/normal-$target" >"$d/out"
    printf '%s\n' 'row bytes 1936' 'pixel bytes 929280' 'pages including header 227' | cmp - "$d/out"
    "$@" "$d/large-$target" >"$d/out"
    printf '%s\n' 'row bytes 16' 'pixel bytes 18446744073709551536' 'pages including header 4503599627370496' | cmp - "$d/out"
    reject_layout 'bad dimension 2' invalid 1 "$@" "$d/layout-$target"
    reject_layout 'invalid layout 3' 0 1 "$@" "$d/layout-$target"
    # Overflow when rounding up the row, then when adding the header.
    reject_layout 'invalid layout 1' 6148914691236517205 1 "$@" "$d/layout-$target"
    reject_layout 'invalid layout 1' 1 1152921504606846972 "$@" "$d/layout-$target"
}

build_both progress checked.oil progress.oil
build_both probe checked.oil ../ascii.oil ../parse_u64.oil tests/probe.oil
build_both layout checked.oil ../ascii.oil ../parse_u64.oil layout.oil
"$d/layout-$host" 641 480 >"$d/normal.oil"
"$d/layout-$host" 1 1152921504606846971 >"$d/large.oil"
build_both normal "$d/normal.oil" image.oil
build_both large "$d/large.oil" image.oil
verify_target "$host"
if [[ -n $emulator ]]; then
    verify_target "$guest" "$emulator"
    echo 'Both seeds produced identical executables for each target.'
else
    echo "Built $guest. Set the guest emulator path to run it and compare the seeds."
fi
