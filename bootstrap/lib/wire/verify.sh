#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
(cd ../.. && sha256sum -c SHA256SUMS)
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
seed="../../seeds/oil-$host"
other=("$emulator" "../../seeds/oil-$guest")
flags=(--must-use --strict-borrows)

reject() {
    local body=$1 message=$2 status=0
    shift 2
    printf 'fn main()->unit needs{native}{let s=packed_slice(0,4);%s}\n' "$body" >"$d/reject.oil"
    "$@" check "${flags[@]}" --json wire.oil "$d/reject.oil" >"$d/log" || status=$?
    if [[ $status != 2 ]] || ! grep -Fq 'reject.oil"' "$d/log" ||
       ! grep -Fq "\"message\":\"$message" "$d/log"; then
        echo "Expected $message for $body" >&2
        cat "$d/log" >&2
        exit 1
    fi
}

check_calls() {
    local range='argument outside declared range'
    reject 'let r=wire_write_i8(s,0,-129);' "$range" "$@"
    reject 'let r=wire_write_i8(s,0,128);' "$range" "$@"
    reject 'let r=wire_write_i16_le(s,0,-32769);' "$range" "$@"
    reject 'let r=wire_write_i16_be(s,0,32768);' "$range" "$@"
    reject 'let r=wire_write_i32_le(s,0,-2147483649);' "$range" "$@"
    reject 'let r=wire_write_i32_be(s,0,2147483648);' "$range" "$@"
    reject 'let n:u8=1;let r=wire_write_i8(s,0,n);' 'expected i64 argument' "$@"
    reject 'let r=wire_read_i16_be(s,0);' 'discarded result' "$@"
    reject 'let r=wire_write_i32_le(s,0,0);' 'discarded result' "$@"
    reject 'borrow b=s;let r=wire_write_i16_be(b,0,0);' 'borrowed slice requires borrow parameter' "$@"
    reject 'let a=subslice(s,0,4);borrow b=s;let r=wire_write_i32_le(a,0,0);' \
        'cannot pass borrowed source to mutable parameter' "$@"
}

verify() {
    local name=$1 expected=$2 target image
    shift 2
    "$seed" check "${flags[@]}" wire.oil "$@"
    if [[ -n $emulator ]]; then "${other[@]}" check "${flags[@]}" wire.oil "$@"; fi
    for target in "$host" "$guest"; do
        image="$d/$name-$target"
        "$seed" build "${flags[@]}" wire.oil "$@" -o "$image" --target "$target"
        if [[ -n $emulator ]]; then
            "${other[@]}" build "${flags[@]}" wire.oil "$@" -o "$image-cross" --target "$target"
            cmp "$image" "$image-cross"
        fi
        if [[ $target == "$host" ]]; then
            "$image" >"$d/out"
        elif [[ -n $emulator ]]; then
            "$emulator" "$image" >"$d/out"
        else
            echo "Built $name for $guest. Set the guest emulator to run it."
            continue
        fi
        cmp "$expected" "$d/out"
        echo "Verified $name on $target"
    done
}

check_calls "$seed"
if [[ -n $emulator ]]; then check_calls "${other[@]}"; fi
echo 'Verified signed argument ranges, unsigned mismatch, result use and borrows'
verify fields /dev/null tests/check.oil tests/vectors.oil tests/bounds.oil
verify packet /dev/null examples/packet.oil tests/check.oil tests/packet.oil
cat >"$d/expected" <<'OUTPUT'
Signal (dBm) -73
UTC offset (min) -360
Unix time (s) 1700000000
Temperature (0.01 C) -525
Elevation (mm) 1234567
OUTPUT
verify example "$d/expected" examples/packet.oil examples/main.oil
if [[ -n $emulator ]]; then echo 'Both seeds emitted identical images per target.'; fi
