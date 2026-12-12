#!/usr/bin/env bash
# Show changes of state in a log with a header and an end marker.
set -euo pipefail
cd "$(dirname "$0")"
export LC_ALL=C
case "$(uname -sm)" in
    "Linux x86_64") target=linux-x64 ;;
    "Linux aarch64") target=linux-arm64 ;;
    *) echo "This example needs Linux x64 or ARM64" >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for tool in head tail cut tr uniq paste wc; do
    "../../tools/o$tool/build.sh" "$tmp/o$tool" "$target"
done

# A state can reappear later. Only collapse consecutive duplicates.
summarize() {
    local prefix=$1
    "${prefix}tail" -n +2 states.csv |
        "${prefix}head" -n -1 |
        "${prefix}cut" -d, -f2 |
        "${prefix}tr" a-z A-Z |
        "${prefix}uniq" >"$tmp/changes"
    printf 'States visited: '
    "${prefix}wc" -l <"$tmp/changes"
    "${prefix}paste" -s -d '>' <"$tmp/changes"
}

case ${1:-} in
    '') summarize "$tmp/o" ;;
    --check)
        summarize "$tmp/o" >"$tmp/oil"
        summarize '' >"$tmp/gnu"
        cmp expected.txt "$tmp/oil"
        cmp "$tmp/gnu" "$tmp/oil"
        ;;
    *) echo "Usage: $0 [--check]" >&2; exit 2 ;;
esac
