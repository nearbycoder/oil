#!/usr/bin/env bash
# Build the optional local transport for the same persistent ocheck driver.
set -euo pipefail
case $(uname -sm) in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Requires Linux x64 or ARM64' >&2; exit 1 ;;
esac
if (( $# < 1 || $# > 2 )); then
    echo "Usage: $0 OUTPUT [linux-x64|linux-arm64]" >&2
    exit 2
fi
dir=$(dirname -- "$0")
checker="$dir/../ocheck"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
runner=()
if [[ -n ${OIL_EMULATOR:-} ]]; then runner=("$OIL_EMULATOR"); fi
compiler=( "${runner[@]}" "${OIL_SEED:-$dir/../../seeds/oil-$host}" )

"${compiler[@]}" build "$checker/prepare.oil" -o "$tmp/shared"
"${runner[@]}" "$tmp/shared" < "$dir/../../oil.oil" > "$tmp/shared.oil"
"${compiler[@]}" build "$dir/prepare.oil" -o "$tmp/prepare"
"${runner[@]}" "$tmp/prepare" --checker "$checker"/{builder,checker}.oil "$tmp"/{builder,checker}.oil
"${compiler[@]}" build "$tmp/shared.oil" "$checker"/{single,oneshot}.oil "$tmp/builder.oil" -o "$tmp/builder"
# The listener uses ocheck's counting code() hook. Keep actual instruction
# emission in the temporary builder, which writes the checker executable.
"${runner[@]}" "$tmp/shared" 'fn code(' 'fn cycle_detail(' 'fn visit_functions(' < "$tmp/shared.oil" > "$tmp/stream.oil"
cat "$dir/check-limits.oil" "$dir/checker-layout.oil" "$checker/reuse.oil" "$tmp/stream.oil" "$checker/single.oil" "$tmp/checker.oil" "$dir/listener.oil" |
    "${runner[@]}" "$tmp/builder" "${2:-$host}" "$1"
