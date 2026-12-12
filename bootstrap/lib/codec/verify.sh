#!/usr/bin/env bash
# Verification only. The executable codecs have no external dependencies.
set -euo pipefail
cd -- "$(dirname -- "$0")"
(cd ../.. && sha256sum -c SHA256SUMS)
python3 -B tests/verify.py "$@"
