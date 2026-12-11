#!/bin/sh
# Run on an Apple silicon Mac using a trusted build of hello.oil.
set -eu
if [ "$(uname -sm)" != "Darwin arm64" ]; then
    echo 'Requires a native Apple silicon shell' >&2
    exit 2
fi
if [ "$#" -ne 1 ]; then
    echo 'Usage: verify-macos.sh path-to-hello' >&2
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
