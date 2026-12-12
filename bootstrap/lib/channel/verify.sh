#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
(cd ../.. && sha256sum -c SHA256SUMS)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
sed -nE '/^fn channel_/ { s/ \{[^{]*$//; p; }' channel.oil >"$tmp/api.txt"
diff -u api.txt "$tmp/api.txt"
python3 -B tests/verify.py "$tmp"
