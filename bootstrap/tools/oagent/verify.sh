#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    'Darwin arm64') host=macos-arm64; other=; emulator= ;;
    *) echo 'Need Linux x64/ARM64 or Apple silicon' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
index=(tools/oindex/{scan,declarations,links,query,buffer,json}.oil
       tools/olint/builtins.oil tools/oindex/rename.oil)
for target in "$host" "$other"; do
    [[ -n $target ]] || continue
    for helper in context label rewrite oindex; do
        entry=tools/oagent/$helper.oil
        if [[ $helper == oindex ]]; then entry=tools/oindex/main.oil; fi
        build=(build "${index[@]}" "$entry" -o "$tmp/$helper-$target")
        if [[ $target != macos-arm64 ]]; then build+=(--target "$target"); fi
        "seeds/oil-$host" "${build[@]}"
        if [[ -n $emulator ]]; then
            "$emulator" "seeds/oil-$other" build "${index[@]}" "$entry" -o "$tmp/cross" --target "$target"
            cmp "$tmp/$helper-$target" "$tmp/cross"
            rm -- "$tmp/cross"
        fi
    done
    # Apple ships Bash 3.2, where an empty array fails with nounset.
    set --
    if [[ $target != "$host" ]]; then
        if [[ -z $emulator ]]; then echo "Skipping $target execution without QEMU"; continue; fi
        set -- "$emulator"
    fi
    python3 -B tools/oagent/test_context.py "$tmp/context-$target" "$tmp/oindex-$target" "$@"
    python3 -B tools/oagent/test_rewrite.py "$tmp/rewrite-$target" "$@"
    python3 -B tools/oagent/test_label.py "$tmp/label-$target" "$@"
    python3 -IB tools/oagent/verify.py "$target" "$@"
done
python3 -IB tools/oagent/verify.py
