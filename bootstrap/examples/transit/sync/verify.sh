#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
python3 -IB "$here/build.py" "$work/build" "$@" >&2
python3 -IB "$here/verify.py" "$work/build"
