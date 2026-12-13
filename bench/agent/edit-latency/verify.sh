#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../../.."
exec python3 -B -m unittest -v bench.agent.edit-latency.test_latency
