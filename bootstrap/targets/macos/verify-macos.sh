#!/bin/sh
# Only run examples you built yourself or otherwise trust.
set -eu
if [ "$(uname -sm)" != "Darwin arm64" ]; then
    echo 'Requires a native Apple silicon shell' >&2
    exit 2
fi
if [ "$#" = 2 ] && [ "$1" = --suite ]; then
    dir=$(cd "$2" && pwd)
    for program in hello args mirror stream packed-stream wc; do
        codesign --verify --strict --verbose=2 "$dir/$program"
    done
    sh "$(dirname "$0")/verify-samples.sh" "$dir"
    echo 'Verified six signatures and sample programs on macOS arm64'
    if [ -f "$dir/cases.json" ]; then
        python3 -IB "$dir/native_suite.py"
    fi
    if [ -f "$dir/descriptor.py" ]; then
        python3 -IB "$dir/descriptor.py" "$dir"/owc-*
    fi
    if [ -d "$dir/bootstrap" ]; then
        "$dir/bootstrap/targets/macos/verify-selfhost.sh"
    fi
    exit 0
fi
if [ "$#" -ne 1 ]; then
    echo 'Usage: verify-macos.sh path-to-hello | --suite directory' >&2
    exit 2
fi
case "$1" in
    /*) image=$1 ;;
    *) image="./$1" ;;
esac
codesign --verify --strict --verbose=2 "$image"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
printf 'Oil on Apple silicon\nAnswer 42\n' >"$tmp/expected"
"$image" >"$tmp/actual"
cmp "$tmp/actual" "$tmp/expected"
echo 'Verified the sample signature and stdout on macOS arm64'
