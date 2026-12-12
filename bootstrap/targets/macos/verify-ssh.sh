#!/usr/bin/env bash
# Use an existing, trusted SSH destination with receive.py installed.
set -euo pipefail
if [[ $# != 1 || -z $1 || $1 == -* ]]; then
    echo "Usage: $0 SSH_HOST" >&2
    exit 2
fi
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
remote=(ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10 "$1")
"${remote[@]}" oil-darwin-info
./verify.sh --bundle "$tmp/suite"
tar --format=ustar -C "$tmp/suite" -cf - . | "${remote[@]}" oil-darwin-check
