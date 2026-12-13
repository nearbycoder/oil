# First edits in an obuild session

**Ordered files beat a clean build on the large graph.** Including the
client's full read and SHA-256 pass, the first valid edit took 6.392 ms
by median against 7.978 ms clean. The paired median saving was 1.623 ms
[1.595, 1.645] or 1.252× [1.247, 1.257]. This falls short of the
[2× target](../../../docs/oil-0.3.md#4-make-the-first-edit-fast).
An already captured locked snapshot also won, but creating a fresh
verified snapshot every time cost more than the saving.

| Valid edits | Clean | Client prep | First request | Prep + first | Paired difference including prep, 95% interval | Wins / 396 |
|---|---:|---:|---:|---:|---:|---:|
| Large, ordered | 7.978 | 0.276 | 6.127 | 6.392 | −1.623 [−1.645, −1.595] | 317 |
| Large, locked | 7.990 | 3.372 | 6.088 | 9.470 | +1.447 [+1.422, +1.474] | 5 |
| Small, ordered | 0.426 | 0.076 | 0.769 | 0.844 | +0.423 [+0.420, +0.426] | 4 |
| Small, locked | 0.424 | 0.243 | 0.736 | 0.979 | +0.559 [+0.554, +0.563] | 2 |

All times are milliseconds. Each column takes its own median. The
[per-edit tables](results.md) include the full set of regressions,
rejections, rollback, cold builds, repeats, reuse counts, P95 and
launch-order controls. The [recording](local.json) contains raw
nanoseconds, compiler and input identities, outputs and summaries.

## Where the time went

* The [session](../../../bootstrap/tools/obuild/#editing-sessions)
  starts Python once. Startup through the ready message took 29.524 ms
  by median. A cold parent on the large graph took another 10.013 ms
  for ordered files or 9.917 ms for an existing locked stream. These
  costs are recorded separately. Start a session when building the parent
  and keep it open across edits. A new session per edit loses the gain.
* The eight transitive edits on large saved 1.618 ms [1.573, 1.655]
  including ordered input preparation. Changing the private charge
  helper moved subsequent functions. Rebinding calls preserved 4,083
  bodies and won all 36 pairs. Adding or deleting a dependency changed
  the file list, reused zero and lost around 2.3 ms for each edit.
* On the large graph the ordered session lost 0.805 ms [0.777, 0.833]
  including preparation across 108 compiler rejections. It won all
  36 late effect failures and lost all 72 early signature and layout
  failures. Rollback followed an actual failed compile and saved 1.696 ms
  [1.632, 1.722]. The deliberate failing test built successfully and
  stays in its own group.
* With a locked stream already prepared, the large session won 322/396
  and saved 1.947 ms [1.926, 1.964]. A bare direct compiler does no lock
  verification. Keep using `snapshot-locked` when a project requires it.
  Supplying ordered file digests alone does not validate a project lock.

## Measurement boundary

The [collector](run.py) replays both [frozen BUILD-1 graphs](../edit-oracle/).
The small parent has 19 functions in nine packages. The large one has
4,121 functions in 23 packages. The valid group comprises the first 11
edits through `test-move`. Transitive pools the first eight through
`layout`. Each trial creates fresh destinations and builds the actual
base with `cold: true`. For rollback it also issues `failed` before the
pair. The failed request and the parent build have separate timers.
No trial primes the worker with the edited source.

Clean invokes the native compiler in the project with the ordered
relative paths. First sends the edit to the running launcher, including
JSON encoding, transport, worker validation, a fresh native Oil process,
staging, publication, cleanup and reply decoding. Repeat resubmits the
edit against the parent left by first. Cold submits the edit with parent
lookup disabled. The client prepares the first edit immediately before
the request. Repeat and cold reuse the same client input. All three
requests independently verify the supplied digests.

* **Ordered** preparation reads every file and computes each SHA-256.
  The worker independently opens and hashes each source before compiling
  the verified bytes. The ordered path list is provided to both arms.
* **Locked** preparation runs `opack snapshot-locked . --manifest-digest`
  to a fresh file and hashes the full stream. The worker verifies that
  digest again. Preflight checks the complete stream against the exact
  ordered file bytes and compares the lock hash with the frozen corpus.

Every timed build and warmup must match the clean exit status and exact
stderr. Success requires byte-identical ELF and map, a successful run
and the frozen stdout. Rejections must leave both output paths absent.
The next request must see the expected parent key. The separate
[component verifier](../../../bootstrap/tools/obuild/verify.sh) exercises
the generated test suites, including the deliberate assertion failure,
source or snapshot digest mismatch, malformed requests, private visibility,
strict safety failures and cross-target linking. The recording's
`testExit` is the frozen suite expectation. The timers cover application
builds only. Program execution, output comparisons, fixture generation
and initial tool compilation are outside the timers.

The [schedule](run.py) uses seed 1203 and shuffles all 64 input form,
graph and edit combinations each round. Adjacent rounds reverse the
order of clean and first per case. After two retained warmups there are
36 measured rounds, 18 pairs per launch order per case. Every round
starts a new worker. The six columns in `samplesNs` follow `columns`.
Rollback appends the failed predecessor's duration. The reported
`withPreparation` statistics sum preparation and first within a trial.
Differences subtract clean. Ratios divide clean by the session time.
Brackets invert the [two-sided sign test](../regression/compare.py)
for paired medians. P95 uses nearest rank.

These descriptive intervals pool equally represented edits. They do
not adjust for correlated rounds, multiple comparisons or machine load.
This run used logical CPU 12 on a shared AMD Ryzen AI Max+ 395 Linux x64
host with Btrfs and Python 3.14.8. Sampled one-minute loads ranged from
10.95 to 100.56. The longest retained phase was a 1,373 ms cold parent.
There is no trimming. The large ordered valid request P95 was 18.974 ms.
This measures builds on synthetic graphs, with no editor or demo timing.

## Reproduce

The measured checkout was `874e541521531b9d1a89355324af4b69f3bd8965`.
The driver and both compositions use the checkout's Linux compiler.
Applications use `build --must-use --strict-borrows --map NEW` with
`--target linux-x64` after `-o NEW`. The collector checks the size and
SHA-256 of the [v0.2.0 seed](../../../docs/releases/v0.2.0.md) from Git,
then requires the rebuilt and self-rebuilt compiler to match the checkout
seed byte for byte. The compiler SHA-256 was
`7356f82917f80e5399250485f92b321b6a1e03b596ce63f385518925736c635d`.
The recording also pins the worker, launcher, packager and fixture hashes.

Use the repository root on Linux x64 with Python 3.11+, Bash, GNU
coreutils, tar, Git history for both the measured commit and v0.2.0,
and executable scratch space. Replay of the recording extracts the pinned
tool sources from Git. Fresh collection uses the current checkout.
Replay rebuilds the tools and all 64 transitions, checks the retained evidence,
recomputes the summaries and compares the generated tables. Only
collection requires affinity to CPU 12.

```bash
set -eu
dir=bench/agent/build-native03
module=bench.agent.build-native03
"$dir/verify.sh"
work=$(mktemp -d)
python3 -B -m "$module.run" --collect "$work/local.json"
python3 -B -m "$module.run" --verify "$work/local.json"
python3 -B -m "$module.report" "$work/local.json" > "$work/results.md"
```
