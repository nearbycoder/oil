#!/usr/bin/env bash
set -euo pipefail
case "$(uname -sm)" in
    'Linux x86_64') target=linux-x64 ;;
    'Linux aarch64') target=linux-arm64 ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
dir=$(dirname -- "$0")
exec python3 -IB "$dir/verify.py" "$target" "${1:-$dir/../../seeds/oil-$target}"
