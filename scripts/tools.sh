#!/usr/bin/env bash
# Build general command-line programs independently from the fixed lab programs.
set -euo pipefail
cd "$(dirname "$0")/.."
cargo build --release --locked --quiet
mkdir -p out/bin
if [[ $# == 0 ]]; then set -- ogrep ofd odu ojq oawk; fi
for name in "$@"; do
    case "$name" in
        ogrep) host=tree.h; libs=(--lib pcre2-8) ;;
        ofd) host=discovery.h; libs=(--lib pcre2-8 --lib m) ;;
        odu) host=usage.h; libs=(--lib m) ;;
        ojq) host=query.h; libs=(--lib jq) ;;
        oawk) host=engine.h; libs=(--lib m) ;;
        *) echo "Unknown tool $name" >&2; exit 2 ;;
    esac
    dir=tools/$name
    target/release/oil build "$dir/main.oil" --host "$dir/$host" "${libs[@]}" -o "out/bin/$name"
    echo "Built out/bin/$name"
done
