# Freestanding ogrep short literals

On this Linux x64 host, ogrep cut the median time to count matches of
`offset_Z` in a file full of `offset_` prefixes from **6.645 to 2.207 ms**.
Ripgrep 16.0.0 took 3.402 ms. The updated scanner was faster than
`1462112` in all 710 paired trials across the ten workloads in the first
table. Ripgrep still led on sparse `-Fo` output and on occurrence counts
at stride 17. All nine control intervals included zero. The x64 binary
grew by 960 bytes to 268,927 bytes.

For spans of at least 256 candidate starts the scanner can skip to the
first occurrence of a literal's final byte pair before checking masks.
When earlier code has not searched for the first pair, the scanner
can use that pair too. Single-byte literals use a byte search. Pending
hits, inverted matches and context still require the intervening rows.
Unlimited direct occurrence counts read up to 64 KiB from explicit
files or stdin. Directory walks retain the 4 KiB binary check.

## Measurements

Synthetic inputs have 300,000 source lines. A stride of 1,009 puts a
function declaration on lines 1, 1,010, 2,019 and so on. Each declaration
contains two copies of `fn ` with a trailing space. The other lines use
an `offset_` variable. The files
range from 19.1 to 19.7 MB. `offset_Z` shares the common prefix and
`Xet` shares the common suffix `et`. Both are absent, as are `Z` and
`xy`. The UTF-8 control replicates the [command study](../../agent/commands/)
input of 150,000 lines with occasional `café` and `needle`.

All times are wall-clock milliseconds. Columns report medians. The
difference is the median of within-round after-minus-before differences
with a per-workload 95% sign-test interval.

| Short literals | Stride | Before | After | Paired difference [95% interval] | rg |
|---|---:|---:|---:|---:|---:|
| `-Fc offset_Z` | 1009 | 4.002 | 2.347 | -1.660 [-1.742, -1.573] | 3.327 |
| `-Fn offset_Z` | 1009 | 5.641 | 2.205 | -3.505 [-3.582, -3.420] | 3.679 |
| `-F --count-matches offset_Z` | 1009 | 6.645 | 2.207 | -4.510 [-4.566, -4.421] | 3.402 |
| `-F --count-matches Xet` | 1009 | 5.350 | 2.180 | -3.180 [-3.228, -3.114] | 3.044 |
| `-F --count-matches xy` | 1009 | 5.294 | 2.117 | -3.193 [-3.238, -3.121] | 3.208 |
| `-Foc Z` | 1009 | 4.888 | 1.998 | -2.942 [-3.006, -2.903] | 2.946 |
| `-F --count-matches 'fn '` | 1009 | 5.415 | 3.048 | -2.355 [-2.414, -2.281] | 3.296 |
| `-F --count-matches 'fn '` | 17 | 6.017 | 4.923 | -1.093 [-1.174, -0.980] | 4.370 |
| `-F --count-matches 'fn '` | 2 | 6.873 | 5.837 | -1.035 [-1.133, -0.880] | 10.977 |
| `-Fo 'fn '` | 1009 | 8.001 | 5.160 | -2.780 [-2.942, -2.695] | 3.188 |

| Controls | Stride | Before | After | Paired difference [95% interval] | rg |
|---|---:|---:|---:|---:|---:|
| `-Fc 'fn '` | 1009 | 1.886 | 1.923 | +0.044 [-0.103, +0.092] | 3.105 |
| `-Fvc 'fn '` | 1009 | 3.991 | 3.996 | +0.033 [-0.037, +0.070] | 4.769 |
| `-Fc xy` | 1009 | 1.916 | 1.895 | +0.049 [-0.080, +0.092] | 3.100 |
| `-Fn 'fn '` | 1009 | 2.326 | 2.424 | +0.048 [-0.090, +0.128] | 3.612 |
| `-Fc 'fn '` | 17 | 2.128 | 2.136 | +0.021 [-0.163, +0.196] | 3.724 |
| `-Fvc 'fn '` | 17 | 4.466 | 4.509 | +0.029 [-0.062, +0.140] | 5.496 |
| `-Fc 'fn '` | 2 | 2.658 | 2.642 | +0.075 [-0.184, +0.195] | 5.590 |
| `-Fvc 'fn '` | 2 | 4.611 | 4.587 | +0.025 [-0.088, +0.119] | 6.571 |
| `-Eutf-8 -Fc needle` | utf8 | 1.059 | 1.112 | -0.016 [-0.138, +0.147] | 1.921 |

## Protocol and reproduction

The [runner](run.py) extracts the ogrep sources and manifest-checked
Linux x64 seed from `1462112`. Only `bootstrap/tools/ogrep/main.oil`
comes from the working tree for the second build. The runner checks
both ELF images and pins all participants to the chosen CPU. Every
invocation reads a regular file from tmpfs through stdin. Timing includes
startup, output capture and exit. The Python oracle checks exact stdout,
empty stderr and exit status for every run. Misses require status 1
and empty stdout. Hits require status 0. Ripgrep uses `--no-config -j1`.

[Raw samples](samples.json) include two discarded warmup rounds and
71 measured rounds on logical CPU 13 of a shared AMD Ryzen AI Max+ 395
host under Linux x64 with Python 3.14.8. Seed 73547 shuffles workloads,
the order of the adjacent ogrep builds and whether ripgrep runs first
or last. The samples include source, executable, input and output
hashes. Warm caches and other host activity can affect results. The
intervals assume independent rounds with a common median and have no
adjustment for multiple comparisons.

Run from the repository root with the commit available locally and
ripgrep on PATH. Choose a CPU available to the process.

```sh
TMPDIR=/tmp python3 -B -m bench.updates.ogrep-followup.run --core 13 --runs 71 > /tmp/ogrep-samples.json
```

The [differential suite](../../../bootstrap/tools/ogrep/verify.py)
also checks split literals, false suffixes, unterminated rows, NUL
separators and pending hits. The updated scanner passed 845 literal and
1,011 CLI comparisons against ripgrep, 15 limit checks and 16 live pipe
checks per target on native Linux x64 and QEMU Linux ARM64. Both frozen
seeds produced byte-identical images for each target. Timing covers x64
only.
