#!/usr/bin/env bash
# Optional seed provenance check. Self-hosted builds need none of this.
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p out
cat bootstrap/reference/prelude.oil bootstrap/oil.oil >out/bootstrap.oil
"${OIL_REF:-target/release/oil}" build out/bootstrap.oil --host bootstrap/reference/io.h -o out/reference
