# Freestanding Oil tools on Apple silicon

This suite compares nine unmodified Oil programs with their macOS system
counterparts. The Mac builds the tools locally from the transferred sources.
The 19 workloads measure command execution, including launch and regular
file I/O. The suite makes no network calls. The first four Apple M6 reports
cover the original 17 workloads. The next four include line and byte counts.

## Prepare on Linux

From the repository root, use Python 3.11+ and a new bundle directory.

```sh
driver=bench/agent/apple-tools/run.py
python3 -IB "$driver" --self-test
work=$(mktemp -d)
python3 -IB "$driver" --prepare "$work/apple-tools"
tar -C "$work" -czf "$work/apple-tools.tar.gz" apple-tools
sha256sum "$work/apple-tools.tar.gz"
```

[Preparation](run.py) checks both seed hashes, uses the existing
[Mac rebuild](../../../bootstrap/targets/macos/rebuild.sh) to reproduce
the Mac seed byte for byte and verifies the Mach-O structure and page
signatures of the seed and all nine cross-builds. Each Linux Oil build
must pass its cases against independently generated reference bytes.
The bundle includes the Mac seed, ordered sources, inputs, collector and
a plan with byte counts, SHA-256 digests, commands and expected outputs.

The self-test also exercises the Linux system commands and synthetic
reports. Set `QEMU_AARCH64` to a Linux ARM64 emulator path to exercise the
cross-built instructions using the repository's
[Linux syscall adapter](../../../bootstrap/targets/macos/verify_shared.py).
That test uses pipes and substitutes Linux system calls. It cannot check
the Darwin loader, native metadata calls, Apple tools or physical speed.

## Collect on a trusted Apple silicon Mac

Transfer only the archive. Check its SHA-256 against the Linux value
before extracting into a fresh working directory. The bundle executes
code. Use native arm64 Python 3.9+ and the system signature verifier.

```sh
shasum -a 256 apple-tools.tar.gz
tar -xzf apple-tools.tar.gz
python3 -IB apple-tools/measure.py --rounds 31 > raw.json
```

The standalone [collector](measure.py) checks the bundle, verifies the
seed with `codesign --verify --strict`, builds with an empty environment
and checks each new tool's signature and identity against the Linux
cross-build. System commands use absolute paths and must contain an ARM64
slice. There is no PATH fallback. Compilation, signature checks and
transfer happen outside the timer.

| Oil | System command | Workloads |
|---|---|---|
| `ohead` | `/usr/bin/head` | First 10,000 lines or 1 MiB |
| `otail` | `/usr/bin/tail` | Last 1,000 lines or 64 KiB |
| `ocut` | `/usr/bin/cut` | Second comma field or bytes 1–8 |
| `ouniq` | `/usr/bin/uniq` | Repeated groups or singletons |
| `opaste` | `/usr/bin/paste` | Pair stdin lines or join serially with commas |
| `otr` | `/usr/bin/tr` | Uppercase ASCII or delete digits |
| `owc` | `/usr/bin/wc` | Count LF bytes (`-l`) or all bytes (`-c`) |
| `oawk` | `/usr/bin/awk` | Sum column three or filter and reorder fields |
| `ojq` | `/usr/bin/jq` | Extract paths, decoded names or names of accepted events |

The first seven tools share the 65,537-line [streams fixture](../../streams.py).
Serial paste explicitly takes `-`. Singleton selection avoids differences
in count padding. AWK processes 65,536 CSV records. The JSON fixture has
16,384 events, including escaped Unicode and quotes. If system jq is
absent, the three JSON cases still check Oil output and appear as
`unavailable` with no timings. Any wrong output, diagnostic, timeout
or nonzero exit aborts collection.

### Count output checks

The Mac compiler now supports `packed_file_info_at` and builds
[owc](../../../bootstrap/tools/owc/) unchanged. Both commands receive
the stream on stdin without a filename.
`line_count` expects `65537\n` and `byte_count` expects `2752554\n`.
Oil and the Linux system smoke test must produce those exact bytes.

Only the Mac system commands `/usr/bin/wc -l` and `/usr/bin/wc -c` may add
leading ASCII spaces, up to an eight-column field before the LF. The plan
lists the byte length and SHA-256 for each allowed rendering. Preflight
records the matching raw identity per flag in the report's `wc_stdout`.
Every later invocation must match that identity, including the padding.
The offline checker validates both identities against the rebuilt plan.

## Verify and read results

Return the raw JSON to the same Linux checkout. These commands rebuild the
plan, check input and executable identities against it, replay the order,
validate every duration and recompute the summary. The second command
prints the statistics as JSON.

```sh
python3 -IB bench/agent/apple-tools/run.py --check raw.json
python3 -IB bench/agent/apple-tools/run.py --check raw.json --json
```

* Each command gets only `LC_ALL=C`, freshly opened regular stdin and fresh
  temporary stdout and stderr files. The timer covers Python's blocking
  subprocess launch through exit. File setup, status checks and hashing
  are outside it. Preflight, warmups and **every** measured invocation must
  produce the expected stdout length and SHA-256, exit zero and leave stderr
  empty. Output writes are buffered by the filesystem without an fsync.
* Each round shuffles cases and runs the two participants back to back.
  The first side is balanced within one start per case. The default seed is
  44577. Use `--seed` for a different reproducible order and `--rounds`
  for 6–1001 measured pairs per case. The report retains both warmup rounds
  and every subsequent pair in execution order. Only measured pairs enter
  the statistics.
