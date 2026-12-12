#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case $(uname -sm) in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Requires Linux x64 or ARM64' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
for target in "$host" "$other"; do
    # The listener embeds oil.oil, whose loan checks can be ahead of the seeds.
    "seeds/oil-$host" build oil.oil -o "$tmp/oil-$target" --target "$target"
    "seeds/oil-$host" build tools/olsp/prepare.oil -o "$tmp/prepare-$target" --target "$target"
    python3 -B tests/targets/check_elf.py "$target" "$tmp/prepare-$target"
    tools/olsp/build.sh "$tmp/$target" "$target"
    python3 -B tests/targets/check_elf.py "$target" "$tmp/$target"
    tools/olsp/build-checker.sh "$tmp/checker-$target" "$target"
    python3 -B tests/targets/check_elf.py "$target" "$tmp/checker-$target"
    tools/ocheck/build.sh "$tmp/ocheck-$target" "$target"
    if [[ -n $emulator ]]; then
        OIL_SEED="seeds/oil-$other" OIL_EMULATOR="$emulator" \
            tools/olsp/build.sh "$tmp/cross-$target" "$target"
        cmp "$tmp/$target" "$tmp/cross-$target"
        OIL_SEED="seeds/oil-$other" OIL_EMULATOR="$emulator" \
            tools/olsp/build-checker.sh "$tmp/cross-checker-$target" "$target"
        cmp "$tmp/checker-$target" "$tmp/cross-checker-$target"
    fi
done
python3 -B tools/olsp/verify_prepare.py "$tmp/prepare-$host" "$emulator" "$tmp/prepare-$other"
if [[ -z $emulator ]]; then
    echo "Skipped $other execution and second-seed comparison (no emulator configured)"
fi
# Compare the real compiler source and a record/enum fixture to the CLI.
"seeds/oil-$host" build tools/oindex/{scan,declarations,links,query,buffer,json}.oil \
    tools/olint/builtins.oil tools/oindex/{rename,main}.oil -o "$tmp/oindex"
python3 -B tools/olsp/verify.py "$tmp/oindex" "$tmp/$host" "$emulator" "$tmp/$other"
python3 -B tools/olsp/verify_diagnostics.py "$tmp" "$host" "$emulator" "$other"
