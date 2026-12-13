#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
(cd bootstrap && grep "  seeds/oil-$host$" SHA256SUMS | sha256sum -c -)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cp -R bootstrap/examples/project "$work/counter 🌱"
cp -R bootstrap/examples/tiles "$work/tiles"
bootstrap/tools/oaddr/build.sh "$work/oaddr" "$host"
seed=$PWD/bootstrap/seeds/oil-$host
(
    cd "$work/tiles"
    files=(src/left.oil src/right.oil src/main.oil)
    "$seed" check --json --all --checked "${files[@]}"
    "$seed" build --checked --map "$work/map" "${files[@]}" -o "$work/app"
    test "$("$work/app")" = 3
)
timeout 60 node editors/vscode/verify.js "$work"