* Each side has a separate wall-time median in ms. The paired statistic is
  the median of `100 × (Oil ns − system ns) / system ns` within rounds.
  An exact two-sided sign interval for the median uses at most 2.5% in
  each binomial tail. A wholly negative interval favors Oil, a wholly
  positive interval favors the system command and an interval touching
  zero is inconclusive. All cases remain visible, including losses and ties.
* The intervals are individual, with no multiple-comparison adjustment.
  Scheduling, thermal state, cache effects and correlated rounds can affect
  results. Regular files allow seeking and size lookups. The byte count
  measures the whole command, so it cannot establish read throughput.
  Without Linux procfs, `owc -c` reads the stream and `otail` may also
  fall back to scanning.
  These runs cover specific command lines on one host. The verifier can
  check the format of reported system binary hashes but cannot authenticate
  the host or reproduce macOS binaries on Linux.

## Physical Apple M6 results

Four other source sets failed to cross-compile with the original Mac seed
`3434d670296d`. The first unknown functions were `packed_file_info_at`
in `owc`, `packed_dir_read_at` in `ogrep`, `unix_ms` in `ofd` and
`dir_release` in `odu`. No sources were patched to include those tools.

On macOS 27.3 the Oil commands had lower median elapsed times than the
system tools on 14 of 17 workloads in both the [first run](first.md)
and [repeat](repeat.md). The same three workloads favored the system
commands in both runs. Reading the last 1,000 lines with `otail`, selecting
and reordering fields with `oawk`, and filtering events with `ojq` all took
longer. The JSON filter had the largest relative gap. Its first median
was 35.11 ms against 15.98 ms for system jq.

Each run used 31 pairs per workload on one physical machine with an
independent order seed. Every timed output matched. These are warm
command measurements including startup and file I/O. There was no Blood
executable in this comparison. To reproduce the report verification,
use the [recorded revision](https://github.com/nearbycoder/oil/tree/fbf7c9ff4a064217377121dff68ce4e10704ff02)
with the [first](first.json) and [repeat](repeat.json) raw files.
`run.py --check` rebuilds its plan from the checkout, so a changed
compiler or tool can invalidate that comparison.

## Rerunning the three slower workloads

At [e19e7308](https://github.com/nearbycoder/oil/tree/e19e7308934a932ba0c052d56a6b53bb50232f57)
we ran all 17 workloads twice more on the same Mac. Arguments, input
bytes, expected outputs, system executable hashes and order seeds matched
the original study. The Mac compiler and three command implementations
changed. Each interval compares Oil with its system peer within one run.
The four runs do not isolate the effect of any individual code change.

| Workload | Updated Oil / system (ms) | Repeat Oil / system (ms) | Paired result in both runs |
| --- | ---: | ---: | --- |
| Last 1,000 lines | 1.508 / 1.513 | 1.491 / 1.473 | Inconclusive |
| Filter and reorder fields | 5.123 / 23.613 | 5.168 / 23.595 | Oil faster |
| Filter JSON events | 3.061 / 15.758 | 3.091 / 15.928 | Oil faster |

The [updated run](updated.md) and [repeat](updated-repeat.md) each
favored Oil on 16 workloads. The 95% intervals for the last 1,000 lines
included zero in both runs. The small difference between separate
medians changed sign. Verify [run one](updated.json) and [run two](updated-repeat.json)
with `run.py --check` from the linked revision.

## Adding line and byte counts

On 12 December 2026 we ran all 19 workloads on the Apple M6 with macOS
27.3, using [6a275ad8](https://github.com/nearbycoder/oil/tree/6a275ad8f67a85da23b1861b2b3cf51956c2eee3).
The [first run](counts.json) and [repeat](counts-repeat.json) each used
31 shuffled pairs per workload. Each favored Oil on 17 workloads. The
last 1,000 lines remained inconclusive. The system `wc` won on byte count.

| Regular file | Oil / wc in ms | Repeat in ms | Paired change with 95% interval | Repeat |
| --- | ---: | ---: | ---: | ---: |
| 65,537 lines | 1.620 / 3.268 | 1.614 / 3.222 | −50.64% [−51.41, −48.55] | −49.91% [−50.65, −47.62] |
| 2,752,554 bytes | 1.578 / 1.442 | 1.604 / 1.382 | +13.20% [+5.34, +16.99] | +17.61% [+14.46, +20.31] |

The byte-count implementation at this revision looks for Linux procfs
metadata and reads the entire input on macOS. Verify the raw files with
`run.py --check` at the linked revision. The verifier checks the leading
spaces in the system command's output separately for each flag.

## Counting bytes from the open descriptor

At [d4287493](https://github.com/nearbycoder/oil/tree/d42874933675b8463683d05cc4c41ae71af8ce3e),
`owc` can identify regular files on macOS via `/dev/fd/0` and seek to
the end of the input. The [first run](descriptors.json) and
[repeat](descriptors-repeat.json) used the same machine, workloads,
order seeds and 31 pairs. Both favored Oil on 17 of 19 comparisons.
The last 1,000 lines remained inconclusive. Check each file with
`run.py --check` from this revision.

| Regular file | Oil / wc in ms | Repeat in ms | Paired change with 95% interval | Repeat |
| --- | ---: | ---: | ---: | ---: |
| 65,537 lines | 1.620 / 3.297 | 1.625 / 3.236 | −50.05% [−50.93, −49.38] | −49.88% [−51.63, −48.78] |
| 2,752,554 bytes | 1.502 / 1.432 | 1.480 / 1.422 | +5.02% [+0.003, +8.53] | +5.46% [+1.91, +11.54] |

The byte-count gap narrowed in these runs. System `wc` still won 22 and
25 of the 31 pairs. The intervals compare commands within each run. The
two versions of `owc` ran in separate sessions, so the difference between
versions also includes changes in machine load.
