#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

compiler=${1:-${OIL:-}}
if [[ -z $compiler ]]; then
    (cd "$root" && sha256sum -c SHA256SUMS)
    compiler="$tmp/oil"
    "$root/seeds/oil-$host" build "$root/oil.oil" -o "$compiler"
fi

cat >"$tmp/expected" <<'OUTPUT'
discount paid ok 42
err 0
discount err 7
err 9223372036854775807
41
9223372036854775807
0
visit 0 keep visit 1 visit 2 err 9
err 18446744073709551615
18446744073709551615
ok 18446744073709551614
err 18446744073709551615
ok 18446744073709551614
err 18446744073709551615
OUTPUT

reject() {
    local status=0
    printf '%s\nfn main() -> unit {}\n' "$2" >"$tmp/bad.oil"
    "$compiler" build "$tmp/bad.oil" -o "$tmp/invalid" --target "$target" 2>"$tmp/message" || status=$?
    if [[ $status != 2 || -e "$tmp/invalid" ]] || ! grep -Fq "$1" "$tmp/message"; then
        echo "Expected $target to reject $2 with '$1'" >&2
        cat "$tmp/message" >&2
        exit 1
    fi
}

"$compiler" check "$here/bindings.oil"
for target in "$host" "$guest"; do
    "$compiler" build "$here/bindings.oil" -o "$tmp/$target" --target "$target"
    reject 'try expects result' 'fn f()->result { let x=try 1; ok(x) }'
    reject 'try binding cannot have a type annotation' 'fn f()->result { let x:u64=try ok(1); ok(x) }'
    reject 'block containing try must return result' 'fn f()->unit { let x=try ok(1); }'
    reject 'block containing try must return result' 'fn f()->u64 { let x=try ok(1); x }'
    reject 'block containing try must return result' 'fn f()->result { let y=if true { let x=try ok(1); x } else { 0 }; ok(y) }'
    reject 'shadowed binding' 'fn f(x:result)->result { let x=try x; ok(x) }'
    reject 'unknown binding' 'fn f()->result { let r=if true { let x=try ok(1); ok(x) } else { err(2) }; ok(x) }'
    reject 'addition overflow' 'fn f(r:result)->result { let x=try r; ok(x+1) }'
    reject 'missing effect' 'fn f()->result { let x=try write_error("x"); ok(x) }'
    reject 'missing effect for run' 'fn h(x:u64,s:bool)->result needs{stdout} { print(x); ok(1) } fn f()->result { let x=try run(defer(h,0),true); ok(x) }'
    reject 'missing effect' 'fn f()->result { let x=try err(1); print(x); ok(x) }'
    if [[ $target == "$host" ]]; then
        runner=()
    elif [[ -n $emulator ]]; then
        runner=("$emulator")
    else
        echo "Checked $target builds, skipping execution without QEMU"
        continue
    fi
    "${runner[@]}" "$tmp/$target" >"$tmp/actual" 2>"$tmp/errors"
    test ! -s "$tmp/errors"
    cmp "$tmp/expected" "$tmp/actual"
    echo "Verified try on $target"
done
