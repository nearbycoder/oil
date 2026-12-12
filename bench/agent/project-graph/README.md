# Locked Oil projects after a transitive edit

At `9081eeba7209ac5de2ce74989ffc85cea5987fde`, all 132 first requests
after an edit missed the [oproject](../../../bootstrap/tools/oproject/oproject)
snapshot cache. All 132 reverts hit it. **12 of 28 eligible focused runs
reused a runner across a change.** No stale result or diagnostic mismatch
was observed in these cases.

Two edits illustrate why the study checks more than the compiler report.
Both constant changes left the entire successful check report unchanged
but changed **all five** executable images per project. Both signature
changes preserved all five images but invalidated the API runner.

## Invalidation observed

Each row represents a separate edit to the original application. Both
projects gave the same pattern. A runner hit skips a build after a new
whole-project check. The tests still execute.

| Single edit | Snapshot | `--only test_local` runner | `--only test_api` runner | Full suite |
|---|---|---|---|---|
| Private body | Miss | Miss | Hit | Local fails |
| Exported return type | Miss | Hit | Miss | Pass |
| Imported constant | Miss | Miss | Miss | Both fail |
| API test expectation | Miss | Hit | Miss | API fails |
| Comment before API test | Miss | Hit | Hit | Pass, row moves |
| Comment inside exported function | Miss | Hit | Miss | Pass |
| Manifest comment | Miss | Miss | Miss | Pass |
| Invalid body, signature, constant or test | Miss | No lookup | No lookup | Check rejects |

The [cache code](../../../bootstrap/tools/oproject/cache.sh) keys a check,
build, full test or focused test by the **whole ordered snapshot**, including the
manifest digest, paths and original bytes, even for unselected code.
The command, host, target, lock mode, compiler checks, driver scripts,
seed and built packager also participate. Tests additionally bind the
suite helper, entry path, selection and generated source. A hit restores
the successful check and, for builds and full tests, the whole image.
All successful compiler reports here had `reused = 0`. The study found
no package, module or individual function cache at this layer.

With a runnable selection and a cache, [suite.oil](../../../bootstrap/tools/oproject/suite.oil)
can also generate a standalone program. It follows matching declaration
identifiers through signatures and bodies in the shared namespace.
This is conservative and can retain extra declarations. The runner key
binds that **entire generated input**, the ordered selection, entry path,
manifest digest, resolved path list, host, target, lock mode, checks and
tools. Moving the selected test down a line reused the image and reported
the new position. A comment inside a retained body forced a rebuild.
Neither result follows from the file import graph alone. These fixtures
are eligible for this path. Models, split declarations, invalid selected
signatures and other mentions of `main` can use the full runner instead.

## Inputs and outcome checks

[The generator](projects.py) adapts two repository programs. Both have
four packages with an application above two branches sharing one
dependency. Each has a longest path of four `use` edges. All modules
are reachable from the entry. Source lists place importers ahead of
dependencies within packages. A separate Python traversal checks every
path, owner, deduplicated edge, file hash and dependency order against
`opack graph-locked` and compares the complete `oproject lock` bytes.

| Baseline | Modules | Direct import edges | Functions | Compiler source bytes |
|---|---:|---:|---:|---:|
| [Diamond](../../../bootstrap/tests/module-graph/diamond/) | 8 | 12 | 7 | 927 |
| [Protocol](../../../bootstrap/tests/const/protocol/) with generated batches | 21 | 37 | 4,087 | 211,487 |

* Diamond adds an export to `upper` and two tests. Changing the private
  `lower` body makes it return 42 instead of 2. The signature edit
  widens the promised return range of `upper` from `u8[LOW..=HIGH]`
  to `u8`. Changing `LOW` from 2 to 3 changes the printed values from
  `2 42 40` to `3 63 60`.
* Protocol keeps the frame and checksum branches. Sixteen generated
  modules each use the checksum module and sum 128 distinct inputs
  through a balanced call tree. The exported total reaches every tree.
  Halving the private payload changes the first output from 253 to 126.
  The signature edit widens `total` from `u16` to `u64`. Changing
  `WORD` from 4 to 8 changes the last two values from `65527 55290`
  to `65519 6138`.
