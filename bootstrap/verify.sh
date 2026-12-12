#!/usr/bin/env bash
# These are test tools. The compiler itself only needs the kernel.
set -euo pipefail
cd "$(dirname "$0")"
sha256sum -c SHA256SUMS
case "$(uname -m)" in
    x86_64) host=linux-x64 ;;
    aarch64) host=linux-arm64 ;;
    *) echo 'Need a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac
seed="$PWD/seeds/oil-$host"
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
for target in linux-x64 linux-arm64; do
    env -i "$seed" build oil.oil -o "$d/$target" --target "$target"
    cmp "$d/$target" "seeds/oil-$target"
    if readelf -l "$d/$target" | grep -Eq 'INTERP|DYNAMIC|RWE'; then exit 1; fi
done
# Empty PATH and a new directory. Check two successive compilers and an
# independent program. Each output path must be new.
first="$d/$host"
env -i "$first" build oil.oil -o "$d/default"
cmp "$first" "$d/default"
env -i "$first" <oil.oil >"$d/stdin"
cmp "$first" "$d/stdin"
env -i "$first" build oil.oil -o "$d/second" --target "$host"
env -i "$d/second" build oil.oil -o "$d/third" --target "$host"
cmp "$first" "$d/second"
cmp "$first" "$d/third"
"$d/third" build smoke.oil -o "$d/demo" --target "$host"
test "$("$d/demo" test)" = $'42\nOil'
test "$("$d/demo")" = 'missing argument'
sed 's/wrap_mul(x, 7)/wrap_mul(x, 8)/' smoke.oil >"$d/changed.oil"
"$first" build "$d/changed.oil" -o "$d/changed" --target "$host"
test "$("$d/changed" test)" = $'48\nOil'
if "$first" build smoke.oil -o "$d/changed"; then exit 1; fi
test "$("$d/changed" test)" = $'48\nOil'
reject() {
    printf '%s\n' "$1" >"$d/bad.oil"
    local rc=0
    "$first" build "$d/bad.oil" -o "$d/invalid" 2>"$d/message" || rc=$?
    test "$rc" = 2 && test ! -e "$d/invalid" && grep -q "$2" "$d/message" || {
        cat "$d/message" >&2
        echo "expected rejection of $1" >&2
        exit 1
    }
    if [[ -n ${QEMU_AARCH64:-} ]]; then
        rc=0
        "$QEMU_AARCH64" "$d/linux-arm64" build "$d/bad.oil" -o "$d/invalid" 2>"$d/arm-error" || rc=$?
        test "$rc" = 2 && test ! -e "$d/invalid" || exit 1
        cmp "$d/message" "$d/arm-error"
    fi
}
reject 'fn main() -> unit { print(1) }' 'missing effect'
reject 'fn bad(x:u64) -> u64 { x+1 }' 'overflow'
reject 'fn bad(x:u64) -> u64 { 3/x }' 'division'
reject 'fn main() -> unit { let x:u64 = false; }' 'type mismatch'
reject 'fn main() -> unit { let x = 18446744073709551616; }' 'integer overflow'
reject 'fn main() -> unit { let x = "open; }' 'unterminated'
reject 'fn main() -> unit { let x = main(); }' 'recursive call cycle'
reject 'fn main() -> unit { let x = 1; let x = 2; }' 'shadowed'
reject 'fn f(b:bool)->u64 { let n=if b {18446744073709551615} else {0}; n+1 }' 'overflow'
reject 'fn f(b:bool)->u64 { let n=if b {1} else {0}; 9/n }' 'division'
reject 'fn f(b:bool)->u64 { let n=if b {3} else {7}; n-4 }' 'underflow'
reject 'fn f(r:result)->u64 { let n=match r { ok(v){0} err(e){1} }; 4/n }' 'division'
reject 'fn f()->u64 { fold i in range(2) with n=0 { n+1 } }' 'overflow'
reject 'fn f()->result { fold i in range(2) with r=ok(0) { 1 } }' 'fold type changed'
reject 'fn f()->u64 { fold i in range(0) with n=0 { err(1) } }' 'fold type changed'
reject 'fn f()->result { fold i in range(2) with r=err(0) { ok(r) } }' '63-bit'
reject 'fn f()->result { fold i in range(2) with r=ok(0) { err(9223372036854775808) } }' '63-bit'
reject 'fn f()->result { fold i in range(2) with r=ok(0) { print(1); r } }' 'missing effect'
reject 'fn f()->bytes { fold i in range(2) with r="x" { r } }' 'invalid accumulator'
reject 'fn f()->u64 { fold i in range(5) with n=1 { 3-i } }' 'underflow'
reject 'fn f()->u64 { let n=1; n } fn g(n:u64)->u64 { n+1 }' 'overflow'
reject 'fn f(n:u64)->u64 { let copy=n; copy+1 }' 'overflow'
reject 'fn f()->u64 { let a=18446744073709551615; a+1 }' 'overflow'
"$first" build bounds.oil -o "$d/bounds" --target "$host"
bounds=$'1\n2\n3\n0\n6\n4\n4\n18446744073709551615'
test "$("$d/bounds")" = "$bounds"
folds=$'ok 0\nerr 9223372036854775807\nok 42\nerr 2\nerr 7'
"$first" build result-fold.oil -o "$d/folds"
test "$("$d/folds")" = "$folds"
guarded=$'aligned\n7\n0\n18446744073709551615\n1\n9\n10\n0'
"$first" build divisors.oil -o "$d/divisors" --target "$host"
test "$("$d/divisors")" = "$guarded"
loops=$'1\n2000000\n2000002\n0\n1\n2\n2'
"$first" build while.oil -o "$d/while" --target "$host"
test "$(ulimit -s 128; timeout 10 "$d/while")" = "$loops"
printf 'fn f(d:u64)->unit { while d>0 { let x=1/d; } } fn main()->unit { f(0) }' >"$d/proof.oil"
"$first" check "$d/proof.oil"
reject 'fn main()->unit { while 1 {} }' 'expected bool'
reject 'fn main()->unit { while false { 5 } }' 'while requires unit'
reject 'fn main()->unit { while cell(0)>0 {} }' 'missing effect'
reject 'fn main()->unit { while false { print(1) } }' 'missing effect'
reject 'fn f()->u64 { while false { let i=0; }; i }' 'unknown binding'
reject 'fn f(d:u64)->u64 { while d>0 { let x=1/d; }; 1/d }' 'division'
reject 'fn f(d:u64)->unit { while d==0 { let x=1/d; } }' 'division'
reject 'fn main()->unit { let x=bytes_from_cells(0,1); }' 'missing effect'
reject 'fn main()->unit { let x=bytes_remaining(); }' 'missing effect'
reject 'fn main()->unit needs {native} { let x=bytes_from_cells(0,true); }' 'invalid arguments'
reject 'fn main()->unit needs {native} { let x=redirect("file",2); }' 'missing effect'
output_modes() {
    local dest="$d/output-$1" rc mode
    shift
    (umask 022; "$@" "$dest" data)
    test "$(stat -c %a "$dest")" = 644
    test "$(cat "$dest")" = Oil
    (umask 077; "$@" "$dest-private" data)
    test "$(stat -c %a "$dest-private")" = 600
    (umask 022; "$@" "$dest-bin" exe)
    test "$(stat -c %a "$dest-bin")" = 755
    printf 'untouched' >"$dest"
    ln -s "$dest-missing" "$dest-link"
    for mode in data exe; do
        rc=0
        "$@" "$dest" "$mode" || rc=$?
        test "$rc" = 2 && test "$(cat "$dest")" = untouched || exit 1
        rc=0
        "$@" "$dest-link" "$mode" || rc=$?
        test "$rc" = 2 && test ! -e "$dest-missing" || exit 1
    done
    rc=0
    "$@" "$dest-invalid" bad || rc=$?
    test "$rc" = 2 && test ! -e "$dest-invalid" || exit 1
}
"$first" build tests/targets/output.oil -o "$d/out-host"
output_modes host "$d/out-host"
snapshots() {
    local arg rc
    test "$(printf key | "$@")" = $'key\nbey\n255\n1\n8388597'
    test "$("$@" fill)" = 0
    for arg in range start length full nul eof; do
        rc=0
        case "$arg" in
            nul) printf 'k\0y' | "$@" nul >"$d/invalid-snapshot" || rc=$? ;;
            eof) printf ke | "$@" eof >"$d/invalid-snapshot" || rc=$? ;;
            *) "$@" "$arg" </dev/null >"$d/invalid-snapshot" || rc=$? ;;
        esac
        test "$rc" = 2 && test ! -s "$d/invalid-snapshot" || exit 1
    done
}
"$first" build snapshots.oil -o "$d/snapshots"
snapshots "$d/snapshots"
reject 'fn f(d:u64)->u64 { 1%0 }' 'division'
reject 'fn f(d:u64)->u64 { if d>0 {1} else {1/d} }' 'division'
reject 'fn f(d:u64)->u64 { if d==0 {1%d} else {0} }' 'division'
reject 'fn f(d:u64)->u64 { if d!=0 {let x=1/d;}; 1/d }' 'division'
reject 'fn f(d:u64)->u64 { if d>=0 {1/d} else {0} }' 'division'
reject 'fn f(d:u64)->u64 { if d!=0 || true {1/d} else {0} }' 'division'
reject 'fn f(d:u64)->u64 { if d!=0 {1/(d-1)} else {0} }' 'division'
reject 'fn f(d:u64,y:u64)->u64 { if d!=0 {1%y} else {0} }' 'division'
reject 'fn f()->u64 { fold i in range(2) with d=1 { if d>0 { 1%d } else {1/d} } }' 'division'
printf 'fn base() -> u64 { 19 } // last line' >"$d/base.oil"
printf 'fn main() -> unit needs { stdout } { print(base()) }' >"$d/app.oil"
"$first" check "$d/base.oil" "$d/app.oil"
"$first" build "$d/base.oil" "$d/app.oil" -o "$d/app" --target "$host"
test "$("$d/app")" = 19
{ cat "$d/base.oil"; echo; cat "$d/app.oil"; } | "$first" >"$d/stdin-app"
cmp "$d/app" "$d/stdin-app"
"$first" build effects.oil -o "$d/effects" --target "$host"
expected=$'ready\n7\ndelivered\n42\n7'
test "$("$d/effects")" = "$expected"
handler='fn act(n:u64,service:bool)->result needs { stdout } { print(n); ok(1) }'
reject "$handler fn main()->unit { let x=run(defer(act,2),false); }" 'missing effect'
reject "$handler fn main()->unit needs { stdout } { let x=run(defer(act,2),1); }" 'wrong service'
reject "$handler fn main()->unit { let x=act(defer(act,2),true); }" 'invalid argument'
reject 'fn main()->unit { let x=ok(9223372036854775808); }' '63-bit'
reject 'fn main()->unit { let x=run(1,2); }' 'deferred'
reject 'fn main()->unit { let x=match ok(0) { ok(n){true} err(e){1} }; }' 'different types'
printf 'fn main()->unit needs {native,stdout} { let x=write_cells(4194303,2); }' >"$d/span.oil"
"$first" build "$d/span.oil" -o "$d/span" --target "$host"
rc=0
"$d/span" >"$d/bytes" || rc=$?
test "$rc" = 2 && test ! -s "$d/bytes" || exit 1
models/verify.sh "$d/third" "$host"
if [[ -n ${QEMU_AARCH64:-} ]]; then
    "$QEMU_AARCH64" "$d/linux-arm64" build tests/targets/output.oil -o "$d/out-arm"
    output_modes arm "$QEMU_AARCH64" "$d/out-arm"
    "$QEMU_AARCH64" "$d/linux-arm64" build snapshots.oil -o "$d/snapshots-arm"
    "$first" build snapshots.oil -o "$d/snapshots-cross" --target linux-arm64
    cmp "$d/snapshots-cross" "$d/snapshots-arm"
    snapshots "$QEMU_AARCH64" "$d/snapshots-arm"
    "$QEMU_AARCH64" "$d/linux-arm64" build while.oil -o "$d/while-arm"
    "$first" build while.oil -o "$d/while-cross" --target linux-arm64
    cmp "$d/while-cross" "$d/while-arm"
    test "$(timeout 15 "$QEMU_AARCH64" -s 131072 "$d/while-arm")" = "$loops"
    "$QEMU_AARCH64" "$d/linux-arm64" build divisors.oil -o "$d/divisors-arm"
    test "$("$QEMU_AARCH64" "$d/divisors-arm")" = "$guarded"
    "$QEMU_AARCH64" "$d/linux-arm64" build divisors.oil -o "$d/divisors-back" --target "$host"
    cmp "$d/divisors-back" "$d/divisors"
    "$QEMU_AARCH64" "$d/linux-arm64" <oil.oil >"$d/stdin-arm"
    cmp "$d/linux-arm64" "$d/stdin-arm"
    "$QEMU_AARCH64" "$d/linux-arm64" build "$d/base.oil" "$d/app.oil" -o "$d/arm-app"
    "$first" build "$d/base.oil" "$d/app.oil" -o "$d/cross-app" --target linux-arm64
    cmp "$d/arm-app" "$d/cross-app"
    "$QEMU_AARCH64" "$d/linux-arm64" build "$d/base.oil" "$d/app.oil" -o "$d/back-app" --target linux-x64
    "$first" build "$d/base.oil" "$d/app.oil" -o "$d/x64-app" --target linux-x64
    cmp "$d/back-app" "$d/x64-app"
    test "$("$QEMU_AARCH64" "$d/arm-app")" = 19
    "$QEMU_AARCH64" "$d/linux-arm64" build bounds.oil -o "$d/bounds-arm" --target linux-arm64
    test "$("$QEMU_AARCH64" "$d/bounds-arm")" = "$bounds"
    "$QEMU_AARCH64" "$d/linux-arm64" build result-fold.oil -o "$d/folds-arm"
    "$first" build result-fold.oil -o "$d/folds-cross" --target linux-arm64
    cmp "$d/folds-arm" "$d/folds-cross"
    test "$("$QEMU_AARCH64" "$d/folds-arm")" = "$folds"
    "$QEMU_AARCH64" "$d/linux-arm64" build effects.oil -o "$d/effects-arm" --target linux-arm64
    test "$("$QEMU_AARCH64" "$d/effects-arm")" = "$expected"
    "$QEMU_AARCH64" "$d/linux-arm64" build oil.oil -o "$d/from-arm" --target linux-arm64
    cmp "$d/from-arm" "$d/linux-arm64"
    "$QEMU_AARCH64" "$d/from-arm" build smoke.oil -o "$d/arm-demo" --target linux-arm64
    test "$("$QEMU_AARCH64" "$d/arm-demo" test)" = $'42\nOil'
    "$QEMU_AARCH64" "$d/from-arm" build oil.oil -o "$d/back" --target linux-x64
    cmp "$d/back" "$d/linux-x64"
    models/verify.sh "$d/from-arm" linux-arm64 "$QEMU_AARCH64"
fi
echo "Verified Oil self-build and executable behavior on $host"
