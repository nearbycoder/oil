#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
cargo build --locked --release --lib --target wasm32-unknown-unknown
# Test and stage the same compiler Cargo just built, including isolated builds.
wasm="${CARGO_TARGET_DIR:-target}/wasm32-unknown-unknown/release/oil_lang.wasm"
node tests/playground.mjs "$wasm"
node tests/charts.mjs
node tests/apple.mjs
node tests/array-reads.mjs
node tests/race.mjs
node tests/picker.mjs
node tests/requests.mjs
mkdir -p out
dir=$(mktemp -d "$PWD/out/pages.XXXXXX")
cp -R site/. "$dir/"
scripts/native-downloads.sh "$dir"
if [[ ${OIL_RELAY_DOWNLOADS:-0} == 1 ]]; then
  python3 -IB bootstrap/examples/relay/downloads.py "$dir/relay"
fi
cp "$wasm" "$dir/oil.wasm"
cp AGENTS.md llms.txt llms-reference.txt bootstrap/agent/builtins.json assets/icon.svg "$dir/"
sed '/<rect /d' assets/wordmark.svg > "$dir/logo.svg"
cp bench/results/previous-*.json bench/results/initial-*.json "$dir/"
cp bench/results/history/freestanding-*.json "$dir/"
cp bench/results/freestanding.json "$dir/freestanding-arrays-3.json"
cp bench/agent/commands-current/run-1.json "$dir/freestanding-spans-1.json"
cp bench/agent/commands-current/run-2.json "$dir/freestanding.json"
cp bench/results/standalone-{x64,arm64}.json "$dir/"
cp bench/results/streams.json bench/results/history/streams-*.json bench/results/selfhost.json "$dir/"
python3 bench/series.py --json > "$dir/series.json"
python3 -B -m scripts.signed_cost > "$dir/signed-cost.json"
cp bench/results/commands.json bench/results/conformance.json bench/results/compiler.json "$dir/"
cp bench/language/{order,callers}.json "$dir/"
cp bench/order-followup/integrated.json "$dir/"
cp bench/language/results.json "$dir/language.json"
cp bench/agent/compiler.json "$dir/parser.json"
cp bench/agent/applications.json "$dir/parser-apps.json"
for study in compiler applications commands; do
    cp "bench/updates/$study.json" "$dir/updates-$study.json"
done
cp bench/updates/command-followup.json "$dir/"
cp bench/updates/commands-8d822e8.json "$dir/"
for run in first repeat updated updated-repeat counts counts-repeat descriptors descriptors-repeat; do
    cp "bench/agent/apple-tools/$run.json" "$dir/apple-$run.json"
done
cp bench/agent/changes/linux-x64.json "$dir/check-sessions.json"
cp bench/agent/array-reads-next/raw.json "$dir/array-reads.json"
cp bench/agent/array-reads-next/repeat.json "$dir/array-repeat.json"
cp bench/agent/compiler-cost/raw.json "$dir/compiler-cost.json"
cp bench/agent/compiler-cost/batch.json "$dir/compiler-batch.json"
cp bench/agent/const-cost/local.json "$dir/const-cost.json"
cp bench/agent/body-reuse/linux-x64.json "$dir/body-reuse.json"
cp bench/compile-apps/results.json "$dir/applications.json"
cp bench/compile-apps/busy.json "$dir/applications-busy.json"
cp bench/levenshtein/results.json "$dir/levenshtein.json"
cp bench/levenshtein/modern.json "$dir/levenshtein-kernel.json"
cp bench/results/linux-x86_64.json "$dir/results.json"
touch "$dir/.nojekyll"
git rev-parse HEAD > "$dir/version.txt"
lab=$(mktemp -d)
trap 'rm -rf "$lab"' EXIT
bootstrap/examples/wasm-compiler/build.sh "$lab/build"
cp "$lab/build/compiler.wasm" "$dir/lab/"
node scripts/lab.mjs "$dir"
node tests/lab.mjs "$dir"
node scripts/site.mjs "$dir"
node tests/installs.mjs "$dir"
if [[ ${OIL_VERIFY_RELEASE:-0} == 1 ]]; then
    python3 -IB bootstrap/tests/install-03/verify.py "$dir" --full
fi
echo "Built $dir"
if [[ ${1:-} == --publish ]]; then
    git fetch origin
    tree=$(GIT_INDEX_FILE="$dir.index" git --git-dir="$(git rev-parse --absolute-git-dir)" --work-tree="$dir" add -Af &&
           GIT_INDEX_FILE="$dir.index" GIT_WORK_TREE="$dir" git write-tree)
    git ls-tree --name-only "$tree" | grep -qx index.html
    parents=()
    if git rev-parse --verify --quiet refs/remotes/origin/gh-pages >/dev/null; then
        parents=(-p refs/remotes/origin/gh-pages)
    fi
    commit=$(git commit-tree "$tree" "${parents[@]}" -m "Publish Oil $(git rev-parse --short HEAD)")
    git push origin "$commit:refs/heads/gh-pages"
fi
