#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 2 ]]; then
    echo 'usage: build.sh OUTPUT linux-x64|linux-arm64' >&2
    exit 2
fi
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
dir=$(cd -- "$(dirname -- "$0")/../.." && pwd)
"$dir/../../seeds/oil-$host" build \
    "$dir"/{failure,scope,schedule,retry,resource}.oil \
    "$dir"/../hex.oil "$dir"/../codec/{common,checksum}.oil \
    "$dir"/examples/stream-crc/main.oil -o "$1" --target "$2"
