#!/bin/sh
# Run only a test bundle built from trusted sources.
set -eu
if [ "$(uname -s)" != Darwin ]; then
    echo "Requires macOS with x86_64 execution support" >&2
    exit 2
fi
cd "$(dirname "$0")"
for program in hello args mirror stream packed-stream wc capture signed-guards updates oil-macos-x64.macho; do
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
compiler="$PWD/oil-macos-x64.macho"
for stage in first second; do
    out="$tmp/$stage"
    OIL_SEED="$compiler" ./bootstrap/targets/macos-x64/rebuild.sh "$out"
    for program in prepare specialize oil-macos-x64 oil-macos-x64.macho; do
        /usr/bin/codesign --verify --strict "$out/$program"
    done
    cmp oil-macos-x64.macho "$out/oil-macos-x64"
    cmp oil-macos-x64.macho "$out/oil-macos-x64.macho"
    compiler="$out/oil-macos-x64"
done
for file in prepare specialize before.oil after.oil shared.oil; do
    cmp "$tmp/first/$file" "$tmp/second/$file"
done

# Exercise the last rebuilt compiler and compare against the cross builds.
for sample in capture signed-guards updates; do
    "$compiler" build --must-use --strict-borrows "$sample.oil" -o "$tmp/$sample"
    cmp "$sample" "$tmp/$sample"
done
./updates >"$tmp/actual"
cmp updates.out "$tmp/actual"
printf '%s\n' -6 10 -1 -1 >"$tmp/expected"
./signed-guards >"$tmp/actual"
cmp "$tmp/expected" "$tmp/actual"
printf '%s\316\273\nA\377\377\000\nOK\n' -9223372036854775808 >"$tmp/expected"
./capture >"$tmp/actual" 2>"$tmp/diagnostic"
cmp "$tmp/expected" "$tmp/actual"
printf diagnostic >"$tmp/expected"
cmp "$tmp/expected" "$tmp/diagnostic"
status=0
"$compiler" build field-guard.oil -o "$tmp/invalid" >"$tmp/actual" 2>"$tmp/diagnostic" || status=$?
test "$status" = 2
test ! -s "$tmp/actual"
test ! -e "$tmp/invalid"
grep -q '^possible division by zero ' "$tmp/diagnostic"
echo 'Verified nine x86_64 samples, a rejected field guard and two identical compiler rebuilds on macOS'
