# First result and peak RSS on a million-entry tree

On the full listing, [freestanding ofd](../../../bootstrap/tools/ofd/) returned
its first path in **0.575 ms** and finished in **91.831 ms** at the median.
With just one match per directory, ofd took almost the entire walk to return
anything. The gap between first path and completion was under 0.1 ms in all
12 sparse trials.

Each cell gives the median and [minimum, maximum] over 12 measured walks.
The [raw run](raw.json) includes both warmups per tool and search.

| Search | Tool | First complete path (ms) | Total (ms) | Peak RSS (KiB) |
|---|---|---:|---:|---:|
| All 1,000,000 entries | ofd | 0.575 [0.516, 3.221] | 91.831 [86.135, 102.197] | 562 [524, 576] |
| All 1,000,000 entries | fd | 3.009 [2.803, 3.371] | 361.154 [339.522, 378.834] | 14,990 [14,772, 17,100] |
| 1,000 matching files | ofd | 91.177 [84.680, 100.606] | 91.259 [84.752, 100.693] | 532 [516, 564] |
| 1,000 matching files | fd | 227.353 [109.294, 332.950] | 331.332 [309.561, 346.140] | 15,124 [14,900, 15,500] |

The sparse search fits [ofd's 1,000-result sorting buffer](../../../bootstrap/tools/ofd/walk.oil#L738).
It sorts at the end of traversal. The full listing crosses the threshold
and streams in batches. First-result latency also varied widely for fd in
the sparse search. Three of its 12 outputs arrived in sorted order and
nine started with `./pkg999/part000.txt`. Both orders gave the same paths.

## What ran

The [runner](run.py) built the unmodified Linux x64 Oil sources at
`8c1557bdd9204c4129cd0af3ab273b0191f54178` with the checked-in x64 seed and
compared the resulting ELF with fd 10.5.0 on 12 December 2026. It verified
the seed digest and ran the strict borrow check before the standard build.
The report records ordered sources, SHA-256 digests, commands and host details.

The root contains `pkg000` through `pkg999`, each holding 999 empty regular
files named `part000` through `part998` plus an extension. Select `rs`, `md`,
`oil` or `txt` at index `(package + part) % 4`. The million entries include
the 1,000 directories and exclude the root. Each tool ran there with just
`LC_ALL=C` in its environment, using these two argument lists.

```sh
-j 1 -H -I -0 --show-errors '' .
-j 1 -H -I -0 --show-errors -t f -F part000. .
```

Each of the 56 walks exited zero with empty stderr. After timing, the runner
required a final NUL and compared every sorted record with the list generated
from the recipe, preserving duplicates. The full listing was 20,489,500 bytes
and the sparse listing 20,500 bytes. The report retains each first path, byte
and record counts, original and sorted hashes, and all samples in run order.
Each tool went first in six measured pairs per search. The search order
switched every two rounds. No measured trial was dropped or retried.

## Measurement limits

- The [C reader](meter.c) starts a monotonic clock just before fork. It times
  the first read containing a NUL and continues draining until EOF, stopping
  after `wait4`. Startup, output buffering, copying and reader scheduling
  count. First path measures when a consumer sees a complete record. It can
  lag discovery inside the walker. Python receives the bytes after timing.
- Peak RSS is the Linux child's `wait4` high-water mark. A fresh small
  launcher keeps the Python oracle out of it. This includes resident shared
  mappings, excludes the reader and filesystem cache, and does not measure
  reserved address space or isolate memory allocated by traversal.
- The pipe was fixed at 8 KiB before fork. The [initial run](default-pipe.json)
  used `F_GETPIPE_SZ` alone and found both 8 and 64 KiB capacities, including
  changes within pairs. Its samples are kept separately. The two runs used
  identical walker binaries. Load also varied, so differences between runs
  cannot be attributed to pipe size alone.
- Linux x64, AMD Ryzen AI Max+ 395, logical CPU 19 shared by reader and
  walkers, Btrfs, warm caches, no CPU isolation. The tree is shallow with
  short ASCII paths and ignores disabled. These timings cover neither cold
  storage nor deep trees, metadata filters, other processors or hosted ofd.

## Reproduce

From the repository root, audit the saved counts, sorted hashes, trial order
and summaries without creating any files.

```sh
python3 -IB bench/agent/million-walk/verify.py
```

To measure again, choose an available logical CPU and an existing disk-backed
scratch directory. The example uses ignored `out/`. Linux x64, Python 3,
Git, GNU stat, a C compiler and fd on PATH are required.

```sh
mkdir -p out
bench=bench/agent/million-walk
python3 -IB "$bench/run.py" --scratch out --cpu 19 --smoke > out/walk-smoke.json
python3 -IB "$bench/run.py" --scratch out --cpu 19 > out/walk-million.json
```

The smoke test creates 4,000 entries. The full run checks for 8 GiB free
and 1.1 million available inodes on filesystems with fixed inode counts.
Btrfs allocates inodes dynamically and reports zero slots. Before this run
it had over 1 TB available and over 6 GiB of unused allocated metadata.
The runner checks a five-minute budget between directories and walks, with
a 30-second timeout per walk. Cleanup of the private temporary directory
can take additional time. The report is written only after cleanup.
