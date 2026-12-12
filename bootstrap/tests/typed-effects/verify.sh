#!/usr/bin/env bash
# Accept a provisional seed directory, or rebuild both compilers in scratch.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
seeds=${1:-$tmp}
if [[ $seeds == "$tmp" ]]; then
    for target in "$host" "$guest"; do
        "$root/seeds/oil-$host" build "$root/oil.oil" -o "$tmp/oil-$target" --target "$target"
    done
fi

# The last step of a full plan sits right next to the recovery word count.
cat >"$tmp/handlers.oil" <<'OIL'
record Issue(id: u64, count: u64);
record Other(id: u64, count: u64);
fn start(n:u64,s:bool)->result<u64,Issue> { err(Issue(n,0)) }
fn again(e:Issue,s:bool)->result<u64,Issue> { err(Issue(e.id,wrap_add(e.count,1))) }
fn different(n:u64,s:bool)->result<u64,Other> { ok(n) }
fn wrong(e:Other,s:bool)->result<u64,Issue> { ok(e.id) }
fn change(e:Issue,s:bool)->result<u64,Other> { ok(e.id) }
fn code(n:u64,s:bool)->result { ok(n) }
fn boolean(n:u64,s:bool)->result<bool,Issue> { ok(s) }
fn wrapped(e:result<u64,Issue>,s:bool)->result<u64,Issue> { e }
fn generic<T>(e:T,s:bool)->result<u64,Issue> { ok(0) }
fn service<T>(e:Issue,s:T)->result<u64,Issue> { ok(0) }
fn noisy(e:Issue,s:bool)->result<u64,Issue> needs { stdout } { print(e.id); ok(0) }
fn limited(e:Issue,s:u64[1..=3])->result<u64,Issue> { ok(0) }
fn number(n:u64,s:u64)->result<u64,Issue> { ok(n) }
fn other_service(e:Issue,s:bytes)->result<u64,Issue> { ok(0) }
fn consume(value:result)->result { value }
fn missing(n:u64,s:bool)->result<u64,bytes> { err("missing") }
fn wrong_scalar(n:bool,s:bool)->result<u64,bytes> { ok(1) }
fn change_scalar(n:bytes,s:bool)->result<u64,bool> { err(s) }
fn denied(n:u64,s:bool)->result<u64,bool> { err(s) }
fn buffer(n:u64,s:bool)->result<u64,slice> { err(packed_slice(0,2)) }
fn borrow_error(borrow v:slice,s:bool)->result<u64,slice> { ok(slice_len(v)) }
OIL
chain='defer(start,18446744073709551615)'
for i in {1..31}; do chain="recover($chain,again)"; done
cat "$tmp/handlers.oil" >"$tmp/full.oil"
cat >>"$tmp/full.oil" <<OIL
fn main()->unit needs { stdout } {
    match run($chain,true) {
        ok(n) { print(n) }
        err(e) { print(e.id); print(e.count) }
    }
}
OIL
printf '%s\n' 18446744073709551615 31 >"$tmp/full.out"

# A numeric syscall adapter returns a packed result, unlike a user handler.
cat >"$tmp/numeric.oil" <<'OIL'
fn fallback(code:u64,limit:u64)->result { ok(wrap_add(code,limit)) }
fn main()->unit needs { native, stdout } {
    match run(recover(defer(capture_begin,4194304),fallback),1) {
        ok(n) { print(n) }
        err(e) { print(e) }
    }
}
OIL
printf '23\n' >"$tmp/numeric.out"

reject() {
    local status=0 target
    printf 'fn main()->unit { let p=defer(start,1); let x=%s; }\n' "$1" >"$tmp/bad.oil"
    local files=("$tmp/handlers.oil" "$tmp/bad.oil")
    "${compiler[@]}" check --json "${files[@]}" >"$tmp/error" || status=$?
    if [[ $status != 2 ]] || ! grep -Fq "\"message\":\"$2\"" "$tmp/error"; then
        echo "Expected '$2' for $1" >&2
        cat "$tmp/error" >&2
        exit 1
    fi
    for target in "$host" "$guest"; do
        status=0
        "${compiler[@]}" build "${files[@]}" -o "$tmp/invalid" --target "$target" 2>"$tmp/log" || status=$?
        [[ $status == 2 && ! -e $tmp/invalid ]] && grep -Fq "$2" "$tmp/log" || {
            echo "Unexpected build result for $1 on $target" >&2
            cat "$tmp/log" >&2
            exit 1
        }
    done
}

for cpu in "$host" "$guest"; do
    runner=()
    if [[ $cpu == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built for $guest, skipping execution without an emulator"
            continue
        fi
        runner=("$emulator")
    fi
    compiler=("${runner[@]}" "$seeds/oil-$cpu")
    for source in "$here"/*.oil "$tmp/full.oil" "$tmp/numeric.oil"; do
        "${compiler[@]}" check "$source"
        for target in "$host" "$guest"; do
            exe="$tmp/${source##*/}-$target"
            "${compiler[@]}" build "$source" -o "$exe-$cpu" --target "$target"
            if [[ $cpu == "$guest" ]]; then cmp "$exe-$host" "$exe-$guest"; fi
            if [[ $target == "$cpu" ]]; then
                "${runner[@]}" "$exe-$cpu" >"$tmp/out"
                cmp "${source%.oil}.out" "$tmp/out"
            fi
        done
    done
    recovery='recovery handler must accept the plan error and one or two services and return result'
    reject 'defer(boolean,1)' 'handler must accept u64 and one or two services and return result'
    reject 'and_then(p,different)' 'mismatched handler result'
    reject 'and_then(p,code)' 'mismatched handler result'
    reject 'and_then(defer(code,0),start)' 'mismatched handler result'
    reject 'recover(p,change)' 'mismatched handler result'
    reject 'recover(p,wrong)' 'recovery handler input type mismatch'
    reject 'recover(p,wrapped)' 'recovery handler input type mismatch'
    reject 'recover(p,generic)' 'recovery handler input type mismatch'
    reject 'recover(p,service)' "$recovery"
    reject 'recover(p,code)' "$recovery"
    reject 'recover(defer(missing,1),wrong_scalar)' "$recovery"
    reject 'recover(defer(missing,1),change_scalar)' 'mismatched handler result'
    reject 'and_then(defer(missing,1),denied)' 'mismatched handler result'
    reject 'recover(defer(buffer,1),borrow_error)' "$recovery"
    reject 'recover(defer(number,1),limited)' 'handler requires unrestricted parameters'
    reject 'recover(p,other_service)' 'mismatched service'
    reject 'run(recover(p,noisy),true)' 'missing effect for run'
    reject 'consume(run(p,true))' 'result argument mismatch'
    reject "recover($chain,again)" 'effect limit'
    echo "Verified typed effects with $cpu for both Linux targets"
done
