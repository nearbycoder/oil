# First builds and editor diagnostics after a project edit

**The public cached build missed the 2× target.** On the large graph a
first valid edit took 62.26 ms by median, compared with 10.38 ms clean.
Clean won every valid pair on both graphs under the strict Linux x64
configuration below. The [per-edit tables](results.md) include every
regression, rejection, failed test, rollback and stale-cache control.

| Graph | Valid pairs | Clean median | First median | Paired first − clean, 95% interval | Paired clean / first, 95% interval |
|---|---:|---:|---:|---:|---:|
| Small | 396 | 0.72 ms | 46.43 ms | +45.04 [43.86, 46.24] ms | 0.0149× [0.0147, 0.0153] |
| Large | 396 | 10.38 ms | 62.26 ms | +51.36 [50.12, 52.34] ms | 0.167× [0.165, 0.171] |

**Editor P95 met the 50 ms target** on both graphs. Across 1,200 changes
per graph, P95 was 2.26 ms on small and 37.23 ms on large. Each graph had
one response over 50 ms in this group. Changing the schedule's effect
took 83.04 ms on small and moving a test took 712.14 ms on large. Both
remain in the results.

Using the same obuild launcher on both sides, the large graph's first
valid request differed from an empty-cache build by +0.42 ms
[−0.38, +1.11]. The effect change reused 4,096 bodies and saved 2.98 ms
[1.26, 4.75] against that control. The body change reused zero and cost
an additional 3.24 ms [2.42, 4.62]. The eight transitive edits together
cost 1.99 ms [1.35, 2.36] more than an empty-cache build. Even the
effect change took 48.44 ms [45.64, 51.34] longer than direct compilation.
These timings cover the whole launcher and cannot attribute the gap to
any one part of it.

## What ran

