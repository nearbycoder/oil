#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../../.."
exec python3 -IB bootstrap/tools/omigrate/verify.py "$@"
