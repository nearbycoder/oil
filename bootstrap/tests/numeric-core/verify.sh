#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../../.."
(cd bootstrap && sha256sum -c SHA256SUMS)
exec python3 -IB bootstrap/tests/numeric-core/verify.py "$@"
