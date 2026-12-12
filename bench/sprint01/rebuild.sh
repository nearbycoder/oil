#!/usr/bin/env bash
# Materialize local revisions under a new directory. Leave tracked seeds alone.
set -euo pipefail
out=$(realpath -m -- "${1:?pass a new output directory}")
mkdir -- "$out"
cd -- "$(dirname -- "$0")/../.."
export GIT_NO_LAZY_FETCH=1
before=d103a96c3a37b556bb442f724c7b576be9287c2c
after=${2:-91fbca558ef9cfdbbbff3b83f3a268f14b30d337}
for side in before after; do
    dir="$out/$side"
    mkdir "$dir"
    git --no-replace-objects archive "${!side}" -- bootstrap | tar -x -C "$dir"
    boot="$dir/bootstrap"
    (cd "$boot" && sha256sum -c SHA256SUMS)
    for target in linux-x64 linux-arm64; do
        compiler="$dir/oil-$target"
        "$out/before/bootstrap/seeds/oil-linux-x64" build "$boot/oil.oil" \
            -o "$compiler" --target "$target"
        if [[ $side == before ]]; then
            cmp "$compiler" "$boot/seeds/oil-$target"
        fi
        "$dir/oil-linux-x64" build "$boot/oil.oil" -o "$dir/self-$target" --target "$target"
        cmp "$compiler" "$dir/self-$target"
        "$dir/oil-linux-x64" build "$boot/lib/time/calendar.oil" \
            "$boot/tools/odu/"{inodes,zone,walk}.oil -o "$dir/odu-$target" --target "$target"
    done
done
python3 -B -m bench.sprint01.declarations.check "$out/"{before,after}/oil-linux-x64
