#!/usr/bin/env bash
set -euo pipefail
dir=$(cd -- "$(dirname -- "$0")" && pwd)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
compiler=${1:-"$dir/../../seeds/oil-$host"}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

cat >"$tmp/plan.expected" <<'OUTPUT'
request
ready
destination
policy
check north
deliver north
sent 42
check south
recover south
recovered 7
check west
unhandled error 7
digits 46
OUTPUT
printf '%s\n' ready 7 delivered 42 7 >"$tmp/effects.expected"
for source in "$dir/plan.oil" "$dir/../../effects.oil"; do
    name=$(basename "$source" .oil)
    "$compiler" check "$source"
    for target in "$host" "$guest"; do
        exe="$tmp/$name-$target"
        "$compiler" build "$source" -o "$exe" --target "$target"
        if [[ $target == "$host" ]]; then
            "$exe" >"$tmp/out"
        elif [[ -n $emulator ]]; then
            "$emulator" "$exe" >"$tmp/out"
        else
            echo "Built $name for $guest, skipping execution without an emulator"
            continue
        fi
        cmp "$tmp/$name.expected" "$tmp/out"
        echo "Verified $name on $target"
    done
done

cat >"$tmp/handlers.oil" <<'OIL'
fn pair(n:u64,a:bytes,b:bool)->result { ok(1) }
fn first(n:u64,a:u64,b:bool)->result { ok(1) }
fn second(n:u64,a:bytes,b:u64)->result { ok(1) }
fn single(n:u64,a:bool)->result { ok(1) }
fn noisy(n:u64,a:bytes,b:bool)->result needs { stdout } { print(a); ok(1) }
fn invalid_a(n:u64,a:result,b:bool)->result { ok(1) }
fn invalid_b(n:u64,a:bytes,b:slice)->result { ok(1) }
fn invalid_input(n:bool,a:bytes,b:bool)->result { ok(1) }
fn invalid_output(n:u64,a:bytes,b:bool)->u64 { 1 }
fn extra(n:u64,a:bytes,b:bool,c:u64)->result { ok(1) }
OIL
reject() {
    local status=0
    printf 'fn main()->unit { let p=defer(pair,1); let x=%s; }\n' "$1" >"$tmp/bad.oil"
    "$compiler" check --json "$tmp/handlers.oil" "$tmp/bad.oil" >"$tmp/error" || status=$?
    if [[ $status != 2 ]] || ! grep -Fq "\"message\":\"$2\"" "$tmp/error"; then
        echo "Expected '$2' for $1" >&2
        cat "$tmp/error" >&2
        exit 1
    fi
}
reject 'run(p)' 'missing service'
reject 'run(p,,true)' 'missing service'
reject 'run(p,"a")' 'missing second service'
reject 'run(p,"a",)' 'missing second service'
reject 'run(p,"a",true,1)' 'too many services'
reject 'run(defer(single,0),true,false)' 'too many services'
reject 'run(p,true,"a")' 'wrong service type'
reject 'run(p,"a",1)' 'wrong service type'
for op in and_then recover; do
    for handler in first second single; do
        reject "$op(p,$handler)" 'mismatched service'
    done
    reject "$op(defer(single,0),pair)" 'mismatched service'
    reject "run($op(p,noisy),\"a\",true)" 'missing effect for run'
done
for handler in invalid_a invalid_b invalid_input invalid_output extra; do
    reject "defer($handler,0)" 'handler must accept u64 and one or two services and return result'
done
echo 'Verified service arity, types and required effects'
