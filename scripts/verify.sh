#!/usr/bin/env bash
# Check local sources, native tool behavior and the deployable site.
set -euo pipefail
cd "$(dirname "$0")/.."
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo build --locked --release
python3 scripts/compare-language.py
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
scripts/tools.sh
"$oil" test tools/ogrep/test_cli.oil --json
for suite in tools/*/test_*.py; do
    python3 "$suite"
done
python3 -m unittest discover -s tests -p 'test_*.py'
python3 bench/gaps.py --details --baseline bench/results/commands.json >/dev/null
python3 bench/series.py
python3 bench/series.py bench/results/previous-run1.json bench/results/previous-run2.json bench/results/commands.json
python3 bench/conformance.py --baseline bench/results/conformance.json
examples/pipelines/run.sh --check
examples/pipelines/run.sh --oil --check
bootstrap/examples/streams/run.sh --check
python3 bench/report.py --cli
bootstrap/verify.sh
for suite in lexing forward imports ranges try services optim records borrows generics variants parametric loop-control labeled; do
    bootstrap/tests/"$suite"/verify.sh
done
bootstrap/tests/typed-effects/verify.sh bootstrap/seeds
case "$(uname -m)" in
    x86_64) host=x64 ;;
    aarch64) host=arm64 ;;
esac
bootstrap/tests/typed/run.sh "bootstrap/seeds/oil-linux-$host"
python3 -IB bootstrap/agent/generate.py --check
python3 -IB bootstrap/agent/verify.py "bootstrap/seeds/oil-linux-$host"
python3 -IB bench/agent/replay.py --seed "bootstrap/seeds/oil-linux-$host"
python3 -IB bootstrap/tests/portable/verify.py
python3 -IB bootstrap/examples/frames/verify.py
python3 -m unittest bench.language.test_run
python3 bootstrap/tests/input/verify.py
python3 bootstrap/tests/components/verify.py
python3 bootstrap/tests/capture/verify.py
python3 bootstrap/tests/packed/verify.py
python3 -m unittest bench.levenshtein.test_study
bench/levenshtein/oil/verify.sh
python3 bootstrap/tests/slices.py
python3 bootstrap/tests/diagnostics.py
python3 -IB bootstrap/tests/call-diagnostics/verify.py bootstrap/seeds
python3 bootstrap/tests/codegen.py
python3 bootstrap/tests/directory/verify.py
python3 bootstrap/tests/limits.py
bootstrap/tests/lib/verify.sh
bootstrap/tests/targets/verify.sh
python3 bootstrap/tests/targets/test_pixels.py
python3 bootstrap/tests/local/verify.py
python3 bootstrap/tests/local/listener.py
bootstrap/models/examples/verify.sh
bootstrap/models/lifecycle/verify.sh
bootstrap/models/concurrency/verify.sh
python3 -B bootstrap/examples/notes/storage/verify.py
bootstrap/examples/notes/verify.sh
bootstrap/examples/checked-config/verify.sh
bootstrap/examples/telemetry/verify.sh
bootstrap/examples/workers/verify.sh
bootstrap/examples/kv/verify.sh
for library in owned snapshot reactor int regions channel tasks fixed utf8 codec collections keymap csv raster time path arena inflate image http cli effect game json streams; do bootstrap/lib/"$library"/verify.sh; done
for target in wasm windows macos; do bootstrap/targets/"$target"/verify.sh; done
for command in opack oproject oagent ogrep ofd odu ojq oawk ofmt oindex olint odoc owc ohead otail ocut ouniq opaste otr; do bootstrap/tools/"$command"/verify.sh; done
bootstrap/reference/rebuild.sh
dir=$(mktemp -d "$PWD/out/rebuild.XXXXXX")
trap 'rm -rf "$dir"' EXIT
for target in linux-x64 linux-arm64; do
    out/reference build bootstrap/oil.oil -o "$dir/$target" --target "$target"
    cmp "$dir/$target" "bootstrap/seeds/oil-$target"
done
