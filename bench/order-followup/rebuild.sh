#!/usr/bin/env bash
# Build and check both compilers in a new directory outside the checkout.
set -euo pipefail
out=$(realpath -m -- "${1:?pass a new output directory}")
mkdir -- "$out"
cd -- "$(dirname -- "$0")/../.."
export GIT_NO_LAZY_FETCH=1
export QEMU_AARCH64=${QEMU_AARCH64:-qemu-aarch64}
base=d511d75b8c2dd9f59035c51e50b47053e350413f
git --no-replace-objects archive "$base" bootstrap/{oil.oil,SHA256SUMS,seeds} | tar -x -C "$out"
(cd "$out/bootstrap" && sha256sum -c SHA256SUMS)
mkdir -p "$out/before/seeds" "$out/after/seeds" "$out/after/tests"
cp "$out/bootstrap/oil.oil" "$out/before/"
if [[ $# -gt 1 ]]; then
    git --no-replace-objects cat-file blob "$2:bootstrap/oil.oil" > "$out/after/oil.oil"
else
    cp bootstrap/oil.oil "$out/after/"
fi
for side in before after; do
    dir="$out/$side"
    for target in linux-x64 linux-arm64; do
        image="$dir/seeds/oil-$target"
        "$out/bootstrap/seeds/oil-linux-x64" build "$dir/oil.oil" -o "$image" --target "$target"
        if [[ $side == before ]]; then cmp "$image" "$out/bootstrap/seeds/oil-$target"; fi
        "$dir/seeds/oil-linux-x64" build "$dir/oil.oil" -o "$dir/self-$target" --target "$target"
        cmp "$image" "$dir/self-$target"
    done
done
for target in linux-x64 linux-arm64; do
    "$QEMU_AARCH64" "$out/after/seeds/oil-linux-arm64" build "$out/after/oil.oil" \
        -o "$out/after/cross-$target" --target "$target"
    cmp "$out/after/seeds/oil-$target" "$out/after/cross-$target"
done

python3 -B -m bench.order-followup.check "$out/"{before,after}/seeds/oil-linux-x64
python3 -B -m bench.sprint01.declarations.check "$out/"{before,after}/seeds/oil-linux-x64
# These suites locate their seeds and source relative to the test directory.
cp -R bootstrap/tests/{forward,limits.py} "$out/after/tests/"
env -u OIL_SEED python3 -B "$out/after/tests/forward/verify.py"
python3 -B "$out/after/tests/limits.py"
