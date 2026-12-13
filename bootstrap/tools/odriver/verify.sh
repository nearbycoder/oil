#!/usr/bin/env bash
# Build the reference tools on the host. Only odriver is installed for use.
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    "Linux x86_64") host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    "Linux aarch64") host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo "Requires Linux x64 or ARM64" >&2; exit 2 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
strict=(--must-use --strict-borrows)
seed="seeds/oil-$host"
"$seed" build "${strict[@]}" tools/ofmt/{io,lex,groups,layout,main}.oil -o "$tmp/ofmt"
"$seed" build "${strict[@]}" lib/utf8/{codec,packed}.oil \
    tools/oindex/{scan,declarations,links,query,buffer,json}.oil \
    tools/odoc/{search,options,comments,render,markdown,versions,diff,main}.oil -o "$tmp/odoc"
for target in "$host" "$other"; do
    mkdir "$tmp/$target"
    driver="$tmp/$target/odriver"
    tools/odriver/build.sh "$driver" "$target"
    python3 -IB tests/targets/check_elf.py "$target" "$driver"
    runner=()
    if [[ $target == "$other" ]]; then
        if [[ -z $emulator ]]; then
            echo "Built $target, skipped execution (no emulator configured)"
            continue
        fi
        runner=("$emulator")
    fi
    python3 -IB tools/odriver/verify.py "$tmp" "$target" "${runner[@]}"
done
