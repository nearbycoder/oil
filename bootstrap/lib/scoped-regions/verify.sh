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
lib=(../regions/regions.oil scoped.oil)

check() {
    "${compiler[@]}" check --json --all "${flags[@]}" "${lib[@]}" "$@" >"$d/report" ||
        { cat "$d/report" >&2; exit 1; }
}

# Check the refusal in the caller, then check the corresponding repair.
refuse() {
    local status=0
    printf '%s\nfn main() -> unit {}\n' "$3" >"$d/caller.oil"
    "${compiler[@]}" check --json "${flags[@]}" "${lib[@]}" "$d/caller.oil" >"$d/error" || status=$?
    if [[ $status != 2 ]] || ! grep -Fq "\"code\":\"$1\"" "$d/error" ||
       ! grep -Fq "\"message\":\"$2" "$d/error" || ! grep -Fq 'caller.oil"' "$d/error"; then
        cat "$d/caller.oil" "$d/error" >&2
        exit 1
    fi
    printf '%s\nfn main() -> unit {}\n' "$4" >"$d/control.oil"
    check "$d/control.oil"
}

weave() {
    local status=0 expected=$1
    printf '%s' "$2" >"$d/expected"
    shift 2
    "${runner[@]}" "$d/weave-$cpu-$cpu" "$@" >"$d/output" 2>"$d/error" || status=$?
    [[ $status == "$expected" ]] || { echo "Expected exit $expected, got $status" >&2; exit 1; }
    cmp "$d/expected" "$d/output"
    cmp /dev/null "$d/error"
}

for cpu in "$host" "$guest"; do
    runner=()
    if [[ $cpu == "$guest" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $guest. Set its emulator path to compare seeds and run that target."
            continue
        fi
        runner=("$emulator")
    fi
    compiler=("${runner[@]}" "../../seeds/oil-$cpu")
    refuse check 'result requires a u64 payload' \
        'fn out(p: ScopedPair) -> result needs { native } { let v = scoped_left(p); scoped_finish(p, ok(v)) }' \
        'fn out(p: ScopedPair) -> result needs { native } { let v = scoped_left(p); scoped_finish(p, scoped_get(v, 0)) }'
    refuse check 'record argument mismatch' \
        'fn read(p: ScopedPair) -> result needs { native } { scoped_get(p, 0) }' \
        'fn read(p: ScopedPair) -> result needs { native } { scoped_get(scoped_left(p), 0) }'
    refuse name 'unknown function' \
        'fn read(v: ScopedView) -> result needs { native } { address(v, 0, 1) }' \
        'fn read(v: ScopedView) -> result needs { native } { scoped_get(v, 0) }'
    refuse effect 'missing effect' \
        'fn read(v: ScopedView) -> result { scoped_get(v, 0) }' \
        'fn read(v: ScopedView) -> result needs { native } { scoped_get(v, 0) }'
    refuse discarded-result 'discarded result' \
        'fn end(p: ScopedPair) -> unit needs { native } { let r = scoped_finish(p, ok(0)); }' \
        'fn end(p: ScopedPair) -> result needs { native } { let r = scoped_finish(p, ok(0)); r }'
    refuse check 'borrowed slice escapes block' \
        'fn read(d: slice) -> slice { borrow v = d; let copy = v; copy }' \
        'fn read(d: slice) -> u64 { borrow v = d; let copy = v; slice_len(copy) }'

    for name in contracts probe weave; do
        sources=(tests/check.oil "tests/$name.oil")
        if [[ $name == weave ]]; then sources=(weave.oil); fi
        check "${sources[@]}"
        for target in "$host" "$guest"; do
            image="$d/$name-$target"
            "${compiler[@]}" build "${flags[@]}" "${lib[@]}" "${sources[@]}" \
                -o "$image-$cpu" --target "$target"
            if [[ $cpu == "$guest" ]]; then cmp "$image-$host" "$image-$guest"; fi
        done
    done
    "${runner[@]}" "$d/contracts-$cpu-$cpu" >"$d/output"
    cmp /dev/null "$d/output"
    python3 -B tests/model.py "${runner[@]}" "$d/probe-$cpu-$cpu"
    weave 0 $'abcdef\n' ace bdf
    weave 0 $'\n' '' ''
    weave 22 '' odd no
    weave 34 '' "$(printf '%0257d' 0)" ''
    echo "Verified scoped regions and caller checks on $cpu"
done
