# First edits in a resident Oil compiler

On the [frozen BUILD-1 graph](../edit-oracle/) with 4,121 functions,
the first valid edit in a live locked project took **3.568 ms** including
preparation, against **8.661 ms** clean. The median within-pair speedup
was **2.470×** [2.446, 2.482]. The ordered-file path also cleared 2×.
A fresh external snapshot cost 3.460 ms in preparation alone.

| Valid edits | Clean | Client prep | First request | Prep + first | Paired speedup and 95% interval | Wins / 396 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Large, live project | 8.661 | 0.035 | 3.533 | 3.568 | 2.470 [2.446, 2.482] | 324 |
| Large, ordered | 8.648 | 0.281 | 3.548 | 3.830 | 2.284 [2.268, 2.300] | 324 |
| Large, snapshot | 8.654 | 3.460 | 3.530 | 7.056 | 1.242 [1.236, 1.248] | 323 |
| Small, live project | 0.458 | 0.026 | 0.685 | 0.713 | 0.652 [0.647, 0.657] | 0 |
| Small, ordered | 0.465 | 0.080 | 0.698 | 0.778 | 0.597 [0.593, 0.602] | 0 |
| Small, snapshot | 0.461 | 0.261 | 0.664 | 0.934 | 0.495 [0.490, 0.501] | 0 |

Times are milliseconds. Each column takes its own median.
[Full tables](results.md) include rejected, transitive, rollback,
repeat and cold requests, per-edit losses, P95 and launch-order
controls. The [recording](local.json) retains every sample, input,
compiler and artifact identity, expected stdout and actual diagnostics.

## Limits and costs

* Adding or deleting a dependency changed the manifest and file list.
  Each of those edits lost all 36 live-project pairs on large. Rebuilding
  the order and compiling cold cost about 5.7 ms more than clean.
  All three forms lost on the small, 19-function graph.
* On the large live project, the first eight transitive edits pooled
  gave 2.422× [2.399, 2.448]. The three rejected changes pooled gave
  1.241× [1.219, 1.261]. A rollback after an actual compiler error
  took 4.667 ms including preparation. The error had closed the native
  child and its resident token table. The launcher retained the sealed
  parent and started a new child.
* Median session startup through the ready message took 32.019 ms.
  A cold parent on the large live project took another 14.366 ms.
  Keep the session open across edits. The first valid request P95 on
  that project was 14.926 ms before client preparation.
* The large body edit reused 58,201 tokens and 4,084 bodies including
  one record constructor. Most functions are scalar. The
  [component verifier](../../../bootstrap/tools/obuild/verify.sh)
  separately exercises layout and constant edits, concrete generic
  records, both typed result arms, the stronger checked mode, failures
  and generated test runners. These timings measure synthetic application
  builds. They do not establish the target for every project, an editor,
  a demo or a workload dominated by record and result operations.

## Measurement boundary

The [collector](run.py) reuses the [previous study's](../build-native03/)
frozen fixtures, clean command, equality checks and paired statistics.
The clean compiler builds the current ordered files without a lock check.
Each pair starts with the actual base in a cold request. Only rollback
also submits a failed predecessor. No pair primes the edited source.
The two comparison arms run adjacently. The client prepares inputs
immediately before sending the first request.

* **Ordered** reads every source and computes its SHA-256. The worker
  independently reads and hashes the sources.
* **Snapshot** runs `opack snapshot-locked . --manifest-digest` to a
  fresh file and hashes it. The worker checks the full stream digest.
* **Project** reads and hashes the current `Oil.lock`. The
  [session](../../../bootstrap/tools/obuild/#live-locked-projects)
  verifies the lock, manifest, imports and every source inside the
  request. It can reuse a verified order. Cold requests and order
  changes invoke a pinned host opack inside that timer.

First includes JSON transport, validation, native compilation, staging,
exclusive publication, cleanup and reply decoding. Repeat and cold reuse
the prepared client inputs. Each still verifies them. Parent, repeat
and cold timings exclude client preparation. Every successful build
must match the clean ELF and map byte for byte and run with the frozen
stdout. Each rejection must match the exit status and exact stderr with
both output paths absent. Tool compilation, fixture generation, output
comparisons and running programs are outside the build timers.

The schedule shuffles all 96 transitions with seed 1203 and reverses
launch order on adjacent rounds. Each round uses a new session. Two
retained warmups precede 36 measured rounds. The valid group includes
the first eleven edits through `test-move`. The deliberate test failure
is separate. Paired ratios divide clean by preparation plus first in
each trial. Intervals invert a two-sided sign test for the median.
No samples were trimmed. Pooled descriptive intervals do not adjust
for dependent rounds, machine load or multiple comparisons.

## Reproduce

Run on Linux x64 with Python 3.11+, Bash, Git history for v0.3.0, GNU
coreutils, tar and executable scratch space. The run used CPU 12 of a
shared Ryzen AI Max+ 395, Python 3.14.8 and Btrfs. Sampled one-minute
loads ranged from 34.87 to 107.78. Replay does not require that CPU.
The collector extracts the compiler, seed, composer and packager from
`v0.3.0` commit `a65b0962eb2ca961985f5a9b1c867e6a75eaea31`, then
extracts the recorded obuild sources from
`2b93580d0860ad00021dc19d7db9ed1ffb36cae0` into the isolated tree. It
checks the [release hash](../../../docs/releases/v0.3.0.md) and size
and requires the rebuilt and self-rebuilt compilers to match that seed.
The recording binds each copied file and built tool by SHA-256.
Application flags are `build --must-use --strict-borrows --map NEW`
with `--target linux-x64` after `-o NEW`.

```bash
set -eu
bench/agent/record-build/verify.sh
work=$(mktemp -d)
python3 -B -m bench.agent.record-build.run --collect "$work/local.json"
python3 -B -m bench.agent.record-build.run --verify "$work/local.json"
python3 -B -m bench.agent.record-build.report "$work/local.json" > "$work/results.md"
```
