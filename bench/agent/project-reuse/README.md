# Locked project tests after helper and runner reuse

The updated driver skipped both helper builds on every first cached test
after an edit. It still checked the entire project on **44 of 44** such
requests. Of the 28 accepted requests, all ran their tests and ten reused
their runners. The other 16 stopped at the compiler diagnostic.

The updated cached command took less time than the old cached command
in **179 of 180** comparisons. The updated clean command also took less
time than the updated cached command in **179 of 180** comparisons.
These results concern the first request after an edit. No unchanged
snapshot hits entered the timings.

## What the commands did

This follow-up uses the [project-graph harness](../project-graph/)
and both of its locked projects. Each test runs either the full suite
or `--only test_api`. Each row below gave the same behavior in Diamond
and Protocol. “Reuse” means the driver skipped compiling the runner and
executed the cached image. Every edit changed the snapshot key.

| Edit from the original | Old full | Updated full | API, both versions | Outcome |
|---|---|---|---|---|
| Add unused `spare` in main.oil | Build | Reuse | Reuse | Pass |
| Move the API test down one line | Build | Reuse | Reuse | Pass, new row location |
| Change the private implementation used by the local test | Build | Build | Reuse | Local test fails |
| Widen the API return type | Build | Build | Build | Pass |
| Change the imported constant | Build | Build | Build | Both tests fail |
| Change the API test expectation | Build | Build | Build | API test fails |
| Add a manifest comment | Build | Build | Build | Pass |
| Invalid body, signature, constant or test | Stop | Stop | Stop | Compiler rejects |

The original full suite rebuilt on all 14 accepted edits. The updated
full suite reused 4 of 14 runners. Both versions reused 6 of 14 API
runners. The original driver rebuilt opack and the suite helper on all
44 changed requests, including rejections.

Two controls separate invalidation from visible compiler output. The
imported constant changes left each successful compiler check report
unchanged. All runner images changed, and both tests failed. Widening
the API return type preserved all three reference image hashes. Both
driver versions still built fresh runners. An invalid private body
blocked even the API-only runner, which could otherwise be reused
across a valid edit to that body.

## Timing

[All 12 comparisons](results.md) give clean and cached medians, paired
differences with individual 95% sign intervals, and the separately
observed build and execution counts. For Protocol's full suite after
adding the unused function, the updated cached median was **36.77 ms**
versus 51.13 ms for the old cached command and 34.26 ms for the updated
clean command. The median paired difference was −13.73 ms
[−15.26, −13.12] against old cached and +2.61 ms [+2.07, +3.25]
against updated clean.

The [recording](local.json) includes all 720 measured invocations.
Each of 15 rounds shuffles 12 jobs, the order of the two versions for
each job, and then clean versus changed within each version. Two
warmups precede these rounds. The shuffle uses seed 73547. The runner
pins measurement to logical CPU 12 on shared Linux x64. A job consists of
one project, one test selection and one of three independent edits.

* `outside` adds `fn spare() -> u64 { 17 }` to the entry file.
* `constant` changes an imported constant and produces a failing suite.
* `bad-signature` adds a required API argument, leaving the caller invalid.

Clean omits `--cache-dir`. Changed starts with a private copy of a cache
populated by that version and selection on the original project. No other
edit contributes entries. The clock covers the untraced driver invocation
through exit and output collection. Installing sources and locks, copying
the cache and verifying results fall outside it. The test program runs
even on an image hit. A compilation rejection returns status 2 and a
failing test returns status 1. All statuses, reports, stderr and saved
cache payloads are checked, including during warmups.

Element indices in `samples_ns` pair durations within rounds. Differences
use the [existing sign-test calculation](../../gaps.py), without
multiple-comparison adjustment. The two driver versions also differ in
test discovery and result reporting, including on clean runs. The timing
differences include all those changes. This small study cannot isolate a
single optimization or predict other projects, machines or cache states.

## Correctness and skipped work

The runner imports the [existing generator](../project-graph/projects.py)
and [fixture and image checks](../project-graph/run.py). It adds the
unused function case in memory and updates the expected module hash.
Independent checks cover complete lock bytes and resolved module graphs.
The same seed checks the source order directly and builds independent
reference test images. For these fixtures the full test dependency graph
includes both branches. The standalone full reference removes the
original main and the unused function and appends the generated entry
after both tests. The original full reference replaces main in place.
The API reference uses the original harness's selected declarations.

The separate audit makes 316 untimed test requests, excluding fixture
preparation. Eight prime the original caches. For each of 22 project
edits, both versions and both selections run clean, changed and again
with the same cache. An additional 44 API requests try the old lock and
must name the changed file in the package error. A valid repeat must
hit the snapshot cache and execute the runner. A rejected repeat must
check again without publishing a cache entry.

Full-suite JSON omits runner hits. The untimed audit runs unmodified
drivers with Bash execution tracing on a separate file descriptor.
It checks the ordered helper builds, locked packaging, discovery,
compiler check with every resolved file, runner build, runner launch and
report generation. It stores only command categories. The audit binds
128 cache identities in both directions and checks each saved payload
against the direct seed output, including the cache checksum. Cache keys
include temporary tool paths, so replay checks their equality relationships.
Only the untimed audit observes command execution directly.

## Pinned inputs and offline replay

Both versions use the same Linux x64 seed from
`d55ba3ef1203da1ec5618d94948c2592c1393833`, SHA-256
`807a2592bae0199c4f7f36dd14d910cea247fda14f8f6f22cecbf593dbbbd0cc`.
The runner verifies its manifest and compares the two copies byte for
byte. Fixture inputs and all other tools come from the same revision.
It verifies that the updated `oproject`, `cache.sh` and `suite.oil` match
`85b4cc2ef94a5c9e1cec9f94ef824f2daff3092d`. The older comparison
substitutes only those three files from its parent
`114b828ee65657e2b8b0e0a2a4579a3a617376e3`. Both drivers have separate
tool directories and caches. The recorded hashes cover all three
substituted files.

Use a trusted checkout with those local Git objects, Linux x64, Python
3.11+, Bash, GNU coreutils and an executable temporary filesystem.
The fixture harness cross-compiles reference ARM64 applications but this
study only executes x64 tests. No emulator is required.

```sh
d=bench/agent/project-reuse
python3 -B -m unittest bench.agent.project-reuse.test_reuse
python3 -B -m bench.agent.project-reuse.report "$d/local.json" | diff -u "$d/results.md" -
python3 -B -m bench.agent.project-reuse.run --verify "$d/local.json"
```

The first two commands check the recording offline without executing
Oil. The third extracts the pinned inputs into fresh temporary storage,
repeats the correctness audit and compares the trace categories,
diagnostics, image digests, sample checksum and recomputed statistics.
Only a fresh collection requires CPU 12. Use a new output path.

```sh
work=$(mktemp -d)
python3 -B -m bench.agent.project-reuse.run --collect "$work/fresh.json"
python3 -B -m bench.agent.project-reuse.report "$work/fresh.json"
```
