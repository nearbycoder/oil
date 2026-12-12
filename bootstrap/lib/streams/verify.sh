#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
(cd ../.. && sha256sum -c SHA256SUMS)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
python3 -B tests/verify.py "$tmp"