* Each test-only edit increases the expected API result by one. A false
  test returns status 1 and `E081`, including on a repeated runner hit.
  Compiler rejections return status 2 before any suite runs. Even an
  error outside a selection prevents reuse of its previously good runner.

[The runner](run.py) checks six operations per input. They are check,
x64 and ARM64 builds, full tests and the two individual selections.
The original gets cache-disabled, cold and warm requests. Each of 11
edits per project first attempts a focused test with the stale lock.
It must fail at packaging and name the changed file. With the refreshed
lock the runner checks a cache-disabled request, a fresh entry and its
repeat, a request with a copy of the original cache and its repeat,
then the original bytes and lock again with that same cache. This makes
850 untimed requests, excluding lock generation. Every edit starts with
a separate copy of the original cache so another edit cannot supply the hit.

The verifier uses several independent checks.

* Direct x64 seed checks and builds on the verified source order supply
  the check report and both ELF images. Every published image must match
  byte for byte, including its reported digest and size. The runner also
  executes it against predicted stdout, natively or under QEMU ARM64.
  The 98 ARM64 executions cover application images cross-built on x64.
  All driver invocations and test runners use the x64 host.
* Python assembles the full test entry and each known focused program
  without calling the discovery helper. The seed compiles these separately.
  The verifier compares the exact stored check and executable bytes with
  these references, including cache entry digests. It predicts the full
  and partial test reports, names, original byte positions, line, column,
  failure diagnostics, status and empty stderr. No generated test report
  is used as its own oracle.
* A separate mapping checks key stability and uniqueness for 144 snapshot
  and 20 runner identities. It predicts reuse from the lock, job, manifest
  and independently chosen declarations. The eight negative controls offer
  the original build and focused images to the verifier as results for the
  changed constant. All eight were detected. This tests the verifier without
  modifying cache entries.
* For each rejected input the direct diagnostic must also match a predicted
  offending token, code, message, file, file byte, combined byte, line and
  column. All 240 rejected requests matched, including repeats. No failed
  compilation published an image or saved an entry. The rejected signature
  adds a required boolean argument without updating the caller.

| Invalid edit | Diamond first diagnostic | Protocol first diagnostic |
|---|---|---|
| Private body | Argument outside declared range in `lower.oil` | Return outside declared range in `frame.oil` |
| Exported signature | Invalid arguments in `main.oil` | Invalid arguments in `main.oil` |
| Imported constant | Integer bound exceeds type in `reading.oil` | Possible division by zero in `main.oil` |
| Test body | Return type mismatch in `main.oil` | Return type mismatch in `main.oil` |

## Local timings

In these runs, the first cached request after an edit took longer than
the same request with caching disabled in 741 of 750 pairs. All 50
per-job median paired differences were positive. For Protocol's API test
after a private body edit, reusing the runner took 49.49 ms versus
55.17 ms cold and 42.32 ms clean. The median within-round difference
from clean was +8.07 ms with a 95% interval of [+6.35, +8.85] ms.
Repeating a valid snapshot sometimes cost less than clean. For example,
the same Protocol build after a private edit took 16.83 ms warm and
24.61 ms clean. The smaller Diamond build took 13.29 ms warm and
8.80 ms clean.

The table gives median milliseconds for every command after the private
edit and for the API selection after each other timed edit. The
[raw data](local.json) include all commands for each edit and the
unedited controls. Local and API mean `test --only test_local` and
`test --only test_api` respectively.

