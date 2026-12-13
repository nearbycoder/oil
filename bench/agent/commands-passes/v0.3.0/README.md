# Oil 0.3.0 command comparisons

All 20 required paired 95% intervals favored Oil on Linux x64. The five
workloads were JSON `.status == 200`, CSV `$3 >= 95` and `$3+0 >= 95`,
allocated disk use and apparent size. The [nine-workload results](nine/results.md)
include four additional controls. The [stream results](streams/results.md)
add six. All 40 control comparisons also favored Oil.

The [measurement protocol](../../commands-checked/) used 360 rounds per
run for the nine-workload group and 36 for streams. Both groups ran twice
on CPU 9, cycling through balanced orders of Oil, Blood and native tools.
All 180 untimed output and status comparisons passed. The timed runs
checked successful exits and discarded stdout. The archives retain all
20,736 launches, the schedule, the inputs and [executable hashes](nine/pins.json).
The paired sign intervals are pointwise and assume independent rounds.

**Launch order mattered.** In the [second run](nine/orders.md), when Oil
ran before GNU du, the median difference for allocated space was −0.011 ms
[−0.258, +0.460]. For apparent size it was +0.134 ms [−0.116, +0.411].
Both splits were inconclusive. So was finding files before bfd in that run.
The third program can occupy any position in each split.

The machine was shared. One-minute load ranged from 18.81 to 145.58.
These warm-input results cover the specified Linux x64 programs and
inputs. The [larger disk study](../../disk-03/) records losses deduplicating
hard links. The [stream variations](../../streams-03/) include losses
on mixed JSON and CSV. [Apple silicon](../../apple-tools/v0.3.0/)
uses its own macOS peers and workloads.

## Reproduce

The measured revision includes 0.3 command version strings. The gate rebuilds
all five tagged commands using `--must-use --strict-borrows` and requires
identical binaries. Run from the tagged Git checkout on Linux x64.

```bash
set -euo pipefail
export TMPDIR=/tmp
m=bench.agent.commands-passes
d=bench/agent/commands-passes/v0.3.0
rev=807ad1d8c5f2393c7de0ade050782b5aa334d116
python3 -B -m "$m.gate" --candidate "$(git rev-parse 'v0.3.0^{commit}')" --directory "$d/nine"
for group in nine streams; do (cd "$d/$group" && sha256sum -c SHA256SUMS); done
python3 -B -m "$m.replay" --revision "$rev" --rounds 360 --directory "$d/nine" | diff -u "$d/nine/results.md" -
python3 -B -m "$m.controls" --revision "$rev" --rounds 36 --directory "$d/streams" | diff -u "$d/streams/results.md" -
python3 -B -m "$m.orders" "$d/nine" | diff -u "$d/nine/orders.md" -
```

For a fresh untimed output check, append `--replay "$BLOOD_DIR"` to each
comparison command before the pipe. Use the matching ten peer images
listed in the pins and the [documented environment](../).
