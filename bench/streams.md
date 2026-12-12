# Seven Oil commands on Linux pipes

[Interactive results](https://nearbycoder.github.io/oil/?suite=streams#benchmarks)
compare the [Oil programs at 37f42ec](https://github.com/nearbycoder/oil/tree/37f42ecbf1193598c1c53f3f8ec2e7fcc92429d0/bootstrap/tools)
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
| `owc -l` | `wc` | **2.5513 / 2.5307** | **2.4754 / 2.4107** | **2.5024 / 2.4568** | 37/93 |
| `owc -c` | `wc` | 2.5185 / 2.5994 | 2.4516 / 2.4760 | **2.4784 / 2.4500** | 46/93 |
| `ohead -n 10000` | `head` | 0.4271 / 0.6828 | 0.4120 / 0.6735 | 0.4056 / 0.6836 | 91/93 |
| `ohead -c 1048576` | `head` | 1.0075 / 1.1585 | 0.9777 / 1.1073 | 0.9697 / 1.1142 | 90/93 |
| `otail -n 1000` | `tail` | 2.4831 / 2.9116 | 2.3980 / 2.7473 | 2.4065 / 2.7056 | 82/93 |
| `otail -c 65536` | `tail` | 2.5195 / 2.6991 | 2.4688 / 2.6351 | 2.4556 / 2.5933 | 79/93 |
| `ocut -d, -f2` | `cut` | 2.2796 / 2.6892 | 2.2629 / 2.6196 | 2.2526 / 2.6444 | 90/93 |
| `ocut -b 1-8` | `cut` | **2.5221 / 2.3472** | 2.2521 / 2.2646 | **2.2447 / 2.2371** | 39/93 |
| `ouniq -c` | `uniq` | 3.6015 / 5.5410 | 3.5865 / 5.4938 | 3.5488 / 5.4377 | 93/93 |
| `ouniq -d` | `uniq` | 3.4588 / 5.4704 | 3.3921 / 5.2423 | 3.3812 / 5.2996 | 91/93 |
| `opaste - -` | `paste` | 3.0630 / 5.1906 | 3.0329 / 5.1303 | 3.1003 / 5.1045 | 91/93 |
| `opaste -s -d,` | `paste` | 2.8832 / 4.9275 | 2.8062 / 4.8268 | 2.8293 / 4.8850 | 89/93 |
| `otr a-z A-Z` | `tr` | 2.2256 / 2.3503 | 2.1908 / 2.3227 | 2.1883 / 2.3132 | 80/93 |
| `otr -d 0-9` | `tr` | 2.3630 / 2.3932 | 2.2735 / 2.3363 | 2.2920 / 2.3245 | 62/93 |

Oil led on 36 of 42 task medians and finished sooner in 1,060 of 1,302
paired rounds. GNU wc led all three line counts and one byte count. GNU
cut led two byte selections. The paired 95% intervals computed with
[paired_wall](gaps.py) include zero in all six wc comparisons and two of
three byte selections. GNU tr used less CPU for deleting digits in every
run. Each sample remains available in [run 1](results/history/streams-1.json),
[run 2](results/history/streams-2.json) and [run 3](results/streams.json).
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
