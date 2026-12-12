#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
bootstrap=$here/../../..
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
"$bootstrap/tools/oarray/build.sh" "$tmp/oarray"
# oarray accepts one program. Place every type before the first function.
cat "$here/types.oil" "$bootstrap/lib"/{statistics/statistics,ascii,parse_u64}.oil \
    "$here"/{budgets,compare,main}.oil | "$tmp/oarray"
