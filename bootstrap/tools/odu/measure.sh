#!/usr/bin/env bash
# Optional Linux measurement harness. Only the parent meter uses a C compiler.
set -euo pipefail
cd -- "$(dirname -- "$0")"
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Need a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
(cd ../.. && sha256sum -c SHA256SUMS >&2)
"../../seeds/oil-$host" build inodes.oil million.oil -o "$d/million"
"${CC:-cc}" -O2 ../../../bench/meter.c -o "$d/meter"
printf '1000000\n500000500000\n3000008\n' >"$d/expected"
printf 'run wall_ms cpu_ms peak_rss_KiB\n'
for ((run=-1; run<=11; ++run)); do
    "$d/meter" "$d/million" >"$d/actual" 2>"$d/sample"
    cmp "$d/expected" "$d/actual"
    if ((run>0)); then
        printf '%d ' "$run"
        cat "$d/sample"
    fi
done
