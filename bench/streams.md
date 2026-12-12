# Seven Oil commands on Linux pipes

[Interactive results](https://nearbycoder.github.io/oil/?suite=streams#benchmarks)
compare the [Oil programs at 7d582fc](https://github.com/nearbycoder/oil/tree/7d582fcc47c9f3654b26102ba0b86a703953107e/bootstrap/tools)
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
| `owc -l` | `wc` | 1.0122 / 2.1479 | 1.0152 / 2.1689 | 1.0099 / 2.1607 | 93/93 |
| `owc -c` | `wc` | 1.0079 / 2.1313 | 1.0093 / 2.1325 | 1.0056 / 2.1274 | 93/93 |
| `ohead -n 10000` | `head` | 0.2574 / 0.5781 | 0.2545 / 0.5852 | 0.2529 / 0.5811 | 93/93 |
| `ohead -c 1048576` | `head` | 0.4494 / 0.9711 | 0.4480 / 0.9711 | 0.4516 / 0.9603 | 93/93 |
| `otail -n 1000` | `tail` | 1.0479 / 2.4874 | 1.0526 / 2.4763 | 1.0497 / 2.4689 | 93/93 |
| `otail -c 65536` | `tail` | 1.0061 / 2.2994 | 1.0038 / 2.3108 | 0.9979 / 2.2796 | 93/93 |
| `ocut -d, -f2` | `cut` | 1.4928 / 2.2954 | 1.4884 / 2.3184 | 1.4855 / 2.2818 | 93/93 |
| `ocut -b 1-8` | `cut` | 1.3930 / 1.9783 | 1.3903 / 1.9755 | 1.3858 / 1.9807 | 92/93 |
| `ouniq -c` | `uniq` | 2.8794 / 4.8078 | 2.8744 / 4.7817 | 2.8539 / 4.7755 | 92/93 |
| `ouniq -d` | `uniq` | 2.8197 / 4.6691 | 2.8403 / 4.6652 | 2.8208 / 4.6692 | 93/93 |
| `opaste - -` | `paste` | 2.2282 / 4.4935 | 2.0806 / 4.4705 | 2.1905 / 4.4580 | 93/93 |
| `opaste -s -d,` | `paste` | 2.2010 / 4.2723 | 2.0982 / 4.2588 | 2.1777 / 4.2419 | 93/93 |
| `otr a-z A-Z` | `tr` | 1.5716 / 2.0093 | 1.5797 / 2.0126 | 1.5755 / 1.9859 | 93/93 |
| `otr -d 0-9` | `tr` | 1.5831 / 2.0080 | 1.5852 / 2.0176 | 1.5778 / 2.0031 | 93/93 |

Oil led on 42 of 42 wall medians and 42 of 42 CPU medians. It finished sooner
in 1,300 of 1,302 paired rounds in [run 1](results/history/streams-values-1.json),
[run 2](results/history/streams-values-2.json) and [run 3](results/streams.json).
The writer and reader shared a logical CPU. See the [delivery experiment](optimization.md#input-delivery)
for the impact of putting the writer on another CPU or supplying a file.

## Earlier runs

Before records and enums, Oil led on all 42 wall and CPU medians
and finished sooner in 1,295 of 1,302 paired rounds in
[run 1](results/history/streams-language-1.json),
[run 2](results/history/streams-language-2.json) and
[run 3](results/history/streams-language-3.json).

Before the language changes, Oil led on all 42 wall and CPU medians
and finished sooner in 1,297 of 1,302 paired rounds in
[run 1](results/history/streams-seek-1.json),
[run 2](results/history/streams-seek-2.json) and
[run 3](results/history/streams-seek-3.json).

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
