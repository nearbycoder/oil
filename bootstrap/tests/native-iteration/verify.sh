#!/bin/sh
set -eu
exec python3 -IB "$(dirname "$0")/verify.py" "$@"
