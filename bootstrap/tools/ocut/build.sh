#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 2 ]]; then
    echo "Usage: $0 OUTPUT linux-x64|linux-arm64" >&2
    exit 2
fi
case $(uname -sm) in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo "Need a Linux x64 or ARM64 host" >&2; exit 1 ;;
esac
here=$(dirname -- "$0")
exec "$here/../../seeds/oil-$host" build "$here/../../lib/streams/bulk.oil" \
    "$here"/../../lib/utf8/{codec,packed}.oil "$here"/{options,main}.oil \
    -o "$1" --target "$2"
