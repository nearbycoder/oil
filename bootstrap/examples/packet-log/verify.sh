#!/usr/bin/env bash
set -euo pipefail
unset CDPATH
here=$(cd -- "$(dirname -- "$0")" && pwd)
bootstrap=$here/../..
case $(uname -sm) in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 2 ;;
esac
(cd "$bootstrap" && sha256sum -c SHA256SUMS)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
flags=(--must-use --strict-borrows)

# oarray needs a single program with all declarations before the functions.
cat "$here/schema.oil" "$bootstrap/lib/wire/wire.oil" "$here/log.oil" "$here/main.oil" > "$tmp/input.oil"

verify() {
    local cpu=$1 runner=$2 target
    local out="$tmp/$cpu" seed="$bootstrap/seeds/oil-$cpu"
    local -a prefix=()
    if [[ -n $runner ]]; then prefix=("$runner"); fi
    mkdir "$out"
    OIL_RUNNER="$runner" OIL_SEED="$seed" "$bootstrap/tools/oarray/build.sh" "$out/oarray" "$cpu"
    "${prefix[@]}" "$out/oarray" < "$tmp/input.oil" > "$out/packet-log.oil"
    "${prefix[@]}" "$seed" check "${flags[@]}" "$out/packet-log.oil"
    for target in "$host" "$guest"; do
        "${prefix[@]}" "$seed" build "${flags[@]}" "$out/packet-log.oil" -o "$out/$target" --target "$target"
    done
    python3 -IB "$here/oracle.py" "${prefix[@]}" "$out/$cpu"
    echo "Verified packet-log on $cpu"
}

verify "$host" ''
if [[ -n $emulator ]]; then
    verify "$guest" "$emulator"
    for name in packet-log.oil "$host" "$guest"; do
        cmp "$tmp/$host/$name" "$tmp/$guest/$name"
    done
    echo 'Both toolchains produced identical lowered Oil and binaries per target.'
else
    echo "Built $guest. No emulator configured, skipping execution and comparisons."
fi
