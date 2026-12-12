#!/bin/sh
# Shared behavioral checks for trusted native builds of the examples.
set -eu
dir=$1
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
printf 'Oil on Apple silicon\nAnswer 42\n' >"$tmp/expected"
"$dir/hello" >"$tmp/actual"
cmp "$tmp/actual" "$tmp/expected"

printf 'A\000B\377C\n' >"$tmp/small"
"$dir/mirror" <"$tmp/small" >"$tmp/actual"
cmp "$tmp/actual" "$tmp/small"
# Cross a page boundary with one long word, then send an embedded NUL.
printf '%05000d\nnext word\000\n' 0 >"$tmp/input"
for program in stream packed-stream; do
    "$dir/$program" <"$tmp/input" >"$tmp/actual"
    cmp "$tmp/actual" "$tmp/input"
done
printf '2 3 5012\n' >"$tmp/expected"
"$dir/wc" <"$tmp/input" >"$tmp/actual"
cmp "$tmp/actual" "$tmp/expected"

printf 'hello world\n\nlast\n' >"$tmp/expected"
status=0
"$dir/args" 'hello world' '' last >"$tmp/actual" || status=$?
test "$status" = 3
cmp "$tmp/actual" "$tmp/expected"
