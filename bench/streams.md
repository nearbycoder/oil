# Seven Oil commands on Linux pipes

[Interactive results](https://nearbycoder.github.io/oil/?suite=streams#benchmarks)
compare the [Oil programs at 7f9f3da](https://github.com/nearbycoder/oil/tree/7f9f3da90a5c30565fbdd03814a6da274a0c41b7/bootstrap/tools)
with GNU coreutils 9.12. The [pinned Blood tools](blood-linux-x86_64.json)
cover other commands. See the [three-way comparison](README.md#self-hosted-tools-on-linux-x64)
for grep, file discovery, disk usage, JSON and AWK.

## Wall time

Each cell gives **Oil / GNU** medians in milliseconds. Lower is better.
Bold cells mark a slower Oil median. Wins count the individual rounds
where the Oil command completed sooner. Each task has 31 measured rounds
per run.

| Oil command | GNU peer | Run 1 | Run 2 | Run 3 | Oil wins |
|---|---|---:|---:|---:|---:|
| `owc -l` | `wc` | 1.0101 / 2.1880 | 1.0053 / 2.1255 | 1.0037 / 2.1428 | 93/93 |
| `owc -c` | `wc` | 1.0063 / 2.1680 | 0.9987 / 2.1304 | 0.9992 / 2.1234 | 93/93 |
| `ohead -n 10000` | `head` | 0.2545 / 0.5908 | 0.2534 / 0.5767 | 0.2539 / 0.5717 | 92/93 |
| `ohead -c 1048576` | `head` | 0.4499 / 0.9695 | 0.4443 / 0.9527 | 0.4440 / 0.9544 | 93/93 |
| `otail -n 1000` | `tail` | 1.0442 / 2.5003 | 1.0358 / 2.4958 | 1.0326 / 2.4759 | 93/93 |
| `otail -c 65536` | `tail` | 0.9958 / 2.2823 | 0.9948 / 2.2743 | 0.9926 / 2.2668 | 93/93 |
| `ocut -d, -f2` | `cut` | 1.5856 / 2.2776 | 1.5847 / 2.2613 | 1.5808 / 2.2547 | 93/93 |
| `ocut -b 1-8` | `cut` | 1.3967 / 1.9862 | 1.3885 / 1.9763 | 1.3822 / 1.9504 | 93/93 |
| `ouniq -c` | `uniq` | 3.0471 / 4.7980 | 3.0450 / 4.7092 | 3.0245 / 4.7128 | 92/93 |
| `ouniq -d` | `uniq` | 2.9655 / 4.6818 | 2.9459 / 4.6741 | 2.9195 / 4.6389 | 93/93 |
| `opaste - -` | `paste` | 2.6805 / 4.4507 | 2.7437 / 4.4343 | 2.6690 / 4.4459 | 93/93 |
| `opaste -s -d,` | `paste` | 2.7652 / 4.2541 | 2.7308 / 4.2127 | 2.7414 / 4.2204 | 91/93 |
| `otr a-z A-Z` | `tr` | 1.5776 / 1.9830 | 1.5553 / 1.9797 | 1.5590 / 1.9585 | 92/93 |
| `otr -d 0-9` | `tr` | 1.5715 / 2.0078 | 1.5621 / 1.9919 | 1.5620 / 1.9719 | 93/93 |

Oil led all 42 wall and CPU medians and finished sooner in 1,297 of
1,302 paired rounds in [run 1](results/history/streams-seek-1.json),
[run 2](results/history/streams-seek-2.json) and [run 3](results/streams.json).
The writer and reader shared a logical CPU. See the [delivery experiment](optimization.md#input-delivery)
for the impact of putting the writer on another CPU or supplying a file.

## Earlier runs

After adding backoff on short reads, packed byte scans and in-place
deletion, Oil led all 42 wall medians in [run 1](results/history/streams-flow-1.json),
[run 2](results/history/streams-flow-2.json) and
[run 3](results/history/streams-flow-3.json). These images precede the
regular-file seek primitive. None of the pipe workloads use that shortcut.

Before those changes, Oil led on 36 of 42 task medians and finished sooner in 1,060 of 1,302
paired rounds. GNU wc led all three line counts and one byte count. GNU
cut led two byte selections. The paired 95% intervals computed with
[paired_wall](gaps.py) include zero in all six wc comparisons and two of
three byte selections. GNU tr used less CPU for deleting digits in every
run. Each sample remains available in [run 1](results/history/streams-1.json),
[run 2](results/history/streams-2.json) and [run 3](results/history/streams-3.json).
The [first run](results/history/streams-initial.json) used an earlier otail
with different read-error handling and is outside these counts.

## Reproduction

Run these commands from the repository root on Linux x64 with the checked
seed, Python 3.11 or later, GNU coreutils and Clang for the measurement
helper. Choose a logical CPU available to your process. The published
runs used CPU 6 on an AMD Ryzen AI Max+ 395.

```sh
mkdir -p out
python3 bench/streams.py --core 6 --runs 31 > out/streams.json
python3 bench/streams.py --check out/streams.json
python3 -m unittest discover -s tests -p test_streams.py
```

[The runner](streams.py) first reproduces the Linux compiler from its
source, checks the seed digest, builds every Oil command and checks the
ELF images. Both commands read identical 2,752,554-byte input through
a pipe under `LC_ALL=C`. The fixture contains 65,537 records, with a
singleton at the end. Independent Python transformations check all output
bytes, including padding, delimiters and the missing final partner for
paste. A nonzero exit, diagnostic or output mismatch stops the study.

Each round shuffles the tasks and alternates which program starts each
pair. Two warmups precede the recorded samples. The [meter](meter.c)
times process creation through exit, with output sent to `/dev/null`.
The Python writer shares the selected CPU. Wall time includes waits on
the pipe. CPU and peak RSS describe the measured child. File size excludes
shared libraries. These figures cannot isolate algorithm speed or predict
all workloads.

`--check` repeats the builds and correctness checks, verifies program hashes
and recomputes the reported medians. It requires the same installed GNU
executables as the recorded study. Set `QEMU_AARCH64` when running the
tests on x64 to compare all 14 ARM64 outputs too. The [pipeline example](../bootstrap/examples/streams/run.sh)
combines all seven commands in one state transition report.
