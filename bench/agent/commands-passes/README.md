# Matched command runs at 47016264

For the tagged binaries, see the [Oil v0.2.0 results](v0.2.0/). The runs
below predate the command version change. The gate now defaults to the
release data. To check the earlier binaries, use `--candidate 47016264`
with `--directory bench/agent/commands-passes/nine`.

**Oil won all 20 primary comparisons** on shared Linux x64 CPU 9.
In [each of two runs](nine/results.md), all five filters and disk
measurements had individual paired 95% intervals below zero against
both Blood and native tools. This also held for intervals based on the
60 complete order-balanced blocks in each run.

The table gives median Oil time minus peer time in milliseconds, with
run 1 and run 2 shown separately. Negative differences favor Oil.

| Workload | Blood 1 | Blood 2 | Native 1 | Native 2 |
|---|---:|---:|---:|---:|
| JSON `.status == 200` | −5.175 | −5.262 | −17.913 | −17.858 |
| CSV `$3+0 >= 95` | −1.838 | −1.823 | −6.022 | −5.394 |
| CSV `$3 >= 95` | −0.500 | −0.507 | −5.769 | −5.141 |
| Allocated KiB | −1.300 | −1.550 | −0.621 | −0.976 |
| Apparent bytes | −1.149 | −0.999 | −0.747 | −0.700 |

**Disk order matters.** [Splitting the same pairs by order](nine/orders.md)
shows a reversal. When odu ran earlier, it lost to GNU du by 0.84–1.01 ms
across both modes and runs. Against bdu, three earlier-launch intervals
included zero and the fourth favored bdu. When odu ran later all eight
intervals favored Oil. The third program can run before, between or after
the two being compared. There is no evidence of a consistent advantage
when Oil starts first.

## Scope and changes

* [ojq](../../../bootstrap/tools/ojq/) reuses validated record shapes
  for comparisons of a static path with a numeric literal. It handles
  short unsigned integers directly and keeps exact decimal comparison
  for other spellings.
* [oawk](../../../bootstrap/tools/oawk/) scans multiple complete records
  per 64-byte window and locates requested fields only for matches.
  Explicit numeric conversion preserves the distinction between a
  numeric prefix and a text comparison.
* [odu](../../../bootstrap/tools/odu/) checks the remaining path budget
  once for eligible compact listings with link counting. It still
  queries every entry's metadata. The [earlier disk runs](../commands-checked/)
  had only 36 rounds each and included zero. This study compares tools
  on a shared machine and cannot isolate the effect of that code change.

The [nine workloads](nine/results.md) used 360 rounds per run. The
remaining [six stream controls](streams/results.md) used 36 rounds per
run and the larger inputs from [the original study](../commands-current/).
All 40 control comparisons also favored Oil. Across 20,736 measured
launches Oil won 12,467 paired comparisons, tied none and lost 1,357.
The results cover 15 workloads with different sample sizes. They do
not estimate a single speedup. Both campaigns verified the same five
Oil image hashes, peer versions and executable hashes. All 180 preflight
and postflight checks passed. The meter checks exit status on every timed
launch and discards stdout. No timing was excluded.

These are warm-input whole-process times. The two campaigns ran on
12 December 2026 UTC with executable tmpfs and one-minute load readings
of 4.92–7.19. Repository checks ran concurrently. Sibling CPU 25 was
available to other work. No ARM64 timing or cold-cache claim follows.

## Check a candidate before tagging

From a Linux x64 checkout, [the gate](gate.py) rebuilds all five commands
with both strict flags from a committed revision. It exits unsuccessfully
if any image differs from the measured version, a required comparison lost
or was inconclusive, or the audit fails. A passing result covers the command
performance requirement only. The other [0.2 acceptance tests](../../../docs/oil-0.2.md)
remain separate.

```bash
TMPDIR=/tmp python3 -B -m bench.agent.commands-passes.gate --candidate "$(git rev-parse HEAD)"
```

Use `--directory` to evaluate a new pair of nine-workload runs. Preserve
the historical evidence when recording new measurements.

## Verify the published runs

From the repository root with Python 3.11 or later, use the full hash for
an offline audit. Add `--replay "$BLOOD_DIR"` to either results command
on the measurement host to repeat the untimed builds and output checks.

```bash
set -euo pipefail
rev=470162646e49f14d76dc2a54107f6e17544dfd6a
d=bench/agent/commands-passes
m=bench.agent.commands-passes
python3 -B -m unittest "$m.test_replay"
for group in nine streams; do (cd "$d/$group" && sha256sum -c SHA256SUMS); done
python3 -B -m "$m.replay" --revision "$rev" --rounds 360 --directory "$d/nine" | diff -u "$d/nine/results.md" -
python3 -B -m "$m.controls" --revision "$rev" --rounds 36 --directory "$d/streams" | diff -u "$d/streams/results.md" -
python3 -B -m "$m.orders" "$d/nine" | diff -u "$d/nine/orders.md" -
```

## Repeat the nine Linux x64 command comparisons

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
args=(--revision "$rev" --rounds 360 --directory "$out")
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
