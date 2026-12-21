#!/usr/bin/env bash
# Check local sources, native tool behavior and the deployable site.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -IB bootstrap/tests/coverage-audit/test_audit.py
python3 -IB bootstrap/tests/coverage-audit/verify.py
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
cargo build --locked --release
python3 scripts/compare-language.py
oil=target/release/oil
for file in lib/*.oil examples/*.oil examples/modules/*.oil bench/programs/*.oil; do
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
for suite in lexing forward imports module-graph ranges try services optim records borrows generics variants parametric loop-control labeled updates generic-records match-guards field-guards const option exclusive must-use wildcards composed cycle-trace; do
    bootstrap/tests/"$suite"/verify.sh
done
bootstrap/tests/native-iteration/verify.sh
bootstrap/tests/native-enums/verify.sh
bootstrap/tests/native-interpolation/verify.sh
bootstrap/tests/native-cleanup/verify.sh
bootstrap/tests/record-options/verify.sh
bootstrap/tests/generic-options/verify.sh
bootstrap/tests/result-options/verify.sh
python3 -IB bootstrap/tests/result-option-cross/verify.py
python3 -IB bootstrap/tests/generic-cross/verify.py
python3 -IB bootstrap/tests/route-cross/verify.py
bootstrap/tests/container-updates/verify.sh
python3 -IB bootstrap/tests/native-arrays/verify.py
python3 -IB bootstrap/tests/array-with/verify.py
python3 -IB bootstrap/tests/array-get/verify.py
python3 -IB bootstrap/tests/array-local/verify.py
python3 -IB bootstrap/tests/array-set/verify.py
python3 -IB bootstrap/tests/array-miss-cost/verify.py
python3 -IB bootstrap/tests/array-set-cross/verify.py
python3 -IB bootstrap/tests/array-cross/verify.py
bootstrap/tests/option-arrays/verify.sh
python3 -IB bootstrap/tests/option-array-cross/verify.py
bootstrap/tests/obligations/verify.sh --exact
bootstrap/tests/layout/verify.sh
python3 -IB bootstrap/tests/narrow/verify.py
python3 -IB bootstrap/tests/callbacks/verify.py
python3 -IB bootstrap/tests/reachable/verify.py
python3 -IB bootstrap/tests/signed-native/verify.py
bootstrap/tests/signed-narrow/verify.sh bootstrap/seeds
bootstrap/tests/private-functions/verify.sh
bootstrap/tests/private-graph/verify.sh
bootstrap/tests/tile-project/verify.sh
bootstrap/tests/project-cache-replay/verify.sh
bootstrap/tests/loan-views/verify.sh
bootstrap/tests/borrow-conflicts/verify.sh
bootstrap/tests/ownership-probes/verify.sh --exact
bootstrap/tests/capture-loans/verify.sh
bootstrap/tests/capture-relay/verify.sh
bootstrap/tests/capture-helpers/verify.sh
bootstrap/tests/capture-output/verify.sh
bootstrap/tests/capture-values/verify.sh
bootstrap/tests/capture-flow/verify.sh
bootstrap/tests/capture-edge/verify.sh --exact
bootstrap/tests/deferred-loans/verify.sh
bootstrap/tests/record-positions/verify.sh
bootstrap/tests/wrapped-loans/verify.sh
bootstrap/tests/guard-loans/verify.sh
bootstrap/tests/pair-spans/verify.sh
bootstrap/tests/loan-records/verify.sh --exact
bootstrap/tests/field-spans/verify.sh
bootstrap/tests/helper-overlap/verify.sh --exact
bootstrap/tests/helper-loans/verify.sh
bootstrap/tests/helper-lifetimes/verify.sh
bootstrap/tests/ownership-model/verify.sh --checked --exact
bootstrap/tests/dynamic-writes/verify.sh
bootstrap/tests/alias-flow/verify.sh
bootstrap/tests/output-loans/verify.sh
bootstrap/tests/region-loans/verify.sh
bootstrap/tests/route-effects/verify.sh bootstrap/seeds
bootstrap/tests/numeric-core/verify.sh
bootstrap/tests/helper-copies/verify.sh
bootstrap/tests/helper-alias/verify.sh
bootstrap/tests/helper-stores/verify.sh
bootstrap/tests/helper-chains/verify.sh --exact
bootstrap/tests/loan-intervals/verify.sh --exact
bootstrap/tests/strict-spans/verify.sh
python3 -IB bootstrap/tests/loan-literals/verify.py
bootstrap/tests/fold-truth/verify.sh
bootstrap/tests/index-reads/verify.sh
bootstrap/tests/ordered-sub/verify.sh
bootstrap/tests/order-ranges/verify.sh
python3 -IB bootstrap/tests/ordered-cross/verify.py
bootstrap/tests/pe-json/verify.sh
python3 -IB tests/agent-guide/verify.py
python3 -IB tests/agent-guide/change.py
python3 -IB bootstrap/tests/release-edit/verify.py
python3 -IB bootstrap/tests/guide-portable/verify.py
bootstrap/tests/agent-handoff/verify.sh
bootstrap/tests/result-paths/verify.sh --exact
bootstrap/tests/constant-folding/verify.sh
python3 -IB bootstrap/tests/multi/verify.py
python3 -IB bootstrap/tests/compact/verify.py
bootstrap/tests/typed-effects/verify.sh bootstrap/seeds
case "$(uname -m)" in
    x86_64) host=x64 ;;
    aarch64) host=arm64 ;;
esac
bootstrap/tests/typed/run.sh "bootstrap/seeds/oil-linux-$host"
python3 -IB bootstrap/agent/generate.py --check
python3 -IB bootstrap/agent/capabilities/verify.py --rust target/release/oil
python3 -IB bootstrap/agent/verify.py "bootstrap/seeds/oil-linux-$host"
python3 -IB bootstrap/agent/profile/verify.py "bootstrap/seeds/oil-linux-$host"
python3 -IB bench/agent/replay.py --seed "bootstrap/seeds/oil-linux-$host"
python3 -IB bench/agent/tasks/evaluate.py --self-test
python3 -IB bench/agent/edit-study/study.py verify
python3 -IB bench/agent/edit-study/test.py
python3 -IB bench/agent/mac-app/measure.py verify bench/agent/mac-app/apple-m6.json
python3 -IB bench/agent/mac-app/test.py
bench/agent/perf-baseline/verify.py
python3 -B -m unittest bench.agent.perf-baseline.test_verify bench.agent.commands-passes.test_replay
# Full historical audits require the local v0.2.0 Git objects and a Linux x64 host.
if [[ ${OIL_VERIFY_HISTORY:-0} == 1 ]]; then
    bench/agent/edit-oracle/verify.sh
    bench/agent/edit-latency/verify.sh
    bench/agent/build-native03/verify.sh
    bench/agent/record-build/verify.sh
    bench/agent/small-edits/verify.sh
    bench/agent/build-04/verify.sh
    python3 -IB bootstrap/tests/portable-03/verify.py
    python3 -IB bootstrap/tests/install-deps/verify.py
fi
python3 -IB bench/agent/trials/test.py
python3 -IB -m unittest discover -s bench/agent/external -p 'test*.py'
python3 -B -m unittest bench.agent.project-edits.test_edits
python3 -B -m bench.agent.project-edits.verify
python3 -B -m unittest bench.agent.compiler-cost.test_cost bench.agent.compiler-cost.test_batch
python3 -B -m bench.agent.suffix.check
python3 -B -m unittest bench.agent.regression.test_compare bench.agent.commands.test_run bench.agent.incremental.test_replay
python3 -B -m bench.agent.regression.compare bench/updates/{compiler,applications}.json >/dev/null
python3 -IB bootstrap/tests/portable/verify.py
python3 -IB bootstrap/examples/frames/verify.py
bootstrap/examples/frame-router/verify.sh
bootstrap/examples/framed-sensor/verify.sh
bootstrap/examples/framed-recovery/verify.sh
bootstrap/examples/reading-cache/verify.sh
python3 -IB bootstrap/tests/crude-03/test_transit.py
# The release replay needs Linux x64, the baseline tag, Crude, QEMU, Wine and a display.
if [[ ${OIL_VERIFY_RELEASE:-0} == 1 ]]; then
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
    python3 -IB bootstrap/tests/crude-03/verify.py "$work/crude"
    python3 -IB bootstrap/examples/transit/migration/verify.py "$work/migration" --require-all
    python3 -IB bootstrap/examples/transit/persistence/verify.py "$work/persistence" --base "$work/migration" --sync bootstrap/examples/transit/sync/browser.js
    bootstrap/examples/transit/sync/verify.sh --base "$work/migration"
    for asset in index.html crude-LICENSE.txt hd-LICENSE.txt; do
        cmp "site/crossing/$asset" "$work/persistence/app/$asset"
    done
    "$work/migration/app/replay" 1 png | cmp site/crossing/map.png -
    rm -rf "$work"
    trap - EXIT
fi
bootstrap/examples/transit/events/verify.sh
bootstrap/examples/transit/server/verify.sh
python3 -IB bootstrap/examples/transit/core/verify.py
if [[ -n ${CRUDE_ROOT:-} ]]; then bootstrap/examples/transit/editor/verify.sh; fi
bootstrap/examples/telemetry-window/verify.sh
bootstrap/examples/status-board/verify.sh
bootstrap/examples/charge-board/verify.sh
bootstrap/examples/gauge-log/verify.sh
bootstrap/examples/packet-log/verify.sh
bootstrap/examples/array-kernel/verify.sh
bootstrap/examples/event-counts/verify.sh bootstrap/seeds
bootstrap/examples/seat-map/verify.sh
bootstrap/examples/http-client/verify.sh
python3 -IB bootstrap/examples/local-api/verify.py
python3 -m unittest bench.language.test_run
python3 bootstrap/tests/input/verify.py
python3 bootstrap/tests/components/verify.py
python3 -IB bootstrap/tests/durable/verify.py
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
python3 -IB bootstrap/tests/try-connect/verify.py
bootstrap/models/examples/verify.sh
python3 -IB bootstrap/models/verify_counter.py
bootstrap/models/lifecycle/verify.sh
bootstrap/models/concurrency/verify.sh
python3 -B bootstrap/examples/notes/storage/verify.py
bootstrap/examples/notes/verify.sh
python3 -IB bootstrap/examples/notebook/verify.py
bootstrap/examples/relay/verify.sh
python3 -IB bootstrap/examples/notes/typed/verify.py
python3 -IB bootstrap/examples/events/verify.py
bootstrap/examples/wasm-compiler/verify.sh
if [[ -n ${CRUDE_ROOT:-} ]]; then bootstrap/tests/gallery/verify.sh; fi
bootstrap/examples/checked-config/verify.sh
bootstrap/examples/telemetry/verify.sh
bootstrap/examples/workers/verify.sh
bootstrap/examples/cancel-group/verify.sh
bootstrap/tests/task-retirement/verify.sh
bootstrap/tests/resource-exits/verify.sh
bootstrap/tests/live-deadlines/verify.sh
bootstrap/tests/frame-deadlines/verify.sh
bootstrap/tests/frame-pipes/verify.sh
bootstrap/tests/frame-resume/verify.sh
bootstrap/examples/compact-issue/verify.sh
bootstrap/examples/pcm/verify.sh
bootstrap/examples/loadout/verify.sh
bootstrap/examples/kv/verify.sh
python3 -IB bootstrap/examples/dispatch/verify.py
python3 -IB bootstrap/tools/oilbox/verify.py
for library in wire frames owned snapshot reactor session int checked regions scoped-regions channel tasks scope schedule deadline decimal decimal-signed float32 statistics fixed utf8 codec collections bitset keymap csv raster grid iter time path files arena inflate image http web websocket store cli effect game json streams; do bootstrap/lib/"$library"/verify.sh; done
bootstrap/lib/websocket/verify-session.sh
bootstrap/lib/web/async/verify.sh
python3 -IB bench/agent/sql-04/report.py --sources >/dev/null
python3 -IB bootstrap/lib/web/client/verify.py
bootstrap/lib/web/uploads/verify.sh
bootstrap/lib/jobs/verify.sh
bootstrap/lib/web/live/verify.sh
bootstrap/examples/agent-cycle/verify.sh
python3 -IB bootstrap/examples/stack-trace/verify.py
for target in wasm windows macos macos-x64; do bootstrap/targets/"$target"/verify.sh; done
for command in opack oproject oagent odelta orepair ofield oguard ocheck osession otransaction ocontext03 oprojls omigrate ochange oinvalidate obuild odriver oil oschema otest ovariant oapi osyntax ospace oenum oscope oextend ofix oheal obatch orename oloan oresource ovis oeffects oaddr odescribe ocycle olsp oformat oarray oprotocol \
    ogrep ofd odu ojq oawk ofmt ounmap olint odoc owc ohead otail ocut ouniq opaste otr; do
    bootstrap/tools/"$command"/verify.sh
done
bootstrap/tools/oindex/verify.sh --lang2 bootstrap/seeds
bootstrap/tools/ointerface/verify.sh --lang2 bootstrap/seeds
editors/vscode/verify.sh
bootstrap/reference/rebuild.sh
dir=$(mktemp -d "$PWD/out/rebuild.XXXXXX")
trap 'rm -rf "$dir"' EXIT
for target in linux-x64 linux-arm64; do
    out/reference build bootstrap/oil.oil -o "$dir/$target" --target "$target"
    cmp "$dir/$target" "bootstrap/seeds/oil-$target"
done
