# First edits in a small locked project

On the [BUILD-1](../edit-oracle/) project with nine files and 19 functions,
median time for a valid first edit fell from **0.690 to 0.507 ms**.
The median paired change was **−24.6%** across 132 trials. A fresh
compiler with ordered files and no lock verification still took less time
in 129 trials, with a median of 0.437 ms.

The [obuild session](../../../bootstrap/tools/obuild/) previously created
and removed three symlinks and an empty `done` file on each warm build. It now
passes stable descriptor paths to the worker, replaces the descriptors
per request and closes the last output by reopening `/dev/null`. It also
skips resolving both output paths when the final names differ. On a
resident hit the worker can copy the unchanged builtin instruction
templates while rebuilding all type and name tables. The timings cover
these changes together.

## Limits and regressions

* The updated worker won 129 of 132 valid pairs. Measured round 10
  regressed on deleting a dependency (1.129 to 1.316 ms) and adding
  one (1.162 to 1.175 ms). Round 5 regressed on a record layout edit
  (0.702 to 0.727 ms). No edit had a slower median than before.
* Both dependency edits still need a new order and compiler process.
  Their updated medians exceeded 1.1 ms. Rolling back after a rejected
  compilation took 0.753 ms. The child had exited, so the replacement
  had to emit builtin instructions again.
* This is a short, shared-host measurement of one synthetic application.
  The [per-edit table](results.md) retains all 16 transitions, including
  three compiler rejections and a deliberate test failure. It measures
  application builds only. The [recording](local.json) includes all
  samples, lock and snapshot hashes, tool identities, reuse counters,
  checked outputs and diagnostics.

## Method

The [collector](run.py) extracts the development compiler, seed, packager
and original obuild from `2b93580d0860ad00021dc19d7db9ed1ffb36cae0`.
It checks that revision's Linux x64 seed against the pinned SHA-256
and matches the compiler rebuild byte for byte. The updated obuild
sources come from `6e6d045141b87f1b72b0916e65396f159c8bb750`.
All arms target `linux-x64` with
`--must-use --strict-borrows` and a fresh map. Each direct invocation
uses `build --must-use --strict-borrows --map NEW FILES -o NEW --target linux-x64`.
The sessions use `serve --opack PATH --must-use --strict-borrows --target linux-x64`
with live project requests.

Each round launches both sessions. For each transition both receive
a cold base first. Rollback also submits the rejected edit. Then the
three timed builds run adjacently. Each session time includes reading
and hashing the client's lock, JSON transport, lock and source validation,
compilation, exclusive publication, cleanup and reply decoding. The
direct compiler starts a new process inside the timer. Base preparation,
session startup, comparisons and program execution are outside the timers.

For each success, all ELF and map bytes must match the clean compiler
and all programs must print the frozen stdout. For each rejection, the
status and stderr must match exactly and both outputs must be absent.
The two workers must agree on reuse counts and parent eligibility.
Two retained warmups precede twelve measured rounds. A fixed shuffle
(seed 310) varies edit order. Each edit gets each of the six launch
orders twice. Valid edits span `body` through `test-move`. Columns use
independent medians. Paired change is the median percentage change from
the earlier worker, including both clients' preparation. No trials were
trimmed.

## Reproduce

Run from the checkout root on Linux x64 with Python 3.11+, both Git
commits above, Bash, tar and executable scratch space. The recording used Python 3.14.8,
Btrfs and CPU 15 of a shared Ryzen AI Max+ 395. The sampled one-minute
load ranged from 37.39 to 40.39. Replay rebuilds the tools, checks all
16 transitions once and recomputes the table from the recorded timings.
A new measurement can use a different available CPU. Both collection
and verification use those exact revisions. For the 0.4 launcher and
worker, see the [next comparison](../build-04/).

```bash
set -eu
bench/agent/small-edits/verify.sh
work=$(mktemp -d "$PWD/.small-edits.XXXXXXXX")
TMPDIR="$work" taskset -c 15 python3 -B -m bench.agent.small-edits.run --collect "$work/local.json"
python3 -B -m bench.agent.small-edits.run --verify "$work/local.json"
```
