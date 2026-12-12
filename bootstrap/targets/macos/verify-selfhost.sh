#!/usr/bin/env bash
# Native rebuild, including source preparation. Only the test harness
# uses host utilities. Both compilers run with an empty environment.
set -euo pipefail
[[ $(uname -sm) == "Darwin arm64" ]] || { echo 'Requires Apple silicon' >&2; exit 2; }
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
seed=$PWD/../../seeds/oil-macos-arm64
codesign --verify --strict "$seed"
previous=$seed
for stage in first second; do
    bundle=$tmp/$stage
    OIL_SEED="$previous" ./rebuild.sh "$bundle"
    codesign --verify --strict "$bundle/prepare"
    codesign --verify --strict "$bundle/oil-macos"
    cmp "$seed" "$bundle/oil-macos"
    previous=$bundle/oil-macos
done
cmp "$tmp/first/prepare" "$tmp/second/prepare"
cmp "$tmp/first/src/before.oil" "$tmp/second/src/before.oil"
cmp "$tmp/first/src/after.oil" "$tmp/second/src/after.oil"
echo 'Verified two byte-identical native compiler rebuilds and source preparation'
python3 -B verify_maps.py
# Compiling the entire unmodified Linux driver on Darwin creates an
# Apple silicon program that emits ELF. Neither Linux seed is executed.
env -i "$previous" build ../../oil.oil -o "$tmp/linux-cross"
codesign --verify --strict "$tmp/linux-cross"
for target in linux-x64 linux-arm64; do
    env -i "$tmp/linux-cross" build ../../oil.oil -o "$tmp/$target" --target "$target"
    cmp "../../seeds/oil-$target" "$tmp/$target"
done
echo 'Reproduced both Linux seeds byte for byte using only the native Mac compiler'
env -i "$previous" build hello.oil -o "$tmp/hello"
sh verify-macos.sh "$tmp/hello"
../../tests/typed/run.sh "$previous"
for suite in generics variants parametric loop-control; do ../../tests/"$suite"/verify.sh; done
sh tests/io/run.sh "$previous"
env -i "$previous" build ../../tests/input/file.oil -o "$tmp/file"
codesign --verify --strict "$tmp/file"
python3 -IB ../../tests/input/verify.py --native-file "$tmp/file"
sh tests/game/run.sh "$previous"
if [[ -f tests/tools/manifest.json ]]; then
    python3 -IB tests/tools/verify.py --native "$previous"
fi
