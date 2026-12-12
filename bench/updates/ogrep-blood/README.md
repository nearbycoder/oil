# Fixed-string occurrences with ogrep, Blood bgrep and ripgrep

For sparse `-Fo 'fn '` output on this host, the median wall times were
**1.319 ms for ogrep, 1.790 ms for bgrep and 2.204 ms for ripgrep**.
At medium density, `-F --count-matches 'fn '` took 1.402, 2.487 and
3.317 ms respectively. All three commands passed the same byte and
status checks on every workload. Each paired interval below favored
ogrep. These measurements cover the listed single-threaded searches
on synthetic data from one Linux x64 host.

## Results

The inputs and expected outputs match all ten occurrence cases in the
[previous study](../ogrep-occurrences/). All three columns use fresh
measurements from the same run. Each file has 300,000 source lines and
occupies 19.1 to 19.7 MB. Every stride begins with a line containing two
copies of `fn ` including the trailing space. For stride 17 these are
lines 1, 18, 35 and so on. The remaining lines declare `offset_`
variables. Strides 1,009, 17 and 2 yield 596, 35,296 and 300,000
matches. The last four searches miss entirely.

Times are medians in milliseconds. Differences are medians of the
within-round differences with two-sided 95% sign-test intervals.
Negative differences mean less elapsed time for ogrep.

| Fixed search | Stride | ogrep | bgrep | rg | ogrep − bgrep [95% interval] | ogrep − rg [95% interval] |
|---|---:|---:|---:|---:|---:|---:|
| `-Fo 'fn '` | 1009 | 1.319 | 1.790 | 2.204 | -0.447 [-0.516, -0.401] | -0.876 [-0.923, -0.815] |
| `-Fo 'fn '` | 17 | 1.682 | 3.014 | 4.887 | -1.335 [-1.388, -1.306] | -3.181 [-3.254, -3.094] |
| `-Fo 'fn '` | 2 | 3.175 | 11.372 | 23.244 | -8.216 [-8.281, -8.151] | -20.165 [-20.439, -19.055] |
| `-F --count-matches 'fn '` | 1009 | 1.147 | 1.806 | 2.268 | -0.614 [-0.656, -0.590] | -1.087 [-1.128, -0.964] |
| `-F --count-matches 'fn '` | 17 | 1.402 | 2.487 | 3.317 | -1.063 [-1.139, -1.013] | -1.927 [-1.977, -1.871] |
| `-F --count-matches 'fn '` | 2 | 2.906 | 7.150 | 9.990 | -4.281 [-4.353, -4.218] | -7.095 [-7.256, -7.036] |
| `-F --count-matches offset_Z` | 1009 | 1.089 | 1.493 | 2.359 | -0.438 [-0.467, -0.387] | -1.253 [-1.302, -1.210] |
| `-F --count-matches xy` | 1009 | 1.078 | 1.514 | 2.147 | -0.448 [-0.488, -0.417] | -1.028 [-1.094, -0.982] |
| `-Foc Z` | 1009 | 0.969 | 1.638 | 2.005 | -0.650 [-0.677, -0.603] | -1.044 [-1.081, -0.995] |
| `-F --count-matches Xet` | 1009 | 1.121 | 1.569 | 2.140 | -0.411 [-0.473, -0.388] | -0.997 [-1.058, -0.948] |

## Conditions and correctness

The [runner](run.py) passes every tool `--no-config -j1` followed by
the exact arguments shown. The pinned bgrep 0.1.7 advertises fixed
strings, individual match counts and matching spans. The runner
verifies its SHA-256 against the [prior command suite](../../results/freestanding.json)
and checks ripgrep 16.0.0 against the previous occurrence study. It
builds ogrep from the following local commits.

| Input | Commit |
|---|---|
| Freestanding ogrep sources | `b473d44479463ec13d745a41757ee94675079e04` |
| Linux seeds and checksum list | `90b6e9ec7edc34bef886fd11d4800dc83a3d68ea` |

Both seeds produced identical binaries per Linux target. Before timing,
native ogrep, untimed ARM64 ogrep under QEMU, bgrep and ripgrep all
matched the independent Python oracle on the ten workloads.
The same programs also passed 12 small, untimed probes for multiple
matches, overlapping candidates, Unicode and NUL-delimited input
using `-Fo`, `-Foc` and `-F --count-matches`. No command refused a
workload or gave a different result. All measured invocations checked
every byte of stdout, empty stderr and the exit status. Hits require
status 0. Misses require status 1 with empty stdout.

The [raw samples](samples.json) include file and executable hashes,
versions, argument lists and nanoseconds in execution order. Two warmup
rounds preceded 51 measured rounds. Seed 91407 shuffled the cases in
each round and the three commands within each case. The host was a
shared AMD Ryzen AI Max+ 395 running Linux x64 and Python 3.14.8.
All timed commands ran on logical CPU 14 with `LC_ALL=C` and `TZ=UTC`.
Each received a regular Btrfs file on stdin. Timing included startup,
reading, output capture and exit. Warm caches, host activity and
process startup can affect the results. The intervals assume independent
rounds with a common median and have no multiple-comparison adjustment.
The study covers individual fixed-string matches. Directory walks,
regular expressions and matching-line counts have different workloads.

## Reproduction

From the repository root, check the sample digest, reference pins,
generated fixtures, oracle, execution order, statistics and table
offline with Python 3.11 or later.

```sh
python3 -B -m bench.updates.ogrep-blood.run --check
```

Untimed replay needs the two commits locally, Linux x64, the reference
binaries identified in the samples, and `qemu-aarch64` on PATH or in
`QEMU_AARCH64`. Supply `--rg` if the pinned executable is outside PATH.
The runner performs no downloads.

```sh
python3 -B -m bench.updates.ogrep-blood.run --replay --bgrep out/wave5/blood12/bgrep
```

For a new comparison, choose an available logical CPU and set `TMPDIR`
to a directory on the intended filesystem. The runner refuses to time
the comparison if any preflight check fails.

```sh
python3 -B -m bench.updates.ogrep-blood.run --measure --core 14 \
  --bgrep out/wave5/blood12/bgrep > /tmp/ogrep-blood.json
```
