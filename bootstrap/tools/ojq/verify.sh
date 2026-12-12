#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
script=$PWD
cd ../..
sha256sum -c SHA256SUMS
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
strict=(--must-use --strict-borrows)
compile() {
    local program=$1
    shift
    local files=(lib/ascii.oil)
    if [[ "$program" == ojq ]]; then
        files+=(lib/utf8/unicode/{category,classify,fold_data}.oil tools/oawk/number.oil)
    fi
    for src in "$@"; do files+=("$script/$src"); done
    for arch in "$host" "$other"; do
        "./seeds/oil-$host" build "${strict[@]}" "${files[@]}" -o "$tmp/$program-$arch" --target "$arch"
        if readelf -l "$tmp/$program-$arch" | grep -Eq 'INTERP|DYNAMIC|RWE'; then
            echo "$program-$arch is not a freestanding Oil image" >&2
            exit 1
        fi
    done
    if [[ -n "$emulator" ]]; then
        "$emulator" "./seeds/oil-$other" build "${strict[@]}" "${files[@]}" -o "$tmp/$program-guest"
        cmp "$tmp/$program-$other" "$tmp/$program-guest"
    fi
}

compile scan scan.oil tests/scan.oil
compile read scan.oil read.oil tests/read.oil
compile output scan.oil read.oil output.oil tests/output.oil
compile compare scan.oil read.oil output.oil query.oil tests/compare.oil
compile ojq scan.oil read.oil output.oil query.oil contracts.oil builtins.oil regex.oil stream.oil expression.oil main.oil
python3 "$script/tests/builtins.py"
python3 "$script/tests/regex.py" --cli
python3 "$script/tests/check.py" "$tmp" "$host"
python3 -B "$script/tests/selector_errors.py" "$tmp" "$host"
python3 -B "$script/tests/try_prefix.py" "$tmp" "$host"
python3 -B "$script/tests/select_projection.py" "$tmp" "$host"
python3 "$script/tests/contracts.py" "$tmp" "$host"
python3 "$script/tests/stream.py" "$tmp" "$host"
python3 -B "$script/tests/compatibility.py" "$tmp" "$host"
if [[ -n "$emulator" ]]; then
    python3 "$script/tests/check.py" "$tmp" "$other" "$emulator"
    python3 -B "$script/tests/selector_errors.py" "$tmp" "$other" "$emulator"
    python3 -B "$script/tests/try_prefix.py" "$tmp" "$other" "$emulator"
    python3 -B "$script/tests/select_projection.py" "$tmp" "$other" "$emulator"
    python3 "$script/tests/contracts.py" "$tmp" "$other" "$emulator"
    python3 "$script/tests/stream.py" "$tmp" "$other" "$emulator"
    python3 -B "$script/tests/compatibility.py" "$tmp" "$other" "$emulator"
else
    echo "Skipped $other execution (set QEMU_AARCH64 or QEMU_X86_64)"
fi
