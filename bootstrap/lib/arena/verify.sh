#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Expected Linux x64 or ARM64' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
seed="../../seeds/oil-$host"
other=("$emulator" "../../seeds/oil-$guest")
flags=(--must-use --strict-borrows)
sources=(arena.oil buffer.oil io.oil)
tests=(tests/check.oil tests/owner.oil tests/slots.oil tests/alignment.oil
    tests/buffer.oil tests/malformed.oil tests/model.oil tests/main.oil)

verify_program() {
    local name=$1
    shift
    local target binary
    local -a run
    "$seed" check "${flags[@]}" "${sources[@]}" "$@"
    if [[ -n $emulator ]]; then
        "${other[@]}" check "${flags[@]}" "${sources[@]}" "$@"
    fi
    for target in "$host" "$guest"; do
        binary="$d/$name-$target"
        "$seed" build "${flags[@]}" "${sources[@]}" "$@" -o "$binary" --target "$target"
        if [[ -n $emulator ]]; then
            "${other[@]}" build "${flags[@]}" "${sources[@]}" "$@" -o "$binary-cross" --target "$target"
            cmp "$binary" "$binary-cross"
        fi
        if [[ $target == "$host" ]]; then
            run=("$binary")
        elif [[ -n $emulator ]]; then
            run=("$emulator" "$binary")
        else
            echo "Compiled $guest. Set the guest emulator path for execution checks."
            continue
        fi
        case "$name" in
            allocator|limits)
                "${run[@]}" </dev/null >"$d/output"
                cmp /dev/null "$d/output"
                ;;
            streams)
                printf '\000ABC\377' >"$d/input"
                printf '\000ABC\377Z\000ABC\377\000\000' >"$d/expected"
                "${run[@]}" <"$d/input" >"$d/output"
                cmp "$d/expected" "$d/output"
                "${run[@]}" closed <&- >&-
                ;;
            hex)
                printf '%4096s\000V\377abc' '' >"$d/input"
                printf '20%.0s' {1..4096} >"$d/expected"
                printf '0056ff616263\n' >>"$d/expected"
                "${run[@]}" <"$d/input" >"$d/output"
                cmp "$d/expected" "$d/output"
                "${run[@]}" </dev/null >"$d/output"
                printf '\n' | cmp - "$d/output"
                ;;
            manifest)
                "${run[@]}" >"$d/output"
                cmp examples/manifest.txt "$d/output"
                ;;
        esac
        echo "Verified $name on $target"
    done
}

verify_program allocator "${tests[@]}"
verify_program limits tests/check.oil tests/limits.oil
verify_program streams tests/check.oil tests/streams.oil
verify_program hex examples/hex.oil
verify_program manifest examples/manifest.oil

sed -nE '/^fn [a-z]/ { s/ \{[^{]*$//; p; }' "${sources[@]}" >"$d/api.txt"
diff -u api.txt "$d/api.txt"

reject_call() {
    local capabilities=$1 expression=$2 expected=$3 status arch
    local -a compiler
    printf 'fn main()->unit needs{%s}{let result_value=%s;}\n' "$capabilities" "$expression" >"$d/bad.oil"
    for arch in "$host" "$guest"; do
        if [[ $arch == "$host" ]]; then
            compiler=("$seed")
        elif [[ -n $emulator ]]; then
            compiler=("${other[@]}")
        else
            continue
        fi
        status=0
        "${compiler[@]}" check --json "${flags[@]}" "${sources[@]}" "$d/bad.oil" >"$d/check" || status=$?
        if [[ $status != 2 ]] || ! grep -Fq "\"message\":\"$expected\"" "$d/check" ||
            ! grep -Fq 'bad.oil"' "$d/check"; then
            echo "Unexpected compiler response for $expression on $arch" >&2
            cat "$d/check" >&2
            exit 1
        fi
    done
}
reject_call stdout 'arena_new(0,100,1)' 'missing effect'
reject_call stdout 'arena_padding(1,8)' 'missing effect'
reject_call stdout 'arena_alloc_aligned(1,4,8)' 'missing effect'
reject_call stdout 'buf_pad_to(1,2,4,0)' 'missing effect'
reject_call stdout 'buf_snapshot(1,2,0,1,1)' 'missing effect'
reject_call native 'buf_read(1,2,1)' 'missing effect'
reject_call stdin 'buf_read(1,2,1)' 'missing effect'
reject_call native 'buf_write(1,2,0,1)' 'missing effect'
reject_call stdout 'buf_write(1,2,0,1)' 'missing effect'
reject_call native 'arena_alloc(arena_new(0,100,1),4)' 'invalid arguments'
reject_call native 'arena_alloc_aligned(1,4,false)' 'invalid arguments'
reject_call native 'buf_pad_to(1,2,8)' 'invalid arguments'
reject_call native 'buf_edit(1,2,0,0,1)' 'invalid arguments'
reject_call native 'arena_free(1)' 'invalid arguments'
discarded='discarded result (use it on every path or bind with let _discard_REASON)'
reject_call native 'buf_snapshot(1,2,0,1,1)' "$discarded"
reject_call native,stdin 'buf_read(1,2,1)' "$discarded"
echo "Verified public arena signatures, effects, arguments and result use"
