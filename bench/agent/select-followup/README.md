# Conditional JSON projections on Linux x64

On CPU 12 of one AMD Ryzen AI Max+ 395, the median elapsed time for
`ojq -r 'select(.ok) | .user.name'` fell from 35.45 ms to 1.06 ms.
The input is the 16,384-event [Apple tools fixture](../apple-tools/run.py).
Both participants were Linux x64 builds of freestanding ojq. This run
does not measure macOS performance.

| Case | Parent ms | Change ms | Paired median change | 95% sign interval |
| --- | ---: | ---: | ---: | ---: |
| accepted | 35.452 | 1.059 | −97.00% | −97.12% to −96.96% |
| numbers | 25.613 | 0.839 | −96.73% | −96.82% to −96.71% |
| changing | 28.485 | 28.617 | +0.66% | −0.02% to +0.87% |
| names | 0.997 | 0.992 | +1.46% | −2.02% to +4.39% |
| paths | 0.990 | 1.016 | +1.93% | −2.71% to +5.71% |

The two conditional filters with stable layouts improved in all 31 pairs.
The intervals for the other three cases include zero. The paired statistic
uses each round's relative change, so its sign can differ from the
difference between the two separate medians.

## What changed

The existing matcher handles a top-level builtin `select` on one field
followed by a chain of static object keys. A complete, fully parsed
sample must have a boolean predicate and a string or number at the
projected path. The reader revisits that sample to locate the predicate
even when several keys share a boolean value. A rejected sample can
establish a layout without emitting a result.

Every replay validates the whole record. A false or null predicate skips
output and preserves the previous result for `-e`. A mismatch returns to
the ordinary reader. Two samples without a successful replay pause
sampling until the next input page. This bounds extra work for changing
keys. The ordinary evaluator handles computed selectors, incompatible
types and filters with local definitions.

## Reproduce

From this revision and a checkout with parent
`f282dda10c26e41bd82b07840eccbdd7ca5fb93e` available locally, run
the following on Linux x64 with Python 3.11+ and jq 1.8 at `/usr/bin/jq`.

```sh
study=bench/agent/select-followup
python3 -IB "$study/run.py" --check "$study/linux-x64.json"
work=$(mktemp -d)
python3 -IB "$study/run.py" --cpu 12 > "$work/result.json"
python3 -IB "$study/run.py" --check "$work/result.json"
```

The [driver](run.py) builds both source sets with the same checked seed.
It uses the three original JSON cases and two more 16,384-row inputs for
`select(.active) | .meta.score`. In `numbers` the predicate precedes the
number and an independent boolean follows it. In `changing` an additional
key changes on every row. All five outputs are generated independently
and checked against jq and both builds before measurement.

The [collector](../apple-tools/measure.py) times launch through exit with
regular files and checks exit zero, empty stderr, output length and SHA-256
on every invocation. The [raw data](linux-x64.json) retains two warmup
rounds and 31 measured pairs per case, randomized with seed 44577 and
balanced for first position. The intervals are individual. Scheduling and
cache effects can affect these short runs. The check rebuilds both images,
checks the fixtures and outputs, replays the schedule and recalculates
the statistics. It cannot authenticate the recorded host or elapsed times.

For correctness, run [the component verifier](../../../bootstrap/tools/ojq/verify.sh).
The standalone [conditional projection tests](../../../bootstrap/tools/ojq/tests/select_projection.py)
and [error prefix tests](../../../bootstrap/tools/ojq/tests/try_prefix.py)
take a directory containing `ojq-linux-x64` or `ojq-linux-arm64`, then
the target name and an optional emulator path.
