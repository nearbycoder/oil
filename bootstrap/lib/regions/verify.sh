#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf -- "$d"' EXIT
flags=(--must-use --strict-borrows)
printf '\000aB\377\n' >"$d/input"
printf '%4094sabc\000z\377A\n' '' >"$d/stream"
printf '%4094sABC\000Z\377A\n' '' >"$d/expected"

reject_source() {
    local code=$1 detail=$2 status=0
    cat >"$d/bad.oil"
    "${compiler[@]}" check --json "${flags[@]}" regions.oil "$d/bad.oil" >"$d/error" || status=$?
    if [[ $status != 2 ]] || ! grep -Fq "\"code\":\"$code\"" "$d/error" ||
        ! grep -Fq 'bad.oil"' "$d/error" || ! grep -Fq "$detail" "$d/error"; then
        cat "$d/bad.oil" "$d/error" >&2
        exit 1
    fi
}

reject_call() {
    reject_source "$3" "\"message\":\"$4\"" <<<"fn main() -> unit needs { $1 } { let r = $2; }"
}

upper_error() {
    local expected=$1 status=0
    "${runner[@]}" "$d/upper-$cpu-$cpu" || status=$?
    if [[ $status != "$expected" ]]; then
        echo "Expected upper to exit $expected on $cpu, got $status" >&2
        exit 1
    fi
}

for cpu in "$host" "$guest"; do
    compiler=("../../seeds/oil-$cpu")
    if [[ $cpu == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built both targets. Set the guest emulator path to run $guest too."
            continue
        fi
        compiler=("$emulator" "${compiler[@]}")
    fi
    reject_call stdout 'region_open(0,8)' effect 'missing effect'
    reject_call stdout 'region_finish(1,ok(0))' effect 'missing effect'
    reject_call native 'region_read(1,0,1)' effect 'missing effect'
    reject_call native 'region_write(1,0,1)' effect 'missing effect'
    reject_call native 'region_finish(1,42)' check 'invalid arguments'
    # Pin the diagnostic to the unused local or the body skipped by a failed try.
    reject_source discarded-result '"line":1,"column":42}' <<'OIL'
fn main() -> unit needs { native } { let r = region_finish(1, err(5)); }
OIL
    reject_source discarded-result '"line":1,"column":21}' <<'OIL'
fn finish(key: u64, body: result) -> result needs { native } {
    let size = try region_len(key);
    region_finish(key, body)
}
fn main() -> unit {}
OIL
    reject_source check '"message":"cannot write to slice while borrowed"' <<'OIL'
fn finish(key: u64, data: slice) -> result needs { native } {
    borrow view = data;
    region_finish(key, slice_put(data, 0, 1))
}
fn main() -> unit {}
OIL
    for name in tests upper; do
        "${compiler[@]}" check "${flags[@]}" regions.oil "$name.oil"
        for target in "$host" "$guest"; do
            bin="$d/$name-$target"
            "${compiler[@]}" build "${flags[@]}" regions.oil "$name.oil" -o "$bin-$cpu" --target "$target"
            if [[ $cpu == "$guest" ]]; then cmp "$bin-$host" "$bin-$guest"; fi
        done
    done
    runner=()
    if [[ $cpu == "$guest" ]]; then runner=("$emulator"); fi
    "${runner[@]}" "$d/tests-$cpu-$cpu" <"$d/input" >"$d/actual"
    cmp "$d/input" "$d/actual"
    "${runner[@]}" "$d/tests-$cpu-$cpu" closed <&- >&-
    "${runner[@]}" "$d/upper-$cpu-$cpu" <"$d/stream" >"$d/actual"
    cmp "$d/expected" "$d/actual"
    "${runner[@]}" "$d/upper-$cpu-$cpu" </dev/null >"$d/actual"
    cmp /dev/null "$d/actual"
    upper_error 9 <&- >"$d/actual"
    cmp /dev/null "$d/actual"
    upper_error 9 <"$d/input" >&-
    upper_error 28 <"$d/input" >/dev/full
    echo "Verified strict region checks, lifetimes, bounds and streams on $cpu"
done
