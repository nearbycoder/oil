#!/usr/bin/env bash
# Native rebuild, including source preparation. Only the test harness
# uses host utilities. Both compilers run with an empty environment.
set -euo pipefail
[[ $(uname -sm) == "Darwin arm64" ]] || { echo 'Requires Apple silicon' >&2; exit 2; }
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
seed=$PWD/../../seeds/oil-macos-arm64
codesign --verify --strict "$seed"
previous=$seed
for stage in first second; do
    bundle=$tmp/$stage
    OIL_SEED="$previous" ./rebuild.sh "$bundle"
    codesign --verify --strict "$bundle/prepare"
    codesign --verify --strict "$bundle/oil-macos"
    cmp "$seed" "$bundle/oil-macos"
    previous=$bundle/oil-macos
done
cmp "$tmp/first/prepare" "$tmp/second/prepare"
cmp "$tmp/first/src/before.oil" "$tmp/second/src/before.oil"
cmp "$tmp/first/src/after.oil" "$tmp/second/src/after.oil"
echo 'Verified two byte-identical native compiler rebuilds and source preparation'
python3 -B verify_private.py "$previous" "$tmp"
python3 -B verify_maps.py
../../tools/omac/verify.sh
# An oversized body must fail before relocation or creation of an image.
python3 -IB - "$previous" "$tmp" <<'CHECK'
import json
import subprocess
import sys
from pathlib import Path

compiler, directory = sys.argv[1:]
root = Path(directory)
large = root / "large.oil"
large.write_bytes(b"fn main()->unit{" + b"for i in range(0){};" * 40000 + b"}")
leaf = root / "leaf.oil"
leaf.write_bytes(b"fn get()->u64 needs{stdout}")
caller = root / "caller.oil"
caller.write_bytes(b"use leaf;{42} fn main()->unit{}")
for source, origin, message in [
        (large, large, "macOS code too large"),
        (caller, leaf, "incomplete function declaration")]:
    checked = subprocess.run([compiler, "check", "--json", source], capture_output=True, timeout=15)
    assert checked.returncode == 2 and not checked.stderr, checked
    issue, = json.loads(checked.stdout)["diagnostics"]
    assert issue["message"] == message and issue["file"] == str(origin), issue
    out = root / "unexpected"
    built = subprocess.run([compiler, "build", source, "-o", out], capture_output=True, timeout=15)
    assert built.returncode == 2 and message.encode() in built.stderr and not out.exists(), built
print("Verified native code limit and incomplete import rejection before image creation")
CHECK
# Compiling the entire unmodified Linux driver on Darwin creates an
# Apple silicon program that emits ELF. Neither Linux seed is executed.
env -i "$previous" build ../../oil.oil -o "$tmp/linux-cross"
codesign --verify --strict "$tmp/linux-cross"
for target in linux-x64 linux-arm64; do
    env -i "$tmp/linux-cross" build ../../oil.oil -o "$tmp/$target" --target "$target"
    cmp "../../seeds/oil-$target" "$tmp/$target"
done
echo 'Reproduced both Linux seeds byte for byte using only the native Mac compiler'
env -i "$previous" build hello.oil -o "$tmp/hello"
sh verify-macos.sh "$tmp/hello"
../../tests/typed/run.sh "$previous"
for suite in generics variants parametric loop-control; do ../../tests/"$suite"/verify.sh; done
sh tests/io/run.sh "$previous"
env -i "$previous" build ../../tests/input/file.oil -o "$tmp/file"
codesign --verify --strict "$tmp/file"
python3 -IB ../../tests/input/verify.py --native-file "$tmp/file"
sh tests/game/run.sh "$previous"
if [[ -f tests/tools/manifest.json ]]; then
    python3 -IB tests/tools/verify.py --native "$previous"
fi
