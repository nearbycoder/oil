#!/usr/bin/env bash
# Check local sources, native tool behavior and the deployable site.
set -euo pipefail
cd "$(dirname "$0")/.."
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo build --locked --release
oil=target/release/oil
for file in examples/*.oil examples/modules/*.oil bench/programs/*.oil; do
    "$oil" check "$file" --json >/dev/null
    "$oil" fmt "$file" --check
done
"$oil" test examples/tests.oil --json
python3 bench/parity.py
python3 bench/report.py
python3 bench/chart.py bench/results/linux-x86_64.json | cmp - bench/results/comparison.html
for module in site/*.mjs; do node --check "$module"; done
scripts/pages.sh
