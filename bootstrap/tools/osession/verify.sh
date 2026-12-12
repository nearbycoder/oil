#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    'Darwin arm64') host=macos-arm64; other=; emulator= ;;
    *) echo 'Need Linux x64/ARM64 or Apple silicon' >&2; exit 1 ;;
esac
benchmark=${1:-}
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
index=(tools/oindex/{scan,declarations,links,query,buffer,json}.oil)
for target in "$host" "$other"; do
    [[ -n $target ]] || continue
    echo "Building $target"
    tools/osession/build.sh "$tmp/session-$target" "$target"
    if [[ $target == linux-* ]]; then
        python3 -IB tests/targets/check_elf.py "$target" "$tmp/session-$target"
    fi
    set --
    if [[ $target != "$host" ]]; then
        if [[ -z $emulator ]]; then echo "Skipped execution on $target (no emulator)"; continue; fi
        set -- --target "$target"
    fi
    "${OIL:-seeds/oil-$host}" build "${index[@]}" tools/oagent/context.oil -o "$tmp/context-$target" "$@"
    "${OIL:-seeds/oil-$host}" build "${index[@]}" tools/olint/builtins.oil tools/oindex/{rename,main}.oil -o "$tmp/index-$target" "$@"
    set --
    if [[ $target != "$host" ]]; then set -- "$emulator"; fi
    python3 -IB tools/osession/verify.py "$tmp/session-$target" "$tmp/context-$target" "$tmp/index-$target" "$@"
    if [[ $target == "$host" && $benchmark == --bench ]]; then
        python3 -IB tools/osession/benchmark.py "$tmp/session-$target" "$tmp/context-$target"
    fi
done
