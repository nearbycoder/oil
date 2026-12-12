# Oil v0.2.0 command comparisons

All 20 required paired 95% intervals favored Oil on Linux x64. This
held in two fresh runs against both Blood and native tools. The
[previous measurements](../) used different executable hashes for
ojq, oawk and odu. We repeated the protocol after changing their version
text at `3e9796e37955422a35ff152e64a4d6b8193d4d08`.

Each entry is the median of Oil time minus peer time in milliseconds
for run 1 and run 2. Negative differences favor Oil.

| Workload | Blood 1 | Blood 2 | Native 1 | Native 2 |
|---|---:|---:|---:|---:|
| JSON `.status == 200` | −5.112 | −5.095 | −17.714 | −17.689 |
| CSV `$3+0 >= 95` | −1.808 | −1.814 | −5.362 | −5.342 |
| CSV `$3 >= 95` | −0.480 | −0.489 | −5.089 | −5.097 |
| Allocated KiB | −1.218 | −1.238 | −0.684 | −0.700 |
| Apparent bytes | −1.107 | −0.967 | −0.803 | −0.717 |

**Disk results reversed with launch order.** When odu ran before its
peer, the paired median was 0.46–1.87 ms slower. When odu ran later,
it was 2.77–3.46 ms faster. Both effects held across both runs, modes
and peers. The [order splits](nine/orders.md) also show three inconclusive
earlier comparisons with bfd. The third command can run in any of
the three positions.

## What the runs cover

The [nine workloads](nine/results.md) used 360 rounds per run, with
each of the six launch orders represented 60 times. The [six larger
stream controls](streams/results.md) used 36 rounds per run. All 40
additional comparisons favored Oil. Across 20,736 measured launches,
Oil won 12,425 pairs, tied none and lost 1,399. Different workloads have
different sample counts. These totals do not measure an average speedup.

The [collector](../../commands-checked/) checks output and exit status
before and after each batch. Timed launches discard stdout and check
exit status. All 180 preflight and postflight checks passed. No timings
were excluded. Both campaigns used the same five strict builds and
the same ten peer executables. See the [build and image hashes](nine/pins.json).

These are warm-input, whole-process measurements on shared Linux x64
CPU 9 on 12 December 2026 UTC. One-minute load readings ranged from
1.62 to 3.57. The individual sign intervals assume independent rounds
and have no multiple-comparison adjustment. Results do not establish
cold-cache behavior, performance on other machines or the impact of
any single code change.

## Verify the tagged images and reports

Use a Linux x64 Git checkout containing the tag. The [gate](../gate.py)
rebuilds all five commands with `--must-use --strict-borrows` and checks
the executable hashes against the measurements. The other commands
check the archives and regenerate the tables from the recorded samples.

```bash
set -euo pipefail
export TMPDIR=/tmp
m=bench.agent.commands-passes
d=bench/agent/commands-passes/v0.2.0
rev=3e9796e37955422a35ff152e64a4d6b8193d4d08
python3 -B -m "$m.gate" --candidate "$(git rev-parse 'v0.2.0^{commit}')"
for group in nine streams; do (cd "$d/$group" && sha256sum -c SHA256SUMS); done
python3 -B -m "$m.replay" --revision "$rev" --rounds 360 --directory "$d/nine" | diff -u "$d/nine/results.md" -
python3 -B -m "$m.controls" --revision "$rev" --rounds 36 --directory "$d/streams" | diff -u "$d/streams/results.md" -
python3 -B -m "$m.orders" "$d/nine" | diff -u "$d/nine/orders.md" -
```

See the [measurement instructions](../#repeat-the-nine-linux-x64-command-comparisons)
for the peer binaries and fresh collection. Write new samples to an empty
directory so the published runs remain available.
