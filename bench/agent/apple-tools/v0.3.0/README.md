# Oil 0.3.0 on Apple silicon

On an Apple M6 running macOS 27.3, Oil led the system command in 17 of
19 workloads in each of two runs. Counting bytes with `owc` was slower
by 5.78% and 4.97%. Taking the last lines with `otail` was inconclusive
both times. See the [paired results and launch-order tables](results.md).

The [collector](../measure.py) checked the release compiler, native
signatures, nine command builds, input bytes, stdout and exit status.
The [first](one.json) and [second](two.json) reports each contain 60
pairs per workload, half with Oil first and half with the system command
first, plus two warmups. Timings include launch and regular file I/O.
Intervals use the paired sign method. System commands come from
`/usr/bin` and are recorded by digest. These are default Oil builds on
macOS. The strict Linux x64 comparisons with Blood are [separate](../../commands-passes/v0.3.0/).
No macOS Blood measurements or emulated timings are included.

From the tagged checkout on Linux, reproduce the preparation, verify
every scheduled pair and regenerate both tables.

```sh
d=bench/agent/apple-tools/v0.3.0
python3 -IB "$d/replay.py" | diff -u "$d/results.md" -
```
