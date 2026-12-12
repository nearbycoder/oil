#!/usr/bin/env bash
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "Usage: $0 OUTPUT [linux-x64|linux-arm64]" >&2
    exit 2
fi
case $(uname -sm) in
    "Linux x86_64") host=linux-x64 ;;
    "Linux aarch64") host=linux-arm64 ;;
    *) echo "Need Linux x64 or ARM64" >&2; exit 2 ;;
esac
here=$(dirname -- "$0")
exec "${OIL_SEED:-$here/../../seeds/oil-$host}" build --strict-borrows --must-use \
    "$here/main.oil" -o "$1" --target "${2:-$host}"
