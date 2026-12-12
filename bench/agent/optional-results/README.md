# Direct optional successes on Linux

Returning `result<option<T>, u64>` directly saved **4 bytes in gauge-log
and 8 in alerts on x64**, and 16 and 40 bytes respectively on ARM64.
On x64, **alerts took longer** with the smaller build. Gauge-log's two
intervals include zero. Both versions passed the same output and rejection
checks on both targets.

| Base trace | Direct vs record, 64 pairs | Next 32 pairs |
|---|---:|---:|
| Gauge log | +0.06% [−0.89, +0.90] | −0.65% [−2.03, +1.78] |
| Alerts, default on | +4.56% [+3.75, +5.24] | +4.32% [+2.96, +5.20] |
| Alerts, default off | +4.72% [+4.20, +5.28] | +4.37% [+3.25, +5.11] |

These are median paired wall time changes with individual 95% sign
intervals. The [full results](results.md) give absolute times, launch
order splits, losses and sizes. The [base run](base.json) used the same
builds in both batches.

## How much does code placement matter?

Two exploratory runs interleaved the original alerts program with one
source permutation each. Every timed pair compared distinct record and
direct binaries. Moving `main` to the top [repeated the original comparison](first.json).
The compiler still emitted `main` last and reproduced each side's identical
ELF on both CPUs. [Swapping the other two functions](swap.json) changed
the emitted order and hashes while preserving every function's size.
The direct slowdown fell from +4.96% to +2.90% with delivery on by default
and from +5.10% to +3.32% with it off in that run. All four order splits
for the swapped code still favored records. The original and swapped
programs shared the same input traces. This is evidence of sensitivity
to placement, and leaves the cause of the slowdown open.

## Programs and checks

The [source generator](cases.py) adds one concrete record per payload
type, wraps successes in its only field and projects that field on use.
Both versions keep the same `try`, folds, branches, errors and I/O.
The [compiler layout test](../../../bootstrap/tests/result-options/)
starts its comparison with a record already constructed. Here constructors
are part of the work. For example, the x64 record version of
`append_digit` emits a push and pop of RCX on success. Those two bytes
are absent in the direct version.

* [Gauge-log](../../../bootstrap/examples/gauge-log/main.oil) runs unchanged
  on the direct side. The 20,480-row stdin trace repeats ten rows with
  literal expected lines, covering absence, zero, leading zeros, bad
  digits, the largest u64, overflow, excess width and recovery. Separate
  probes cover empty stdin, zero at EOF, a bad row spanning multiple reads,
  a blank, NUL and a final unterminated valid row.
* [Alerts](alerts.oil) replays 16 argument pairs 32,768 times. A missing
  flag (`-`) inherits the default. Explicit false suppresses delivery.
  An invalid flag propagates its argument index before subject validation.
  An enabled message can have an empty subject. More than 16 UTF-8 bytes
  fails and the next pair still runs. A Python model predicts the first
  pass's exact decisions, text and error indexes, then totals for all
  524,288 pairs. A separate probe has no pairs. The driver assumes one
  default followed by complete pairs.
* Both gauge forms must reject an option as the error, a `none` arm on
  the outer result and an `ok` arm on the inner option. Both alerts
  forms must reject a second `try` on the extracted option, a discarded
  result and a bytes result passed as a bool result. The checker verifies
  the single JSON diagnostic, code,
  message, file and exact location at the marked byte. Failed builds must
  exit 2 with exact stderr, empty stdout and no executable or map.

The [runner](run.py) uses local Git objects at
`86f9d87859c7fdb1f7a2cf77bdaa4886b56a8475`. Both Linux seeds matched
their manifest and rebuilt themselves byte for byte. Each rebuilt
compiler checked and built its own target with `--must-use` and
`--strict-borrows`. Linux x64 ran natively. QEMU AArch64 11.1.4 ran the
ARM64 compiler and programs without timing. [oaddr](../../../bootstrap/tools/oaddr/)
validated each map against its image. Function sizes sum the mapped address
ranges including inline literals. Their changes match the whole ELF size
changes. All successful program executions, including warmups, required
exit zero, empty stderr and byte-exact stdout.

## Timing limits

Each shuffled round launched adjacent pairs with balanced first sides per
trace. Only the two warmup rounds per batch were excluded. Raw entries
give the trace, launch order, first and second wall times in nanoseconds.
The timer covers launch through exit including regular file I/O. It
excludes opening files and comparing outputs. The [checker](check.py)
uses `100 × (direct − record) / record` per pair. Interval endpoints use
ranks 24 and 41 of 64, or 10 and 23 of 32, assuming independent pairs
with a common median. There is no correction across traces or batches.

CPU 14 shared a core with CPU 30 on a Ryzen AI Max+ 395 with the powersave
governor and Btrfs scratch storage. Frequency and competing work were
uncontrolled. Gauge-log writes every row. Alerts repeatedly processes
a short synthetic batch. These results apply to these warm whole programs
on this host. They cannot isolate a constructor cost, establish a universal
slowdown or predict ARM64 speed.

## Reproduce offline

Run from the repository root with Python 3.11+. The first checks need
neither Oil nor QEMU. Replay also needs Linux x64, the local revision,
executable temporary storage and QEMU user mode. Set `QEMU_AARCH64` if
`qemu-aarch64` is outside PATH. Replay rebuilds and rechecks behavior,
sizes, identities and rejection witnesses. It cannot verify past timings.

```sh
set -eu
d=bench/agent/optional-results
m=bench.agent.optional-results
(cd "$d" && sha256sum -c SHA256SUMS)
python3 -B -m unittest "$m.test_check"
work=$(mktemp -d)
python3 -B -m "$m.check" > "$work/results.md"
diff -u "$d/results.md" "$work/results.md"
python3 -B -m "$m.check" --replay > "$work/replay.md"
diff -u "$d/results.md" "$work/replay.md"
```

To collect fresh pairs, use the same setup with CPU 14 available,
GNU stat and readable CPU topology and governor files in sysfs.

```sh
for study in base first swap; do
    python3 -B -m "$m.run" --study "$study" "$work/$study.json"
done
python3 -B -m "$m.check" --directory "$work"
```
