#!/usr/bin/env bash
set -euo pipefail
unset CDPATH
cd -- "$(dirname -- "$0")/../.."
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
"seeds/oil-$host" build "${index[@]}" tools/oindex/main.oil -o "$tmp/oindex"
for target in "$host" "$other"; do
    [[ -n $target ]] || continue
    mkdir "$tmp/$target"
    tools/orename/build.sh "$tmp/$target" "$target"
    if [[ -n $emulator ]]; then
        "$emulator" "seeds/oil-$other" build "${index[@]}" tools/orename/{plan,render}.oil \
            -o "$tmp/$target/plan-cross" --target "$target"
        "$emulator" "seeds/oil-$other" build lib/json/{strings,parse,navigation,values}.oil \
            tools/orename/audit.oil -o "$tmp/$target/audit-cross" --target "$target"
        cmp "$tmp/$target/planner" "$tmp/$target/plan-cross"
        cmp "$tmp/$target/audit" "$tmp/$target/audit-cross"
    fi
done
python3 -IB tools/orename/verify.py "$tmp/oindex" "$host"
if [[ -n $emulator ]]; then
    python3 -IB tools/orename/verify.py "$tmp/oindex" "$other" "$emulator"
elif [[ -n $other ]]; then
    echo "Skipping $other execution and second-seed comparison without QEMU"
fi
