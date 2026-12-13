#!/usr/bin/env bash
# Build time only. The installed executable is freestanding.
set -euo pipefail
case "$(uname -sm)" in
    "Linux x86_64") host=linux-x64 ;;
    "Linux aarch64") host=linux-arm64 ;;
    *) echo "Requires Linux x64 or ARM64" >&2; exit 2 ;;
esac
target=${2:-$host}
if [[ $# -lt 1 || $# -gt 2 || ( $target != linux-x64 && $target != linux-arm64 ) ]]; then
    echo 'usage: build.sh OUTPUT [linux-x64|linux-arm64]' >&2
    exit 2
fi
here=$(cd -- "$(dirname -- "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
seed="$here/../../seeds/oil-$host"
python3 -B "$here/prepare.py" "$tmp"
strict=(--must-use --strict-borrows)
"$seed" build "${strict[@]}" "$tmp/builder.oil" "$here/launcher.oil" -o "$tmp/builder"
sources=("$tmp"/{pack,compiler,format,doc,new}.oil "$here/main.oil")
"$tmp/builder" check --json --all "${strict[@]}" "${sources[@]}" > "$tmp/check.json" || {
    cat "$tmp/check.json" >&2
    exit 1
}
"$tmp/builder" build "${strict[@]}" --reachable "${sources[@]}" -o "$1" --target "$target"
