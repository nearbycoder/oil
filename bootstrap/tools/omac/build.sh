#!/usr/bin/env bash
# Only the builder needs the checkout. Both outputs generate signed Mach-O.
set -euo pipefail
cross=false
if [[ ${1:-} == --cross ]]; then cross=true; shift; fi
if [[ $# != 1 || -z $1 ]]; then
    echo 'usage: build.sh [--cross] NEW' >&2
    exit 2
fi
case "$(uname -sm)" in
    "Linux x86_64") host=linux-x64 ;;
    "Linux aarch64") host=linux-arm64 ;;
    "Darwin arm64") host=macos-arm64 ;;
    *) echo 'Need Linux x64/ARM64 or Apple silicon' >&2; exit 2 ;;
esac
if [[ $host == macos-arm64 && $cross == true ]]; then
    echo '--cross builds a Linux-hosted driver on Linux' >&2
    exit 2
fi
here=$(cd -- "$(dirname -- "$0")" && pwd)
mac=$here/../../targets/macos
seed=$here/../../seeds/oil-$host
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
strict=(--must-use --strict-borrows)
compile() {
    local compiler=$1 dest=$2
    shift 2
    "$compiler" check --json --all "${strict[@]}" "$@" > "$tmp/check.json" || {
        cat "$tmp/check.json" >&2
        exit 2
    }
    "$compiler" build "${strict[@]}" "$@" -o "$dest"
}
compile "$seed" "$tmp/prepare" "$mac/prepare.oil"
"$tmp/prepare" "$here/../../oil.oil" "$tmp/before.oil" "$tmp/after.oil"
# Only the temporary compiler exposes process and directory operations.
# The installed compiler uses the unchanged Darwin runtime.
if [[ $cross == true ]]; then
    python3 -IB "$here/assemble.py" "$tmp" --cross
    compile "$seed" "$tmp/builder" "$tmp/builder-runtime.oil"
else
    python3 -IB "$here/assemble.py" "$tmp"
    compile "$seed" "$tmp/builder" "$tmp/before.oil" "$mac/literals.oil" "$tmp/after.oil" \
        "$mac"/{sha256,image,stat,redirect}.oil "$tmp/builder-runtime.oil" "$mac/macho.oil" "$here/launcher.oil"
fi
compile "$tmp/builder" "$1" "$tmp/pack.oil" "$mac/sha256.oil" "$tmp/compiler.oil" \
    "$tmp/snapshot.oil" "$here/main.oil" "$tmp/entry.oil"
