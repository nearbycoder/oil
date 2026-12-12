#!/usr/bin/env bash
set -euo pipefail
exec python3 -IB "$(dirname "$0")/tests/verify.py"
