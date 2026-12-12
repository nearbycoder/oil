#!/usr/bin/env bash
# Compare two native compilers built from identical inputs except sha256.oil.
set -euo pipefail
rounds=${2-51}
if [[ $# -lt 1 || $# -gt 2 || -z $1 || $1 == -* || ! $rounds =~ ^[1-9][0-9]*$ ]]; then
    echo "Usage: $0 SSH_HOST [ROUNDS]" >&2
    exit 2
fi

cd "$(dirname "$0")/../.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
target=bootstrap/targets/macos
"$target/rebuild.sh" "$work/after" >&2
cmp "$work/after/oil-macos" bootstrap/seeds/oil-macos-arm64 >&2
git show db2f137:bootstrap/targets/macos/sha256.oil >"$work/original.oil"
git rev-parse db2f137^{commit} >"$work/revision"
printf '%s\n' "$rounds" >"$work/rounds"
cp bench/macos/{run,compare}.py "$target/verify.py" "$work/"
mkdir "$work/cases"
cp "$target"/{args,mirror,stream,packed-stream,counts,wc,prepare,sha_test}.oil "$work/cases/"
tar -C "$work" -czf - after/{src,sources.txt,oil-macos,hello.oil} original.oil \
    revision rounds run.py compare.py verify.py cases | \
    ssh -T -o BatchMode=yes -o ConnectTimeout=10 "$1" '
        set -eu
        work=$(mktemp -d)
        cleanup() { rm -rf "$work"; }
        trap cleanup EXIT
        tar -C "$work" -xzf -
        cd "$work"
        python3 -EsB compare.py
    '