[BUILD-4](../../../docs/oil-0.3.md#4-make-the-first-edit-fast) replays the
[frozen BUILD-1 projects](../edit-oracle/) on native Linux x64. The small
base has 9 packages and 19 functions. The large base has 23 packages and
4,121 functions, including 16 independent fare trees. Both are synthetic.
No transit demo or other host is measured here. This shared AMD Ryzen AI
Max+ 395 host used Btrfs and Python 3.14.8. One-minute load averages at
the start of build collection, three block boundaries and the end were
56.35, 41.62, 21.50, 11.88 and 14.32. The longest retained build request
took 509 ms.

* The [collector](builds.py) checks the v0.2.0 seed against the
  [release hash](../../../docs/releases/v0.2.0.md) and size. It compiles
  `bootstrap/oil.oil` at `30b8e76928e721397e0a2051e360228cbec38d50`
  twice and compares both images to the refreshed x64 seed. Only the
  rebuilt compiler occupies the private checkout's seed path. It builds
  [obuild](../../../bootstrap/tools/obuild/), opack and the oproject suite
  planner. Both recordings include the tool hashes and compiler revision.
* Applications and generated test programs use
  `--must-use --strict-borrows --map NEW` and `--target linux-x64`.
  Direct checks use `check --json --all --must-use --strict-borrows`.
  The collector compares each lock and ordered graph to BUILD-1, and
  checks the complete `opack snapshot-locked . --manifest-digest` stream
  against the ordered source bytes. Only inputs, expected behavior and
  test identities come from BUILD-1. Direct builds with the new compiler
  supply the image and map oracles.
* Every timed invocation, including warmups, must agree with preflight
  on exit status, stderr, image and map sizes and SHA-256, and program
  output. Every successful x64 application runs and must exit zero.
  Each cache report and archive digest must match its phase. Outside
  timing, direct and cached builds of the full suite must produce the
  same test runner, map and output. The suite reporter checks both tests,
  their locations and outcomes, including the deliberate assertion
  failure in `bad-test`. Blocked tests retain the frozen locations
  checked against source. They never run.
* A rejection must have the direct diagnostic, no image, no map and an
  unchanged archive. A stale lock must stop opack before compilation.
  Each stale entry also faces `bad-effect` in preflight, which must
  reject and preserve that entry.

## Build times

The [build recording](builds.json) has four phases per trial. Inputs
are fixed before the clock starts. **Clean** runs the direct native
compiler on the ordered relative paths. **Cold** runs the public
`obuild build --snapshot` launcher on the same bytes with an empty cache.
**First** starts with a private copy of the pre-edit archive.
**Repeat** starts with a copy of the archive left by first. The copies
come from checked preflight executions, so the four phases can run in
any order. Every request uses a fresh process and new output paths.

The clock covers launch through process exit and pipe collection.
For obuild this includes Python startup, unpacking, cache validation,
compilation, publication and cleanup. Input generation, common lock
verification, seeding the cache, validation and executing the output are
outside timing. Cold describes the application cache only. The host file
cache stays warm. The first versus cold comparison keeps both launcher
and snapshot handling fixed. It helps separate reuse from the cost of
using the complete launcher.

Each project has 16 independent transitions. All start at `base` except
`rollback`, which restores the original bytes after `failed` leaves the
base archive intact. The **valid** group covers the 11 edits passing the
full suite, including the renamed and moved tests whose identities change.
**Transitive** is the subset changing a body, signature, constant, effect,
dependency, name or layout, or deleting a package. Three compiler rejections,
one failed suite and rollback are reported separately. The four extra
**stale** trials repeat the effect edit with an incompatible archive
from a different compiler identity (an ELF with an appended marker), an
ARM64 cross-build, a build without strict borrows, or a flipped payload
bit. The cross-built ARM64 images are checked against each other and
never run. The healthy effect edit must reuse bodies. All stale first
requests must reuse zero and publish a usable replacement.

The [schedule](run.py) shuffles jobs and keeps clean and first adjacent.
Each of three 12-round blocks includes both orders of that pair in
all six permutations with cold and repeat. The first two warmup rounds
are saved and excluded from the 36 measured rounds. Each edit therefore
has 18 pairs in each launch order. Reported differences and speedups
use the original within-round pairs. The 95% intervals invert the
[two-sided sign test](../regression/compare.py). Group summaries pool
the pairs of their fixed, equally weighted edits. These descriptive
intervals make no adjustment for multiple comparisons, related edits,
serial correlation or other users of the shared host.

## Editor times

The [editor recording](editor.json) uses one persistent
[oprojls](../../../bootstrap/tools/oprojls/) session per graph with both
strict flags. The server comes from
`a1c6d38fc272f218980cb52c56f2917d29bed442` and uses the same compiler
and packager as the builds. The [client](editor.py) negotiates UTF-8 over
framed stdio, opens original documents at version 1 and leaves the locked
tree unchanged.
It sends full-text changes in module order, raising each document version
on every edit and undo. It reverses each edit before starting the next
one. Adding or deleting a package requires a new locked project and
appears only in the build recording.

Each timer starts just before writing a prepared `textDocument/didChange`
frame and ends after decoding the matching URI and version in
`textDocument/publishDiagnostics`, including an empty acknowledgement.
The client checks all reported diagnostics and clears, including those
on other files. After every notification it compares `oil/check` with
the full direct compiler report for that exact overlay. Startup,
initialization, opening documents and these follow-up requests are
outside timing. The client requires a clean shutdown and exit.

After two recorded warmups, 60 shuffled rounds each contribute 19 forward
changes and the rollback of `failed` per graph. The main P95 uses those
1,200 requests, including intermediate states and failures. A multi-file
edit contributes a response for each changed document. All other resets
remain in the recording and have a separate inclusive summary. P95 uses
the nearest rank, with no trimming. The one-minute host load average
was 22.16 at the start of the editor run and 23.20 at the end.

## Reproduce

Use Linux x64 with Python 3.11+, Bash, Git, GNU coreutils and executable
scratch space. The local repository must contain the pinned commits.
Collection pins the process and all children to logical CPU 20. Replay
needs no specific CPU. From the repository root, run

```sh
dir=bench/agent/edit-latency
module=bench.agent.edit-latency
"$dir/verify.sh"
work=$(mktemp -d)
python3 -B -m "$module.run" builds --collect "$work/builds.json"
python3 -B -m "$module.run" editor --collect "$work/editor.json"
python3 -B -m "$module.run" builds --verify "$work/builds.json"
python3 -B -m "$module.run" editor --verify "$work/editor.json"
python3 -B -m "$module.report" "$work" > "$work/results.md"
```

Collection refuses existing output files. Replay rebuilds the tools and
all clean and cached controls, exercises the editor transitions, checks
the sample inventories and digests, and recomputes every summary from
integer nanoseconds. It does not expect new timings to reproduce old
durations. The [tests](test_latency.py) also check schedule balance,
archive ancestry, stale notifications, incomplete traces and the
[generated tables](results.md).
