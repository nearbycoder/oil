# Seven Oil commands on Linux pipes

[Interactive results](https://nearbycoder.github.io/oil/?suite=streams#benchmarks)
compare the [Oil programs at 0a601d1](https://github.com/nearbycoder/oil/tree/0a601d12e49d5dbe08aec7f9464b38ed13d37e15/bootstrap/tools)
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
| `owc -l` | `wc` | 1.0040 / 2.1503 | 1.0135 / 2.1545 | 1.0145 / 2.1909 | 93/93 |
| `owc -c` | `wc` | 1.0061 / 2.1258 | 1.0051 / 2.1429 | 1.0130 / 2.1484 | 92/93 |
| `ohead -n 10000` | `head` | 0.2512 / 0.5802 | 0.2544 / 0.5826 | 0.2578 / 0.5890 | 92/93 |
| `ohead -c 1048576` | `head` | 0.4461 / 0.9729 | 0.4549 / 0.9759 | 0.4526 / 0.9788 | 92/93 |
| `otail -n 1000` | `tail` | 1.0399 / 2.4785 | 1.0430 / 2.5151 | 1.0435 / 2.4633 | 93/93 |
| `otail -c 65536` | `tail` | 0.9989 / 2.2753 | 0.9995 / 2.3000 | 0.9980 / 2.2841 | 93/93 |
| `ocut -d, -f2` | `cut` | 1.4740 / 2.2811 | 1.4855 / 2.2847 | 1.4917 / 2.2858 | 91/93 |
| `ocut -b 1-8` | `cut` | 1.3772 / 1.9483 | 1.3841 / 1.9677 | 1.3897 / 1.9802 | 93/93 |
| `ouniq -c` | `uniq` | 2.8495 / 4.7526 | 2.8536 / 4.7666 | 2.8666 / 4.7553 | 93/93 |
| `ouniq -d` | `uniq` | 2.8116 / 4.6747 | 2.8169 / 4.6585 | 2.8120 / 4.6604 | 93/93 |
| `opaste - -` | `paste` | 2.5660 / 4.4619 | 2.5693 / 4.4801 | 2.6008 / 4.4578 | 93/93 |
| `opaste -s -d,` | `paste` | 2.5626 / 4.2563 | 2.5753 / 4.2528 | 2.6577 / 4.2591 | 93/93 |
| `otr a-z A-Z` | `tr` | 1.5667 / 1.9880 | 1.5826 / 1.9969 | 1.5786 / 2.0099 | 92/93 |
| `otr -d 0-9` | `tr` | 1.5714 / 1.9915 | 1.5698 / 1.9971 | 1.5843 / 2.0325 | 92/93 |

Oil led on 42 of 42 wall medians and 42 of 42 CPU medians. It finished sooner
in 1,295 of 1,302 paired rounds in [run 1](results/history/streams-language-1.json),
[run 2](results/history/streams-language-2.json) and [run 3](results/streams.json).
The writer and reader shared a logical CPU. See the [delivery experiment](optimization.md#input-delivery)
for the impact of putting the writer on another CPU or supplying a file.

## Earlier runs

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
