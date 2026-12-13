#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
sha256sum --check SHA256SUMS
exec python3 -IB tools/oil/verify.py
