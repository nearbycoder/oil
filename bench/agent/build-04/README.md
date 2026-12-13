# Building a small project with obuild 0.4

See the [per-edit results](results.md) and [raw recording](local.json).
This isolates changes in [obuild](../../../bootstrap/tools/obuild/) on
one Linux x64 compiler. It does not measure the speed of the 0.4 language
changes or establish a portable performance bound.

## Local results

On the small project, a fresh ordered build went from a median 43.328
to 25.569 ms. Starting a session and building its first locked parent
went from 38.011 to 23.477 ms. Both improved in all 24 pairs. Most
of the startup difference happened before the ready reply. First
parent time alone improved in 12 pairs. The link and archive replacement
intervals both include zero change.

For 11 valid edits the live locked build went from 0.679 to 0.588 ms
with a median paired reduction of 15.7%. It was faster than the old
session in 227 of 264 pairs. A direct ordered build took 0.531 ms
and skipped lock verification. The new session beat that build in
90 of 264 pairs. Dependency changes and deletions still cost over
1 ms at the median. Rollback's P95 rose from 1.408 to 1.709 ms.
Capturing and hashing a snapshot with the same packager also rose
from 0.374 to 0.393 ms, with a wide interval.

Both sessions reused 4,084 functions on the large body edit. Its
independent medians rose from 4.107 to 4.199 ms. Paired change was
−1.6% with an interval from −6.6% to +2.0%. Both were faster than
the direct build at 9.544 ms by median.

The one-shot high-water mark fell from 22.984 to 18.535 MiB. After
the first parent the launcher fell from 23.057 to 18.977 MiB, and
the worker grew from 0.555 to 0.559 MiB. After the large edit the
worker grew from 2.973 to 3.023 MiB.

This was one run on CPU 20 of a shared AMD Ryzen AI Max+ 395 with
Linux 7.2.10-1-cachyos, Btrfs and Python 3.14.8. The sampled one-minute
load ranged from 70.49 to 96.05. ARM64 runs check correctness only.

## Changes under test

The launcher parses its small option set without loading Python's help
formatter, avoids filesystem path objects on the request path and imports
recursive temporary directory support only when unpacking files. It can
share a staging directory between an image and its map. It hashes an old
archive through a view and writes a new archive in parts to avoid whole
archive copies.

A private pipe carries frames of up to 4,096 bytes including their headers.
Larger frames still use a sealed memory file. The worker can receive a new
ordered list of paths in either form and check their bounds before use.
Changing dependencies still requires a verified order and cold build.
Usually the same compiler process can handle it. Packed paths also allow
batching the path and function tables in a source map. On a resident hit
the worker restores pristine builtin metadata and rebuilds the name index.
It still reloads the sealed parent, resolves imports, checks eligible
bodies and writes complete, fresh output files.

## Inputs and comparison

[run.py](run.py) extracts the compiler, seed, opack, composer and original
obuild from `6e6d045141b87f1b72b0916e65396f159c8bb750`. It verifies the
365,829-byte x64 seed against that revision's SHA-256 manifest and
requires both compiler rebuilds to match it byte for byte. The SHA-256 is
`3c45b8a170fbe73586cb9d4ca3149a0aac1709f2f6a37ccdfc812a511fc0ec58`.
The collector pins the new obuild sources by Git object ID. Both offline
compilers must be identical. The two launchers and worker binaries differ.
The recording contains the exact tool and source hashes.

The [frozen BUILD-1 inputs](../edit-oracle/) cover all 16 transitions on
the nine-file, 19-function project and one body edit on the 4,121-function
project. The [earlier small project comparison](../small-edits/) used
different safety flags and an older compiler. Every build here targets
`linux-x64` with `--checked` and a fresh map. Direct uses
`oil build --checked --map NEW FILES -o NEW --target linux-x64`.
One-shot builds add `--cache-dir DIR` and use ordered files or
`--snapshot FILE`. Sessions use
`obuild serve --opack PATH --checked --target linux-x64` and live
`project` and `lockSha256` requests.

Every successful build must match the direct compiler's executable and
map byte for byte. The collector runs each program and compares its
stdout to the frozen result. A rejected edit must return the exact
status and diagnostic and leave both output paths absent. Both sessions
must agree on body, token and order reuse. The collector checks the offered
parent after a failed edit and checks rollback against the original key.
It records the expected project suite exit from the fixture. Application
builds alone are timed. The [component verifier](../../../bootstrap/tools/obuild/verify.sh)
separately runs generated project suites, including the deliberate assertion
failure. It also checks stale input, interrupted and competing publication,
both frame transports, and changed dependency order under ordinary,
strict and checked builds on native and emulated Linux.

## Measurement boundaries

Each round starts two fresh sessions. The starting side alternates. Ready
covers process creation through reading and decoding the ready line.
First parent includes loading and hashing the client's lock, both levels
of verification, worker creation, transport, compilation, publication,
cleanup and reply decoding. The combined startup number adds those two
intervals within a trial. Installation of the tools, fixture creation,
output comparisons and program execution are outside the timers.

For each live transition both workers first build the cold base again.
Rollback also submits the compiler rejection before restoring the base.
The timed first edits and the direct build run adjacently. The live
columns include client lock preparation. The direct process reads the
ordered files without checking a lock. An already running session
therefore has different costs and guarantees from a direct build.

The one-shot ordered build creates a cache, and the edit starts a new
launcher process using that cache. A separate locked build measures
`opack snapshot-locked . --manifest-digest` and hashing the resulting
stream, then the one-shot build from that stream. A separate reverse
edit instruments the launcher's two exclusive links and the final
archive replacement. Those microsecond measurements cover the calls
themselves. The normal elapsed times already include staging and
publication and never run the instrumentation.

Linux `VmHWM` is sampled after replies for the launcher and native
worker independently. A worker can restart during a round, so each
sample describes the live process through that point. The one-shot
memory control uses a separate ordered build and Linux `wait4` from a
small Python process to avoid inheriting the collector's large resident
set across the fork. It reports the maximum for one process, including
any larger waited-for descendant. These are sampled high-water marks
in MiB. They exclude storage outside the processes' resident sets.
Independent peaks are never summed.

Two retained warmups precede 24 measured rounds. Seed 401 shuffles
the 17 jobs each round. Each job receives all six launch orders four
times. Valid pools the 11 small edits through `test-move`. Rejected
pools the three compiler failures. The build with an intentionally
failing test and rollback are separate. The columns use independent
medians. Paired change takes the median of the per-trial percentage
changes relative to the earlier obuild. Brackets give descriptive 95%
intervals by [inverting the sign test](../regression/compare.py). They
do not account for correlation between trials, machine load or multiple
comparisons. P95 uses nearest rank. All measured pairs are retained.

## Reproduce

Use Linux x64 with Python 3.11+, Bash, tar, taskset, Git history for
the baseline and candidate sources, executable scratch space, Linux
`/proc` and sealable executable memory files. From the checkout root
the verifier rebuilds both tools, checks each transition once, validates
the recording and launch schedule, recomputes the tables and compares
them to the saved results. A new recording can use any one available CPU.

```bash
set -eu
bench/agent/build-04/verify.sh
work=$(mktemp -d "$PWD/.build-04.XXXXXXXX")
TMPDIR="$work" taskset -c 20 python3 -B -m bench.agent.build-04.run --collect "$work/local.json"
python3 -B -m bench.agent.build-04.run --verify "$work/local.json"
```
