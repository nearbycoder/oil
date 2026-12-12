#!/usr/bin/env bash
# Test dependencies only. Production sources are freestanding Oil.
set -euo pipefail
cd -- "$(dirname -- "$0")"
(cd ../.. && sha256sum -c SHA256SUMS)
python3 -B tests/stream.py
python3 tests/verify.py
python3 -B tests/operations.py
