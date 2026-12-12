#!/usr/bin/env bash
# Cross-compile locally, then run this build on the selected Apple silicon Mac.
set -euo pipefail
if [[ $# != 1 || -z $1 || $1 == -* ]]; then
    echo "Usage: $0 SSH_HOST" >&2
    exit 2
fi
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
./verify.sh --bundle "$tmp/suite"
tar -C "$tmp" -czf - suite | ssh -T -o BatchMode=yes -o ConnectTimeout=10 "$1" '
    set -eu
    test "$(uname -sm)" = "Darwin arm64" || { echo "Requires native macOS ARM64" >&2; exit 2; }
    sw_vers -productVersion
    work=$(mktemp -d)
    cleanup() { rm -rf "$work"; }
    trap cleanup EXIT
    tar -C "$work" -xzf -
    sh "$work/suite/verify-macos.sh" --suite "$work/suite"
'
