#!/usr/bin/env bash
set -euo pipefail
destination=
if (( $# )); then
    if [[ $# != 2 || $1 != --bundle || -z ${2:-} ]]; then
        echo "Usage: $0 [--bundle NEW_DIRECTORY]" >&2
        exit 2
    fi
    destination=$2
    if [[ $destination != /* ]]; then destination="$PWD/$destination"; fi
    if [[ -e $destination || -L $destination ]]; then
        echo "Refusing to overwrite $destination" >&2
        exit 2
    fi
fi
case "$(uname -sm)" in
    "Linux x86_64") host=x64; other=arm64; emulator=${QEMU_AARCH64:-} ;;
    "Linux aarch64") host=arm64; other=x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Requires Linux x64 or ARM64' >&2; exit 1 ;;
esac
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
sh -n verify-macos.sh
./rebuild.sh "$tmp/compiler"
seed=../../seeds/oil-linux-$host
# Exercise the current bootstrap source separately from the checked-in seed.
"$seed" build ../../oil.oil -o "$tmp/stage"
OIL_SEED="$tmp/stage" ./rebuild.sh "$tmp/rebuilt"
cmp "$tmp/compiler/oil-macos-x64" "$tmp/rebuilt/oil-macos-x64"
cmp "$tmp/compiler/oil-macos-x64.macho" "$tmp/rebuilt/oil-macos-x64.macho"
sources=("$tmp/compiler/shared.oil" "$tmp/compiler/after.oil" ../macos/sha256.oil runtime.oil x64.oil)
"$seed" build "${sources[@]}" -o "$tmp/other" --target "linux-$other"
if [[ -n $emulator ]]; then
    "$emulator" "../../seeds/oil-linux-$other" build "${sources[@]}" -o "$tmp/guest"
    cmp "$tmp/other" "$tmp/guest"
fi
python3 -B verify.py "$tmp" "$host" "$emulator"
if [[ -n $destination ]]; then
    mkdir -- "$destination"
    cp "$tmp"/{hello,args,mirror,stream,packed-stream,wc,capture,signed-guards} \
        "$tmp/compiler/oil-macos-x64.macho" capture.oil ../../tests/portable/signed-guards.oil \
        ../../tests/record-options/pass/updates.{oil,out} ../../tests/record-options/fail/field-guard.oil \
        verify-macos.sh "$destination/"
    cp "$tmp/record-updates" "$destination/updates"
    targets="$destination/bootstrap/targets"
    mkdir -p "$targets"/{macos,macos-x64}
    cp ../../oil.oil "$destination/bootstrap/"
    cp ../macos/{prepare,literals,image,macho,sha256}.oil "$targets/macos/"
    cp rebuild.sh {specialize,runtime,x64}.oil "$targets/macos-x64/"
    echo "Mac test bundle written to $destination"
fi
