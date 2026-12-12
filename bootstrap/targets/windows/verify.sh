#!/usr/bin/env bash
# The generator itself depends only on the corresponding Linux Oil seed.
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
cd "$(dirname "$0")"
case "$(uname -m)" in
    x86_64) host=x64 ;;
    aarch64) host=arm64 ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
sources=(source.oil expressions.oil statements.oil pe.oil x64.oil main.oil)
seed="../../seeds/oil-linux-$host"
for target in x64 arm64; do
    "$seed" build "${sources[@]}" -o "$d/pe-$target" --target "linux-$target"
done
if [[ $host == x64 && -n ${QEMU_AARCH64:-} ]]; then
    for target in x64 arm64; do
        "$QEMU_AARCH64" ../../seeds/oil-linux-arm64 build "${sources[@]}" \
            -o "$d/rebuilt-$target" --target "linux-$target"
        cmp "$d/rebuilt-$target" "$d/pe-$target"
    done
fi
if [[ -n $destination ]]; then mkdir "$d/suite"; fi
python3 -B verify.py "$d" "$host" "${sources[@]}"
if [[ -n $destination ]]; then
    mkdir "$destination"
    cp -R "$d/suite/." "$destination/"
    echo "Windows verification bundle written to $destination"
fi
