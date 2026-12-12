# Repeat the nine Linux x64 command comparisons

Use the [same host and local peer executables](../commands-options/README.md#verify-offline)
as the [strict build study](../commands-checked/). From the repository root,
first check builds and output parity without taking measurements.

```bash
set -euo pipefail
export TMPDIR=/tmp BLOOD_DIR="$PWD/out/wave5/blood12"
m=bench.agent.commands-passes
python3 -B -m unittest "$m.test_replay"
python3 -B -m "$m.replay" --revision 9c39ce44 --replay "$BLOOD_DIR"
```

Choose a local commit and a round count before collection. The default is
36 measured rounds per run. Larger counts must also be multiples of six.
Each invocation builds and runs the pair sequentially in fresh directories.

```bash
rev=$(git rev-parse HEAD)
out=$(mktemp -d)
args=(--revision "$rev" --rounds 120 --directory "$out")
python3 -B -m "$m.replay" "${args[@]}" --collect "$BLOOD_DIR" > "$out/results.md"
(cd "$out" && sha256sum pins.json run-1.json run-2.json > SHA256SUMS)
```

The driver reads local Git objects with lazy fetching disabled. It verifies
the seed against the manifest and records source and strict image hashes in
`pins.json` before either run. Both compiler stages must reproduce the seed.
For each command the default and `--must-use --strict-borrows` builds must
match the strict pin. The archived collector checks all ten peer images,
inputs and argument arrays, then checks output parity before and after
each run.

## Check a saved pair

Use the same arguments with the full revision for an offline audit with
Python 3.11+. Add `--replay "$BLOOD_DIR"` to rebuild the commit and check
outputs again without timing. Replay cannot authenticate past timings.

```bash
(cd "$out" && sha256sum -c SHA256SUMS)
python3 -B -m "$m.replay" "${args[@]}" | diff -u "$out/results.md" -
```

**PASS** requires the upper bound of every individual 95% paired sign
interval for Oil minus peer wall time to be strictly negative on `compare`,
`filter`, `arithmetic`, `usage` and `apparent`, against both peers in both
runs. A bound touching zero is inconclusive. **FAIL** retains the evidence
and exits successfully if the audit passed. Invalid evidence stops the audit.

The [original schedule](../commands-options/README.md#order-and-uncertainty)
uses two warmups and every launch permutation once per task per six rounds.
Earlier and later values are medians of paired differences by relative
launch order. The block interval applies the same sign test to the mean of
those two medians per block. The intervals assume independent observations
with a common median. Shared hardware can correlate rounds. There is no
adjustment for multiple comparisons.
