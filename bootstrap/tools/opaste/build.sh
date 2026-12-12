#!/usr/bin/env bash
set -euo pipefail
if [[ $# != 2 ]]; then
    echo "usage: $0 OUTPUT linux-x64|linux-arm64" >&2
    exit 1
fi
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
here=$(dirname -- "$0")
exec "$here/../../seeds/oil-$host" build "$here/main.oil" -o "$1" --target "$2"
