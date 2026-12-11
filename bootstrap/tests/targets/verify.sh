#!/usr/bin/env bash
# Standalone Linux test. Dependencies and optional emulators are in README.md.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
tests="$root/tests/targets"
case "$(uname -m)" in
    x86_64) host=linux-x64; guest=linux-arm64; emulator=${QEMU_ARM64:-${QEMU_AARCH64:-}} ;;
    aarch64) host=linux-arm64; guest=linux-x64; emulator=${QEMU_X64:-} ;;
    *) echo "Need a Linux x64 or ARM64 host" >&2; exit 1 ;;
esac

# Validate both inputs before executing either seed.
(cd "$root" && sha256sum -c SHA256SUMS)
for target in "$host" "$guest"; do
    python3 "$tests/check_elf.py" "$target" "$root/seeds/oil-$target"
done
python3 -B "$tests/test_elf.py"

umask 077
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Each build gets a new root, just two read-only files and an empty output
# directory. Even the previous generation's other files are inaccessible.
rebuild() {
    local compiler=$1 target=$2 out=$3
    mkdir "$out"
    bwrap --unshare-all --die-with-parent --new-session --clearenv \
        --ro-bind "$compiler" /oil --ro-bind "$root/oil.oil" /oil.oil \
        --bind "$out" /out --remount-ro / --chdir / -- \
        /oil build /oil.oil -o /out/oil --target "$target" </dev/null
    cmp "$root/seeds/oil-$target" "$out/oil"
}
rebuild "$root/seeds/oil-$host" "$host" "$tmp/first"
rebuild "$tmp/first/oil" "$host" "$tmp/second"
rebuild "$tmp/second/oil" "$guest" "$tmp/cross"
echo "Isolated $host self-build reproduced both seeds"

compilers=("$host")
if [[ -n $emulator ]]; then
    compilers+=("$guest")
else
    echo "SKIP $guest execution and second-seed comparisons (no emulator configured)"
fi
run_on() {
    local arch=$1
    shift
    if [[ $arch == "$host" ]]; then
        "$@"
    else
        "$emulator" "$@"
    fi
}
check_output() {
    local target=$1 exe=$2 name=$3 status=0
    run_on "$target" "$exe" <"$tmp/$name.in" >"$exe.out" 2>"$exe.err" || status=$?
    if [[ $status != 0 || -s $exe.err ]]; then
        echo "Unexpected exit status ($status) or stderr from $exe" >&2
        cat "$exe.err" >&2
        exit 1
    fi
    cmp "$tmp/$name.expected" "$exe.out"
}

# Independent expected outputs. Keep binary data and final newlines out of
# shell variables. Each 256-byte block starts at a different byte.
: >"$tmp/scalar.in"
printf '%s\n' 285 15 1844674407370955161 18446744073709551615 284 >"$tmp/scalar.expected"
python3 - "$tmp" <<'PY'
import sys
from pathlib import Path

tmp = Path(sys.argv[1])
data = bytes((i + i // 256) % 256 for i in range(4096))
(tmp / "bytes.in").write_bytes(data)
(tmp / "bytes.expected").write_bytes(data[::-1] + data[:1])
PY

for name in scalar bytes; do
    for target in "$host" "$guest"; do
        for compiler in "${compilers[@]}"; do
            exe="$tmp/$name.$target.from-$compiler"
            run_on "$compiler" "$root/seeds/oil-$compiler" build "$tests/$name.oil" \
                -o "$exe" --target "$target"
            python3 "$tests/check_elf.py" "$target" "$exe"
            if [[ $compiler != "$host" ]]; then
                cmp "$tmp/$name.$target.from-$host" "$exe"
            fi
            if [[ $target == "$host" || -n $emulator ]]; then
                check_output "$target" "$exe" "$name"
            fi
        done
    done
    echo "Verified $name builds for both targets and execution on ${compilers[*]}"
done
