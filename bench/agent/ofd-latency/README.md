# First path from a sparse ofd search

On a warm 64,000-entry tree, the median time to read the first complete
sparse result fell from **4.408 ms** in the parent to **0.209 ms** with
[`ofd --stream`](../../../bootstrap/tools/ofd/). The first path arrived
earlier in all 16 measured pairs. The new default still sorts the 64 matches
before printing. Its median was 4.535 ms.

The [million-entry study](../million-walk/) found that even 1,000 sparse
matches fit the sorting buffer. Their 20,500 bytes also fit the 32 KiB
output buffer. Skipping the sort alone would still leave the reader waiting.
`--stream` flushes the first terminated record and batches the remainder in
discovery order. It makes no latency guarantee for the second match.

## Results

Times below are separate medians in milliseconds. The percentage columns
show the median of within-round changes from the parent and individual 95%
sign intervals. Negative values mean earlier delivery or completion.

| Search | Command | First path | Total | First change % [95% interval] | Total change % [95% interval] |
|---|---|---:|---:|---:|---:|
| Sparse | Parent ofd | 4.408 | 4.422 | | |
| Sparse | Updated default | 4.535 | 4.547 | +2.14 [−3.25, +7.03] | +2.15 [−3.15, +7.13] |
| Sparse | Updated `--stream` | 0.209 | 4.613 | −95.18 [−95.59, −94.12] | +3.43 [−3.77, +6.72] |
| Sparse | fd 10.5.0 | 17.924 | 18.235 | +311.83 [+299.43, +322.04] | +317.23 [+304.68, +326.81] |
| All | Parent ofd | 0.401 | 4.975 | | |
| All | Updated default | 0.402 | 5.031 | −2.24 [−4.90, +8.30] | +1.36 [−2.12, +4.24] |
| All | Updated `--stream` | 0.222 | 4.935 | −45.33 [−47.52, −41.26] | −1.20 [−5.31, +0.32] |
| All | fd 10.5.0 | 2.429 | 19.776 | +506.16 [+453.17, +542.48] | +297.26 [+284.37, +311.29] |

Sparse completion with `--stream` was slower in 10 of 16 pairs. All four
ofd completion intervals include zero. The data support an earlier first
record, with the effect on total time unresolved. The x64 image grew from
172,805 to 173,053 bytes. The [raw report](raw.json) retains every trial,
including warmups, first paths, peak RSS, extrema and output digests.

## Procedure and limits

- The [runner](run.py) uses the same verified Linux x64 seed for the parent
  `873b4686b5e653a84745ad24f550c627a4fca23f` and the updated sources. Both
  pass `check --json --all --strict-borrows` before the standard builds.
  The report includes source, seed, harness and executable identities.
- One private tree uses the [original recipe](../million-walk/run.py) with
  64 packages of 999 files each. From that root all commands used
  `-j 1 -H -I -0 --show-errors` followed by `-t f -F part000. .` for sparse
  or `'' .` for all entries. Only the opt-in command adds `--stream`.
  The walkers received just `LC_ALL=C`.
- The [reader](../million-walk/meter.c) times from before fork through the
  first read containing a NUL and through EOF and child exit. This includes
  startup, buffering and reader scheduling. The pipe held 8 KiB. The reader
  and walker could run concurrently on logical CPUs 24 and 28 of a shared
  AMD Ryzen AI Max+ 395 with Linux x64 and Btrfs. The earlier million-entry
  study shared one CPU. This smaller run does not predict million-entry,
  cold-cache, other filesystem or physical ARM64 timings.
- Two warmups (rounds −2 and −1) preceded 16 measured rounds per search.
  Each command occupied each position four times, and each search ran
  first eight times. No trials were dropped. Shared load and correlated
  samples can affect the intervals, which have no multiple-test adjustment.
- Every trial required exit zero, empty stderr, a final NUL and exact
  equality of sorted records with the generated paths, retaining duplicates.
  Sparse output had 64 records and 1,312 bytes. Full output had 64,000
  records and 1,311,328 bytes. Six untimed QEMU ARM64 replays checked the
  parent and both updated modes on the same tree. All ofd runs also checked
  output order. Filesystem order happened to match sorted order here.
  The [component tests](../../../bootstrap/tools/ofd/verify.py) deliberately
  supply roots out of order and check the first flush before a later diagnostic.

## Reproduce

From the repository root with Python 3.11+, audit the saved report without a
tree. To measure again, use Linux x64, local Git history, GNU stat, a C
compiler, fd, available logical CPUs and a disk-backed scratch directory.
Set `QEMU_AARCH64` to include the guest replays. The runner uses a two-minute
budget between walks and cleans up its private tree before printing JSON.

```sh
python3 -B -m bench.agent.ofd-latency.verify
mkdir -p out
python3 -B -m bench.agent.ofd-latency.run --scratch out --cpus 24 28 > out/ofd-latency.json
```
