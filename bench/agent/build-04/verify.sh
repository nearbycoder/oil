#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
dir=bench/agent/build-04
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
python3 -B -m bench.agent.build-04.run --verify "$dir/local.json" > "$tmp/results.md"
cmp "$dir/results.md" "$tmp/results.md"
