#!/usr/bin/env bash
set -euo pipefail
editor=bootstrap/examples/transit/editor
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
VERIFY_PEER="$work/peer" "$editor/build.sh" "$work/build"
python3 "$editor/verify.py" "$work"
