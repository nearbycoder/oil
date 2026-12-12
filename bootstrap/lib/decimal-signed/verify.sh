#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac
(cd ../.. && sha256sum -c SHA256SUMS)
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
seed="../../seeds/oil-$host"
other="../../seeds/oil-$guest"
flags=(--strict-borrows --must-use)
core=(../checked/checked.oil ../int/core.oil ../decimal/decimal.oil ../decimal/sum.oil signed.oil)
fixed=(../fixed/fixed.oil ../decimal/coordinates.oil fixed.oil)

reject_case() {
    local body=$1 expected=$2 status=0
    shift 2
    printf 'fn main() -> unit { %s }\n' "$body" >"$d/bad.oil"
    "$@" check --json --detail "${flags[@]}" "${core[@]}" "${fixed[@]}" "$d/bad.oil" \
        >"$d/error" || status=$?
    if [[ $status != 2 ]] || ! grep -Fq "$expected" "$d/error"; then
        cat "$d/error" >&2
        echo "Expected rejection of $body" >&2
        exit 1
    fi
}

check_types() {
    reject_case 'let word: u64 = 42; let x = decimal_from_i64(word);' \
        '"expectedType":"i64","actualType":"u64"' "$@"
    reject_case 'let code: i64 = -1; let x = fixed_to_i64(code, DECIMAL_EXACT);' \
        '"expectedType":"u64","actualType":"i64"' "$@"
    reject_case 'let x: u64 = decimal_i64_units(Decimal(0, 0));' 'binding type mismatch' "$@"
    reject_case 'let x = decimal_from_i64(9223372036854775808);' 'i64 literal out of range' "$@"
    reject_case 'let x = decimal_to_i64(Decimal(1, 2), DECIMAL_EXACT);' 'discarded-result' "$@"
    reject_case 'let x = fixed_from_i64_units(-20, 3, DECIMAL_EXACT);' 'discarded-result' "$@"
}

build_both() {
    local name=$1 target image
    shift
    "$seed" check "${flags[@]}" "${core[@]}" "$@"
    for target in "$host" "$guest"; do
        image="$d/$name-$target"
        "$seed" build "${flags[@]}" "${core[@]}" "$@" -o "$image" --target "$target"
        if [[ -n $emulator ]]; then
            "$emulator" "$other" build "${flags[@]}" "${core[@]}" "$@" -o "$image-cross" --target "$target"
            cmp "$image" "$image-cross"
        fi
    done
}

verify_target() {
    local target=$1
    shift
    echo "Checking signed conversions on $target"
    "$@" "$d/refund-$target" >"$d/output"
    printf '%s\n' 'posted cents -1982' 'unposted thousandths -5' | cmp - "$d/output"
    "$@" "$d/position-$target" >"$d/output"
    printf '%s\n' 'signed ticks -1250000' 'unused tenths of a tick -5' \
        'pixel -2' 'offset in ticks 750000' | cmp - "$d/output"
    "$@" "$d/probe-$target" >"$d/output"
    cmp "$d/expected" "$d/output"
}

check_types "$seed"
if [[ -n $emulator ]]; then check_types "$emulator" "$other"; fi
python3 -IB tests/oracle.py "$d"
build_both refund ../int/decimal.oil ../decimal/text.oil examples/refund.oil
build_both position "${fixed[@]}" examples/position.oil
build_both probe "${fixed[@]}" tests/probe.oil "$d/cases.oil"
verify_target "$host"
if [[ -n $emulator ]]; then
    verify_target "$guest" "$emulator"
    echo 'Both seeds produced identical executables for each target.'
else
    echo "Built $guest. Set the guest QEMU path to compare seeds and run the guest tests."
fi
