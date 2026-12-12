# Compiler and command timings after record updates

On one shared Linux x64 host, median build times fell **28.39–34.06%**
on three applications and **24.70–36.74%** on generated inputs. All five
freestanding commands ran faster on their selected workloads. The
updated `odu` still had a higher median than GNU du and bdu.

The studies compare
[07b14d6](https://github.com/nearbycoder/oil/tree/07b14d6ead15143dac2b9739de4f89408eaf2653)
with [cfef96e](https://github.com/nearbycoder/oil/tree/cfef96e6bdd37c543a23e25c742086e4d684f006).
The changes include immutable record updates, whole-token scanning,
parser and emission changes, and optimizations in five commands.
Each comparison measures the combined effect of the revisions. It cannot
attribute a gain to one change.

Times below are medians in milliseconds. **Saved** is
`100 × (1 − after / before)` using unrounded medians. Paired differences
subtract before from after within each round, then take the median.
Brackets give the [95% sign-test interval](../gaps.py) for that median.

## Application builds

The [application samples](applications.json) contain 31 pairs per row on
Btrfs. The newer compiler finished first in **186 of 186 pairs**.

| Input | Target | Before | After | Saved | Paired difference [95% interval], ms |
|---|---|---:|---:|---:|---:|
| Oil compiler | x64 | 7.674 | 5.060 | 34.06% | −2.623 [−2.677, −2.592] |
| Oil compiler | ARM64 | 7.359 | 4.985 | 32.27% | −2.353 [−2.398, −2.304] |
| ojq | x64 | 18.254 | 12.340 | 32.40% | −5.957 [−5.999, −5.909] |
| ojq | ARM64 | 17.274 | 12.143 | 29.70% | −5.123 [−5.239, −5.008] |
| Crude gallery | x64 | 113.684 | 77.830 | 31.54% | −35.865 [−36.158, −35.547] |
| Crude gallery | ARM64 | 106.658 | 76.374 | 28.39% | −30.234 [−30.521, −29.907] |

Both compilers built identical sources for each target. Oil sources came
from cfef96e, including the 242,041-byte compiler and 15-file ojq. The
[application runner](../compile-apps/run.py) assembled the 189-file gallery
from [Crude 8675dda](https://github.com/nearbycoder/crude/tree/8675dda365e4e938fcdbba0887f872546142d05a)
and the updated Oil libraries. Every build had to match the reference image
byte for byte and pass the ELF architecture check. The compiler images also
matched the updated seeds and the x64 gallery matched Crude's native build
script. See the [application methodology](../compile-apps/#what-was-timed).

## Generated builds and declaration order

The [compiler samples](compiler.json) contain 61 pairs per row on tmpfs.
Each [generated program](../language/workloads.py) has a callees-first
control and a callers-first variant (`-forward`). Arrows show before → after.
The newer compiler finished first in **975 of 976 pairs**. In the first
recorded callers-first ARM64 repeated-files pair it took 7.631 ms against
5.332 ms. All 16 paired build-time intervals were below zero.

| Program | Target | Callees first | Saved | Callers first | Saved | Change in order penalty [95% interval], ms |
|---|---|---:|---:|---:|---:|---:|
| Many functions | x64 | 6.472 → 4.094 | 36.74% | 7.065 → 4.640 | 34.32% | −0.055 [−0.091, −0.017] |
| Many functions | ARM64 | 6.366 → 4.214 | 33.81% | 6.958 → 4.746 | 31.79% | −0.046 [−0.104, −0.017] |
| Fanout | x64 | 6.040 → 4.329 | 28.33% | 6.385 → 4.709 | 26.24% | +0.023 [−0.007, +0.068] |
| Fanout | ARM64 | 5.875 → 4.344 | 26.06% | 6.255 → 4.710 | 24.70% | −0.011 [−0.038, +0.016] |
| Deep chain | x64 | 5.241 → 3.665 | 30.07% | 5.538 → 4.002 | 27.73% | +0.033 [+0.010, +0.053] |
| Deep chain | ARM64 | 5.142 → 3.711 | 27.83% | 5.415 → 4.031 | 25.56% | +0.031 [+0.008, +0.067] |
| Repeated files | x64 | 5.266 → 3.724 | 29.28% | 5.470 → 3.967 | 27.47% | +0.035 [+0.015, +0.048] |
| Repeated files | ARM64 | 5.070 → 3.701 | 27.00% | 5.274 → 3.927 | 25.53% | +0.004 [−0.012, +0.046] |

The [runner](../sprint01/run.py) computes each revision's order penalty
as callers-first time minus control time in the same round. The final
column reports the change in that penalty (`order_effect`). The extra
cost shrank for many functions. It grew slightly on both deep chains
and on x64 repeated files, even as absolute build times fell. The other
three intervals include zero. See the [declaration order method](../sprint01/#declaration-order).

All builds for a given source order and target produced identical bytes
across revisions. Outside the timer the runner executed each distinct
job's first image, checking architecture, status, stdout and stderr.
ARM64 output ran under QEMU. All compiler processes ran on x64. These
two build studies measure compilation only.

## Freestanding commands

The [command samples](commands.json) contain 31 rounds per task on tmpfs.
Each revision's compiler built its own command sources. Updated Oil
finished first in **155 of 155 before/after pairs**. Each task targets a
changed code path, so these numbers cover only the specified workloads.

| Workload | Before | After | Saved | Paired difference [95% interval], ms | Native median | Blood median |
|---|---:|---:|---:|---:|---:|---:|
| ofd, `-g '*.rs'` | 24.676 | 3.561 | 85.57% | −21.181 [−21.460, −20.709] | fd 9.463 | — |
| ogrep, `-Eutf-8 -Fc needle` | 69.172 | 1.361 | 98.03% | −67.817 [−67.943, −67.645] | rg 2.192 | — |
| oawk, whitespace column 3 sum | 30.525 | 3.062 | 89.97% | −27.479 [−27.605, −27.367] | GNU awk 14.474 | bawk 3.430 |
| ojq, `.ok` | 192.722 | 3.414 | 98.23% | −189.293 [−190.323, −186.880] | jq 63.801 | — |
| odu, `-skl --exclude='*.r?'` | 16.170 | 9.854 | 39.06% | −6.872 [−7.295, −5.583] | GNU du 8.491 | bdu 8.875 |

The updated commands beat their native references in all 31 rounds on
the first four tasks. oawk beat bawk in 30 rounds. **odu lost on median
time** by 16.05% to GNU du and 11.03% to bdu. It finished sooner in 11
and 14 rounds respectively. The within-round intervals for odu minus each
reference spanned zero, at [−0.216, +2.537] ms and [−0.756, +2.588] ms.
Only bawk and bdu were installed among the pinned Blood tools. Dashes mean
no comparison. All five Oil executables grew, by 482 to 2,080 bytes.

The two filesystem jobs shared 16,384 regular files of 4 KiB each.
The other jobs read 150,000 records apiece. The [command runner](../agent/commands/run.py)
checked status, empty stderr and expected stdout after every invocation.
Only ofd allowed output reordering, preserving every complete path record.
The [workload definitions](../agent/commands/#matched-workloads) describe
the oracles and exact arguments. Timed stdout went through a pipe, so
these medians are separate from the [general CLI series](../README.md).

## Conditions and reproduction

All three studies used logical CPU 8 on a shared AMD Ryzen AI Max+ 395
Linux x64 host, Python 3.14.8 and two discarded warmup rounds. Seed 73547
shuffled workloads and which Oil revision ran first within each adjacent
pair. Native and Blood commands ran separately within the same round.
The wall clock includes fresh process startup, I/O and exit. Image checks
and output comparisons run outside it. All measured samples remain in the
reports. Warm caches, scheduling and other host activity affect timings.
Intervals assume independent rounds with a common median and apply per
comparison without adjustment for multiple comparisons.

From the repository root, check the saved build samples without timing
anything. The [regression checker](../agent/regression/) recomputes paired
percentage changes, which can differ from the savings between medians above.

```sh
python3 -B -m bench.agent.regression.compare --margin 0 \
  bench/updates/compiler.json bench/updates/applications.json
```

For fresh runs use a checkout containing these runners, the trusted local
Git commits, Linux x64, Python 3.12+, Bash, GNU coreutils and
`qemu-aarch64` on PATH or set `QEMU_AARCH64`. The example assumes a sibling
Crude repository containing 8675dda, an executable tmpfs for `mktemp` and
a Btrfs checkout for the application scratch directory. Install fd,
ripgrep, GNU awk and jq. Include the [pinned bawk and bdu](../agent/commands/#reproduce)
on PATH to repeat the two Blood comparisons. Choose a free logical CPU
and run the studies sequentially.

```sh
set -eu
core=8
d=$(mktemp -d)
git show 07b14d6:bootstrap/seeds/oil-linux-x64 > "$d/before"
git show cfef96e:bootstrap/seeds/oil-linux-x64 > "$d/after"
chmod +x "$d/before" "$d/after"
TMPDIR="$d" python3 -B -m bench.sprint01.run compiler \
  "$d/before" "$d/after" --core "$core" --runs 61 > "$d/compiler.json"
python3 -B -m bench.compile-apps.run ../crude --core "$core" --updates \
  > "$d/applications.json"
TMPDIR="$d" python3 -B -m bench.agent.commands.run \
  --before 07b14d6 --after cfef96e --core "$core" --runs 31 > "$d/commands.json"
printf 'Reports saved in %s\n' "$d"
```

## Follow-up on odu exclusion filtering

The [follow-up samples](command-followup.json) compare cfef96e with
[ea3d089](https://github.com/nearbycoder/oil/tree/ea3d089a172ac986c498b31bb129bc74c1742d58).
The newer [odu walker](../../bootstrap/tools/odu/#walking-the-filesystem)
can reject names matching `*.r?` before fetching their metadata. On the
same 16,384-file tmpfs fixture, **odu's median fell 16.05%** and the new
binary won 25 of 31 pairs. The compiler and all five command executables
changed between these revisions, so this measures the combined update.

| Command | cfef96e (ms) | ea3d089 (ms) | Median time change | Faster pairs | Paired difference [95% interval], ms |
|---|---:|---:|---:|---:|---:|
| odu | 7.877 | 6.613 | −16.05% | 25/31 | −1.831 [−3.622, −0.472] |
| ofd | 2.170 | 2.473 | +13.97% | 13/31 | +0.300 [−0.311, +0.811] |
| ogrep | 1.211 | 1.048 | −13.47% | 17/31 | −0.213 [−0.283, +0.073] |
| oawk | 2.886 | 2.926 | +1.38% | 16/31 | −0.053 [−0.126, +0.143] |
| ojq | 3.310 | 3.344 | +1.03% | 14/31 | +0.051 [−0.136, +0.163] |

Positive changes mean slower runs. The other four workloads serve as
controls. Median times rose for ofd, oawk and ojq, and fell for ogrep.
All four paired intervals include zero, leaving the direction uncertain.
The same cfef96e odu binary took 9.854 ms in the earlier study and
7.877 ms here. Compare revisions within each run to limit the impact of
changing host conditions.

The new odu median was 0.57% slower than GNU du (6.575 ms) and 6.94%
faster than bdu (7.105 ms). It beat them in 19 and 20 rounds respectively.
Both within-round intervals for odu minus the peer still include zero,
at [−1.971, +0.733] ms and [−3.428, +0.256] ms.

The [same runner](../agent/commands/) used logical CPU 8, two warmups
and the same input hashes, output hashes and shuffled schedule. To repeat
with the same reference commands and tmpfs setup, run from the repository
root with the pinned bawk and bdu on PATH.

```sh
python3 -B -m bench.agent.commands.run \
  --before cfef96e --after ea3d089 --core 8 --runs 31 > command-followup.json
```

## All five command peers at 8d822e8

[Raw rounds](commands-8d822e8.json) compare `ea3d089` and `8d822e8` with
the five native commands and all five pinned Blood executables on the
[original inputs](../agent/commands/#matched-workloads). The runner checked
output and status before and during timing. Each of the ten paired 95%
intervals for Oil minus its peer fell below zero. **All five intervals
against the earlier Oil build included zero.** The data establish no
speedup between these two Oil versions.

Each time is the median wall time in milliseconds. The last two columns
count rounds with a smaller time for the newer Oil command.

| Workload | ea3d089 | 8d822e8 | Blood | Native | vs Blood | vs native |
|---|---:|---:|---:|---:|---:|---:|
| ofd glob | 3.653 | 3.642 | bfd 5.068 | fd 9.227 | 51/61 | 61/61 |
| ogrep fixed count | 1.010 | 1.068 | bgrep 1.401 | rg 2.028 | 49/61 | 61/61 |
| oawk column sum | 3.111 | 3.107 | bawk 3.525 | GNU awk 14.602 | 60/61 | 61/61 |
| ojq projection | 3.439 | 3.433 | bjq 5.834 | jq 64.492 | 61/61 | 61/61 |
| odu exclusion | 9.385 | 9.458 | bdu 10.763 | GNU du 10.398 | 51/61 | 51/61 |

These are five narrowly defined tasks on logical CPU 9 of a shared Ryzen
AI Max+ 395 Linux x64 system with tmpfs. The runner discarded two warmup
rounds. Results vary across workloads and host conditions. In separate
runs [jq won every ordering pair](ojq-followup/) and both GNU awk and
bawk were faster on [interpreted filters](oawk-followup/).

Replay the archived medians, wins, and paired intervals offline with
`python3 -IB bench/updates/check-peers.py`. For a new run, supply a
directory of [pinned binaries](../blood-linux-x86_64.json), an executable
tmpfs and an available CPU. The checker validates known builds and the
saved archives against pinned hashes. New revisions receive structural
checks until their builds are independently verified.

```sh
python3 -B -m bench.agent.commands.run --before ea3d089 --after 8d822e8 \
  --blood-dir "$BLOOD_DIR" --core 9 --runs 61 > peers.json
python3 -IB bench/updates/check-peers.py peers.json
```
