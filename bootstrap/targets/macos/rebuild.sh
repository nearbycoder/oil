#!/usr/bin/env bash
# The same source selection and byte order on native and cross builds.
set -euo pipefail
maps=no
if [[ ${1:-} == --maps ]]; then maps=yes; shift; fi
if [[ $# != 1 || -z $1 ]]; then
    echo "Usage: $0 [--maps] NEW_DIRECTORY" >&2
    exit 2
fi
case "$(uname -sm)" in
    "Linux x86_64") host=linux-x64 ;;
    "Linux aarch64") host=linux-arm64 ;;
    "Darwin arm64") host=macos-arm64 ;;
    *) echo "Requires Linux x64/ARM64 or Apple silicon" >&2; exit 1 ;;
esac
# Preserve the caller's choice of seed and output across cd.
if [[ -n ${OIL_SEED:-} && $OIL_SEED != /* ]]; then OIL_SEED=$PWD/$OIL_SEED; fi
mkdir -- "$1"
bundle=$(cd -- "$1" && pwd)
cd "$(dirname "$0")"
seed=${OIL_SEED:-"$PWD/../../seeds/oil-$host"}
mkdir "$bundle/src"
env -i "$seed" build prepare.oil -o "$bundle/prepare"
prepare=(../../oil.oil "$bundle/src/before.oil" "$bundle/src/after.oil")
sources=(src/{before,literals,after,sha256,image,stat,redirect,runtime,macho}.oil)
if [[ $maps == yes ]]; then
    prepare+=(macho.oil "$bundle/src/macho.oil")
    cp maps.oil "$bundle/src/"
    sources+=(src/maps.oil)
else
    cp macho.oil "$bundle/src/"
fi
env -i "$bundle/prepare" "${prepare[@]}"
cp literals.oil sha256.oil image.oil stat.oil redirect.oil runtime.oil "$bundle/src/"
cp hello.oil "$bundle/"
cd "$bundle"
printf '%s\n' "${sources[@]}" >sources.txt
# On Linux, first build the cross-compiler. On macOS the seed emits Mach-O directly.
if [[ $host != macos-arm64 ]]; then
    env -i "$seed" build "${sources[@]}" -o oil-cross
    seed=./oil-cross
fi
env -i "$seed" build "${sources[@]}" -o oil-macos
