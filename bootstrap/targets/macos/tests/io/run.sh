#!/bin/sh
# Run from a copied suite with the absolute path of the native compiler.
set -eu
if [ "$#" -ne 1 ] || [ ! -x "$1" ]; then
    echo 'Usage: run.sh /path/to/oil-macos' >&2
    exit 2
fi
exec python3 -IB "$(dirname "$0")/verify.py" "$1"
