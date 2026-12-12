#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 1 || -z $1 ]]; then
    echo "Usage: $0 NEW_DIRECTORY" >&2
    exit 2
fi
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    'Darwin arm64') host=macos-arm64 ;;
    *) echo 'Expected Linux x64, Linux ARM64 or Apple silicon' >&2; exit 1 ;;
esac
here=$(cd -- "$(dirname -- "$0")" && pwd)
seed=${OIL_SEED:-"$here/../../seeds/oil-$host"}
mkdir -- "$1"
node "$here/prepare.mjs" > "$1/compiler.oil"
"$seed" build "$here"/../../targets/wasm/{source,binary,compile}.oil -o "$1/oil-wasm"
"$1/oil-wasm" --runtime "$1/compiler.oil" -o "$1/compiler.wasm"
