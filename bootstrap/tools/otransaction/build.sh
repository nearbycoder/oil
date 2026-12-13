#!/usr/bin/env bash
# Build the Oil fact collector to a fresh path. The driver only uses the host.
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/../.." && pwd)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    'Darwin arm64') host=macos-arm64 ;;
    *) echo 'Need Linux x64/ARM64 or Apple silicon' >&2; exit 1 ;;
esac
output=${1:?usage: build.sh OUTPUT [TARGET]}
target=${2:-$host}
seed=$root/seeds/oil-$host
sources=("$root"/tools/oindex/{scan,declarations,links,query,buffer,json}.oil
         "$root"/lib/utf8/{codec,packed}.oil "$root/targets/macos/sha256.oil"
         "$root"/tools/osession/{snapshot,context}.oil "$root/tools/otransaction/facts.oil")
flags=(--must-use --strict-borrows)
"$seed" check --json --all "${flags[@]}" "${sources[@]}" >&2
set -- -o "$output"
if [[ $target != "$host" ]]; then set -- "$@" --target "$target"; fi
exec "$seed" build "${flags[@]}" "${sources[@]}" "$@"
