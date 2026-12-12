#!/usr/bin/env bash
set -euo pipefail
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo "Need a Linux x64 or ARM64 host" >&2; exit 1 ;;
esac
if [[ $# != 2 || ( $2 != linux-x64 && $2 != linux-arm64 ) ]]; then
    echo "Usage: $0 OUTPUT {linux-x64|linux-arm64}" >&2
    exit 2
fi
dir=$(dirname -- "$0")
exec "$dir/../../seeds/oil-$host" build "$dir/../../lib/streams/bulk.oil" "$dir"/{options,stream,headers,omit,main}.oil -o "$1" --target "$2"
