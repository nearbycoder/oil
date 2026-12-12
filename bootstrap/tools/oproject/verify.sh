#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    'Darwin arm64') host=macos-arm64; other=; emulator= ;;
    *) echo 'Need Linux x64/ARM64 or Apple silicon' >&2; exit 1 ;;
esac
if [[ $host == macos-arm64 ]]; then
    checksum=(shasum -a 256)
else
    checksum=(sha256sum)
fi
"${checksum[@]}" -c SHA256SUMS
(cd examples/project && "${checksum[@]}" -c Oil.lock)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
seed=seeds/oil-$host
sources=(tools/oindex/{scan,declarations,buffer}.oil lib/json/{strings,parse,navigation,values}.oil
         tools/oproject/{baseline,suite}.oil)
"$seed" check "${sources[@]}"
targets=("$host")
if [[ -n $other ]]; then targets+=("$other"); fi
for target in "${targets[@]}"; do
    if [[ $target == macos-arm64 ]]; then
        "$seed" build "${sources[@]}" -o "$tmp/$target"
        /usr/bin/codesign --verify --strict "$tmp/$target"
        continue
    fi
    "$seed" build "${sources[@]}" -o "$tmp/$target" --target "$target"
    python3 tests/targets/check_elf.py "$target" "$tmp/$target"
    if [[ -n $emulator ]]; then
        "$emulator" "seeds/oil-$other" build "${sources[@]}" -o "$tmp/cross" --target "$target"
        cmp "$tmp/$target" "$tmp/cross"
        rm -- "$tmp/cross"
    fi
done
# Exercise a multi-file variant rename from its documentation coordinates
# through the updated lock, linter, native compiler and pure test suite.
index=(tools/oindex/{scan,declarations,links,query,buffer,json}.oil)
"$seed" build "${index[@]}" tools/olint/builtins.oil tools/oindex/{rename,main}.oil -o "$tmp/oindex"
python3 -B tools/oindex/tests/signatures.py "$seed" "$tmp/oindex" "$tmp/$host"
"$seed" build lib/utf8/{codec,packed}.oil "${index[@]}" \
    tools/odoc/{search,options,comments,render,markdown,versions,diff,main}.oil -o "$tmp/odoc"
"$seed" build tools/oindex/{scan,declarations,links,buffer}.oil \
    tools/olint/{report,options,expressions,flow,builtins,effects,bindings,analysis,main}.oil -o "$tmp/olint"
python3 -B tools/oproject/verify.py "$tmp" "$host" "$other" "$emulator"
