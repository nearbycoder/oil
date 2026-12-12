#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
temp="$(mktemp -d)"
trap 'rm -rf -- "$temp"' EXIT
python3 -B tests/verify.py "$temp"
