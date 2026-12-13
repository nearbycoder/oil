#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$here/../../.."
python3 -B -m bench.agent.build-native03.run --verify "$here/local.json"
python3 -B -m bench.agent.build-native03.report "$here/local.json" | cmp - "$here/results.md"
