#!/usr/bin/env bash
# Build a host generator and use it to emit the Intel Mach-O compiler.
set -euo pipefail
if [[ $# != 1 || -z $1 ]]; then
    echo "Usage: $0 NEW_DIRECTORY" >&2
    exit 2
fi
case "$(uname -sm)" in
    "Linux x86_64") host=linux-x64 ;;
    "Linux aarch64") host=linux-arm64 ;;
    "Darwin arm64") host=macos-arm64 ;;
    "Darwin x86_64")
        host=macos-x64
        if [[ -z ${OIL_SEED:-} ]]; then
            echo "Set OIL_SEED to a trusted macOS x64 compiler" >&2
            exit 2
        fi ;;
    *) echo "Requires Linux or macOS on x64 or ARM64" >&2; exit 1 ;;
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
sources=("$out/shared.oil" "$out/after.oil" ../macos/sha256.oil runtime.oil x64.oil)
"$seed" build "${sources[@]}" -o "$out/oil-macos-x64"
"$out/oil-macos-x64" build "${sources[@]}" -o "$out/oil-macos-x64.macho"
