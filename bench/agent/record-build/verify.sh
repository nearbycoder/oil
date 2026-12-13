#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
dir=bench/agent/record-build
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
python3 -B -m bench.agent.record-build.run --verify "$dir/local.json"
python3 -B -m bench.agent.record-build.report "$dir/local.json" > "$tmp/results.md"
cmp "$dir/results.md" "$tmp/results.md"