| Project | Edit | Command | Clean | Cold | Changed | Warm | Reverted |
|---|---|---|---:|---:|---:|---:|---:|
| Diamond | Private | Check | 6.36 | 12.30 | 12.23 | 10.56 | 10.48 |
| Diamond | Private | Build | 8.80 | 15.15 | 15.00 | 13.29 | 13.46 |
| Diamond | Private | Full | 11.23 | 18.57 | 18.53 | 16.64 | 16.11 |
| Diamond | Private | Local | 10.73 | 21.42 | 20.51 | 18.60 | 18.64 |
| Diamond | Private | API | 10.49 | 20.91 | 19.84 | 18.73 | 18.93 |
| Diamond | Signature | API | 10.92 | 21.54 | 21.05 | 19.02 | 18.98 |
| Diamond | Constant | API | 10.71 | 21.23 | 20.65 | 18.94 | 18.34 |
| Diamond | Test | API | 10.75 | 21.34 | 20.36 | 19.03 | 18.80 |
| Diamond | Bad signature | API | 9.26 | 14.90 | 14.80 | 14.92 | 19.20 |
| Protocol | Private | Check | 16.92 | 22.99 | 22.64 | 13.42 | 13.83 |
| Protocol | Private | Build | 24.61 | 31.29 | 31.03 | 16.83 | 16.88 |
| Protocol | Private | Full | 41.99 | 51.00 | 50.46 | 39.15 | 39.01 |
| Protocol | Private | Local | 42.50 | 49.30 | 48.52 | 41.24 | 41.36 |
| Protocol | Private | API | 42.32 | 55.17 | 49.49 | 43.32 | 43.40 |
| Protocol | Signature | API | 42.31 | 54.89 | 54.62 | 43.81 | 43.02 |
| Protocol | Constant | API | 42.24 | 54.96 | 56.83 | 43.19 | 42.81 |
| Protocol | Test | API | 41.94 | 54.15 | 53.92 | 43.05 | 43.62 |
| Protocol | Bad signature | API | 28.44 | 36.84 | 36.44 | 36.47 | 43.37 |

* **Clean** omits `--cache-dir`. **Cold** starts with an empty directory.
  **Changed** starts with the original snapshot cached. **Warm** repeats
  the requested snapshot. A rejected signature misses again, so the warm
  column there measures another rejection. **Reverted** restores the
  original sources and lock with the cache from the edit sequence.
  Only this last column uses the original program for the edited rows.
* The run used logical CPU 12 of a shared AMD Ryzen AI Max+ 395 x64 Linux
  host with Btrfs, two warmup rounds and 15 measured rounds. Each round
  shuffles jobs and then phases with Python's random generator seeded
  once with 73547. Copies of the verified caches prepare each phase
  independently. The 4,200 recorded times include driver startup, helper
  builds, lock verification, any cache work, test execution for test
  commands, cleanup and output collection. Edits, lock generation, cache
  preparation, JSON comparisons and application execution are outside
  the timer. Every warmup and measurement undergoes the same validation.
  ARM64 cross-builds and QEMU execution are untimed.
* [Sign-test intervals](../../gaps.py) use within-round differences
  for individual jobs without adjusting for multiple comparisons.
  Filesystem caches were warm. A cache-disabled focused test builds the
  full project with a replacement entry, while caching enables standalone
  compilation. These are end-to-end observations for two adapted
  applications and one toolchain on one host. They cannot isolate the cost
  of a compiler phase or predict latency on other projects.

## Replay offline

From the repository root use Linux x64, Python 3.11+, Bash, Git, GNU
coreutils, an executable temporary filesystem and a local user-mode
ARM64 emulator. The study code is pinned at
`bd77815a233e8840fa147a74f918c052690dcdb6`. The runner extracts the
driver, helper inputs, x64 seed and fixture sources from local Git
objects at `9081eeba7209ac5de2ce74989ffc85cea5987fde`. It validates
the seed against that revision's manifest. No installed Oil compiler is
needed. Set `LD_LIBRARY_PATH` for the emulator if necessary.

```sh
export QEMU_AARCH64=/absolute/path/to/qemu-aarch64
python3 -B -m bench.agent.project-graph.run --verify bench/agent/project-graph/local.json
python3 -B -m bench.agent.project-graph.run > /tmp/oil-project-graph.json
```

The first command runs the correctness study again and validates the
[saved output](local.json), including the sample digest, design, counts,
medians and paired statistics. It does not time the new invocations.
The second command measures a fresh run and needs logical CPU 12.
`TMPDIR` chooses scratch storage for both projects and the driver.

In the JSON, `audit` stores the original graphs, lock hashes, check
reports, diagnostics, image hashes and sizes, full suite rows and
predicted output verified during execution. Cache observations list
the snapshot hit first and the runner hit second when present. The
`focused_inputs` hashes describe the independently assembled references
with their manifests. Raw driver keys depend on the temporary path to
the scripts, so replay verifies their equality relationships within
each run. `samples_ns` stores wall times by project, edit, job and phase.
Element indices pair observations within the same shuffled round.
