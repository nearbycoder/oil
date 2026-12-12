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
core=(../checked/checked.oil ../int/core.oil decimal.oil)
lib=("${core[@]}" ../int/decimal.oil text.oil sum.oil)

# A constant outside the record's range must fail at compile time.
echo 'fn main() -> unit { let bad = Decimal(0, 19); }' >"$d/bad.oil"
reject_scale() {
    local status=0
    "$@" check --json "${core[@]}" "$d/bad.oil" >"$d/error" || status=$?
    [[ $status == 2 ]]
    grep -q '"code":"range","message":"field outside declared range"' "$d/error"
}
reject_scale "$seed"
if [[ -n $emulator ]]; then reject_scale "$emulator" "$other"; fi

build_both() {
    local name=$1 target image
    shift
    "$seed" check "${lib[@]}" "$@"
    for target in "$host" "$guest"; do
        image="$d/$name-$target"
        "$seed" build "${lib[@]}" "$@" -o "$image" --target "$target"
        if [[ -n $emulator ]]; then
            "$emulator" "$other" build "${lib[@]}" "$@" -o "$image-cross" --target "$target"
            cmp "$image" "$image-cross"
        fi
    done
}

build_both example example.oil
build_both contracts tests/contracts.oil
build_both probe ../fixed/fixed.oil coordinates.oil ../ascii.oil ../parse_u64.oil tests/probe.oil

verify_target() {
    local target=$1
    shift
    echo "Checking decimals on $target"
    "$@" "$d/example-$target" >"$d/output"
    printf '%s\n' 'exact 18.125' 'payable 18.12' | cmp - "$d/output"
    "$@" "$d/contracts-$target"
    python3 -B tests/oracle.py "$@" "$d/probe-$target"
}

verify_target "$host"
if [[ -n $emulator ]]; then
    verify_target "$guest" "$emulator"
    echo 'Both seeds produced identical executables for each target.'
else
    echo "Built $guest. Set the guest QEMU path to compare seeds and run the guest tests."
fi
