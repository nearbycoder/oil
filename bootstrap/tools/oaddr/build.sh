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
dir=$(dirname -- "$0")
exec "${OIL_SEED:-$dir/../../seeds/oil-$host}" build "$dir"/{map,main}.oil -o "$1" --target "$2"
