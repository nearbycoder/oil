#!/bin/sh
# Run only a test bundle built from trusted sources.
set -eu
if [ "$(uname -s)" != Darwin ]; then
    echo "Requires macOS with x86_64 execution support" >&2
    exit 2
fi
cd "$(dirname "$0")"
for program in hello args mirror stream packed-stream wc; do
    test "$(/usr/bin/lipo -archs "$program")" = x86_64
    /usr/bin/codesign --verify --strict --verbose=2 "$program"
done
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
printf 'Oil on macOS x64\nAnswer 42\n' >"$tmp/expected"
./hello >"$tmp/actual"
cmp "$tmp/actual" "$tmp/expected"
status=0
./args 'hello world' '' last >"$tmp/actual" || status=$?
test "$status" = 3
printf 'hello world\n\nlast\n' >"$tmp/expected"
cmp "$tmp/actual" "$tmp/expected"
printf 'A\000B\377C\n' >"$tmp/input"
./mirror <"$tmp/input" >"$tmp/actual"
cmp "$tmp/actual" "$tmp/input"
printf '%05000d\nnext word\000\n' 0 >"$tmp/input"
for program in stream packed-stream; do
    "./$program" <"$tmp/input" >"$tmp/actual"
    cmp "$tmp/actual" "$tmp/input"
done
printf '2 3 5012\n' >"$tmp/expected"
./wc <"$tmp/input" >"$tmp/actual"
cmp "$tmp/actual" "$tmp/expected"
echo 'Verified six x86_64 signatures and sample programs on macOS'
