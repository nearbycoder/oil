#!/usr/bin/env bash
set -euo pipefail
exec python3 -IB "$(dirname -- "$0")/verify.py" "$@"
