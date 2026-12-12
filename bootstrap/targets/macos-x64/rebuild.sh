#!/usr/bin/env bash
# Rebuild the cross-generator using only a native Oil seed and local sources.
set -euo pipefail
if [[ $# != 1 || -z $1 ]]; then
    echo "Usage: $0 NEW_DIRECTORY" >&2
    exit 2
fi
case "$(uname -sm)" in
    "Linux x86_64") host=linux-x64 ;;
    "Linux aarch64") host=linux-arm64 ;;
    "Darwin arm64") host=macos-arm64 ;;
    *) echo "Requires Linux x64/ARM64 or Apple silicon" >&2; exit 1 ;;
esac
if [[ -n ${OIL_SEED:-} && $OIL_SEED != /* ]]; then OIL_SEED=$PWD/$OIL_SEED; fi
mkdir -- "$1"
out=$(cd -- "$1" && pwd)
cd "$(dirname "$0")"
seed=${OIL_SEED:-"$PWD/../../seeds/oil-$host"}
"$seed" build ../macos/prepare.oil -o "$out/prepare"
"$out/prepare" ../../oil.oil "$out/before.oil" "$out/after.oil"
"$seed" build specialize.oil -o "$out/specialize"
"$out/specialize" "$out/before.oil" >"$out/shared.oil"
"$seed" build "$out/shared.oil" "$out/after.oil" ../macos/sha256.oil runtime.oil x64.oil -o "$out/oil-macos-x64"
