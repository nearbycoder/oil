# Oil 0.2 development ledger

These are six workstreams with open acceptance tests. Evidence below
names the compiler or study that produced it. Use the [agent guide](../llms.txt)
for commands and the [platform matrix](platform-bootstrap.md) for target
boundaries. A successful check covers the selected language rules. It
cannot guarantee successful system calls, valid external data or enough
memory at runtime.

## 1. A checked edit loop

A useful loop starts with [a locked project](../bootstrap/tools/oproject/).
Ask [oagent](../bootstrap/tools/oagent/) for a declaration, its callers and
tests. Review [odelta](../bootstrap/tools/odelta/) after editing. Run the
affected tests first and the complete suite before shipping.

* [osession](../bootstrap/tools/osession/) answers repeated questions about
  one fixed source snapshot. [ocheck](../bootstrap/tools/ocheck/) accepts
  new single-file snapshots in a long-lived Linux process. In the measured
  version at 8892c19, `--stats` reports the number of reused bodies.
  Every request is lexed. Matching scalar signatures and fixed token
  boundaries allow reuse after some literal and operator edits. Imports,
  changed layouts, constants and nominal types need a separate full check.
  [Measured edits](../bench/agent/body-reuse/) saved 70.7% on Levenshtein
  and 60.2% on opaste. Cold responses and resized edits were slower.
  A [follow-up](../bench/agent/reuse-followup/) with both checkers
  built on `8d822e8` reduced first-response medians by 17.3–35.7% on
  x64. This predates the resize support at `84710911`, which can reuse
  other functions after one change to a run of decimal literals and
  single-byte arithmetic or bitwise operators. At `a04df27e` the
  checker can handle one such resize in each of several functions.
  Changing 500 of 1,001 functions reused the other 501 at the frame
  limit. Changed headers and ambiguous edits still trigger a full check.
  Use `offset` and `limit` on session queries to page through large graphs.
* The [locked-project study](../bench/agent/incremental/) matched 1,147
  paired outcomes. Both focused runs missed a failure outside the selected
  tests. Always repeat the full suite before accepting changes. The
  [resize replay](../bench/agent/resize-traces/) compared 144 checker
  replies with fresh checks, verified eight unsupported-import replies
  and matched 56 clean and cached commands across 14 project snapshots.
  The [transitive edit study](../bench/agent/project-graph/) found no
  stale results in 850 requests against two projects at `9081eeba`.
  Each first request after an edit missed the whole-project cache.
  Focused tests reused 12 of 28 eligible runners and all 132 reverts
  hit. First requests with caching took longer than clean requests in
  741 of 750 timed pairs. An unchanged check report could still hide
  different executable bytes after an imported constant changed.
* [Multiple diagnostics](../bootstrap/tests/multi/) report at most one
  independent error per function, up to 32. Parse and dependency errors
  can stop recovery earlier. [ofix](../bootstrap/tools/ofix/) checks a
  limited set of call repairs against source spans, declared types and
  ranges, and checks the changes on private copies. Its output is a
  proposal for review. [oheal](../bootstrap/tools/oheal/) diagnoses a
  locked application and tests a candidate repair on copies. It can emit
  a source and lock patch after verifying unchanged test membership.
  `--must-use` and `--strict-borrows` become part of the snapshot.
  Changing either one invalidates an earlier diagnosis. A misspelled
  record constructor in `check --json --all` now points to the callee
  and allows an independent function to report its own error.
* Follow a [locked repair](../bootstrap/examples/agent-cycle/) from
  diagnostics through verification. [orename](../bootstrap/tools/orename/)
  can plan a field or local rename and verify the inverse. For recursion,
  [ocycle](../bootstrap/tools/ocycle/) checks the compiler's ordered
  edges against the source files and locates the reference that closes
  the cycle. The language server supplies up to 64 edges as related
  information when the client requests it.
* The [source layout study](../bench/agent/format-cost/) measured 15
  programs at `3f0246f0`. Compaction without comments used 19.33% fewer
  `o200k_base` tokens than formatting the same comment-free text.
  All 30 output images matched. All 13 rejections retained the diagnostic
  and token, but every byte offset moved. Expanding the compiler source
  through the formatter took longer than a single build. Model edit
  quality, retries and billing remain unmeasured.
  [ofmt](../bootstrap/tools/ofmt/) now exposes a compact copy and a
  per-file token map. It strips line comments. Keep the original.
  An [independent scanner](../bootstrap/tests/compact/) checked 30
  byte-identical images and mapped 12 compiler diagnostics back to
  the original bytes, including a repeated name in an imported file.
  [ounmap](../bootstrap/tools/ounmap/) checks the map against both
  files and translates offsets in one batch. Supply the source SHA-256
  to distinguish revisions with the same token layout.
* The [pilot](../bench/agent/pilot/) replayed five drafts through 38
  behavioral cases. The contexts shared an environment. A reproducible
  replay does not establish performance on unseen external projects.
  The [external collector](../bench/agent/external/) archives first
  replies, errors and timeouts. Its read-only audit checks evidence and
  quarantines known fixture replays. The published tasks are public.
  The [private protocol](../bench/agent/external/private.md) lets a
  custodian commit to prompts, hidden cases, tools and budgets before
  collection. A [data-only scorer](../bench/agent/external/private.md#compare-independent-observations)
  compares observed CLI outcomes and treats missing responses as failures.
  Only synthetic data has been scored. Independent tasks, external model
  submissions and trusted execution logs are still needed.

**Next acceptance test.** Reduce the cost of the first build after a
transitive change. Measure cold and warm costs and check every result
against a clean build, including renamed tests and failed edits.
Evaluate an independently collected set of agent submissions with
failures and refusals retained.

## 2. Expressive types with predictable code generation

The native compiler accepts [immutable record updates](../bootstrap/tests/updates/),
[generic records](../bootstrap/tests/generic-records/), [guarded enum
arms](../bootstrap/tests/match-guards/), [narrow unsigned ranges](../bootstrap/tests/narrow/)
and [checked constants](../bootstrap/tests/const/). Record updates preserve
the base type even when replacing every field. A guard refines the selected
arm. A [final wildcard](../bootstrap/tests/wildcards/) covers remaining
enum tags, including failed guards. Constant
arithmetic rejects even intermediate overflow.

[Scalar options](../bootstrap/tests/option/) cover unsigned words, booleans
and bytes. With `90b6e9ec` the native compiler can also store each in
a [record field](../bootstrap/tests/record-options/). The field counts as
two words of eight. Constructors and updates can infer the type of `none`.
All 79 mixed-width layouts passed on Linux x64 and emulated ARM64.
The field needs a concrete payload type even inside a generic record.
The [reference checker](language-gaps.md#two-compilers-different-contracts),
the Windows generator and both Wasm modes also accept concrete fields.
The reference accepts a record of nine scalar fields. The Linux compiler
limits a record to eight physical words.
[Callbacks](../bootstrap/tests/callbacks/) take named pure
functions with fixed signatures. They cannot capture local variables.
The [dispatch example](../bootstrap/examples/dispatch/) uses two standalone
source transformations for [fixed arrays](../bootstrap/tools/oarray/) and
[static protocols](../bootstrap/tools/oprotocol/). Their additional syntax
requires preprocessing and the output goes through the compiler.
The [tank gauge](../bootstrap/tools/oprotocol/tanks.oprotocol) combines
signed intervals, a pure callback and a fallible protocol method. The
specializer requires exact bounds and generates ordinary Oil calls.

Generic records currently take up to four parameters over scalar values.
Records cannot yet substitute for scalar type variables. Narrow types
constrain values while retaining the existing word representation.
[Module visibility](../bootstrap/tools/ovis/) is a separate locked-project
gate. With `--direct-imports`, every reference to another file in the
same directory needs a direct `use`. The gate checks inactive branches
as well. The compiler still shares a namespace across files.
[Import graph tests](../bootstrap/tests/module-graph/) check that each
imported function has a complete body in its source file. Command-line
fragments can still form a single declaration. A generic parameter
cannot shadow a global type or constant declared later.

[Signed integers](../bootstrap/tests/signed-native/) support checked
`i64` intervals, arithmetic, comparisons and decimal output. The
[portable corpus](../bootstrap/tests/portable/) exercises division,
remainder, overflow, sign guards and wildcard arms across backends.
The [language probes](language-gaps.md) track differences from the
reference checker. [Signed narrow types](../bootstrap/tests/signed-narrow/)
at `281d4c5a` check `i8`, `i16` and `i32` as full-word intervals.
Both Linux compilers matched 9,813 values and 140 rejected builds per
target. Native floating-point types and packed scalar layouts remain open.

The [telemetry example](../bootstrap/examples/telemetry/#compare-windows-with-latency-budgets)
uses two named callback policies, optional means, signed summary statistics
and a typed error when a fourth window has no corresponding budget.
The three-slot budget array needs the `oarray` source transformation.

**Next acceptance test.** Compile a reusable container with inline optional
elements, nested payloads and indexed access in the compiler. Exercise
private names and independently compiled consumers. Check coherent
trait resolution, signed and floating-point operations, richer patterns
and bounded compile-time evaluation on every supported target.

## 3. Errors, ownership and effects

The compiler's [`--must-use`](../bootstrap/tests/must-use/) option checks
result reads on modeled paths. A read alone cannot prove correct recovery.
[`--strict-borrows`](../bootstrap/tests/exclusive/) rejects mutations through
tracked aliases of live loans. Separately constructed views and raw memory
writes can bypass that protection. The flags can be combined.
[oproject](../bootstrap/tools/oproject/) carries both choices through
its caches. In the [result-use matrix](../bootstrap/tests/obligations/),
846 functions passed and 1,678 failed as expected with either borrow
setting. Four historical false positives now pass the exact checks,
including a direct enum constructor and a zero-trip fold. Immutable
aliases retain known enum tags when all reachable arms agree. A changing
fold or a call returning an enum leaves the tag unknown.

[oguard](../bootstrap/tools/oguard/) and [olint](../bootstrap/tools/olint/)
can flag lost errors. [oloan](../bootstrap/tools/oloan/) can trace overlapping
writes through aliases of borrowed slices. Its unknown cases need review.
[oeffects](../bootstrap/tools/oeffects/) explains the shortest required
capability sets through call chains in a closed bundle. Review any change
that grants a new capability. [oresource](../bootstrap/tools/oresource/)
checks arena, owned and region handles for stale uses after resets or
release. Unknown paths still require review. These gates are opt-in.

[Generational storage](../bootstrap/lib/owned/) and
[task cleanup](../bootstrap/lib/tasks/) check resource protocols at runtime.
The [Linux session helper](../bootstrap/lib/session/) shares one deadline
across accept, receive and reply and reports cleanup failures separately.
This covers one framed request on a private local stream.
The [cooperative scheduler](../bootstrap/lib/schedule/) can cancel a
group in cutoff order. It reports each job's cleanup outcome separately.
The scheduler and task libraries consume the supplied outcome before
attempting fallible delivery. The complete suites
pass with both policies. The [group cancellation example](../bootstrap/examples/cancel-group/)
checks 21 joins and 42 handle retirements, including failed cleanup,
repeated cancellation and retries.
The caller still owns retries and any resources outside the tracked scope.

**Next acceptance test.** Reject dropped results, escaping references,
write conflicts and use after reset in the compiler, including through
calls. Demonstrate bounded cancellation and exactly-once release on
success, failure and deadline expiry.

## 4. Compiler and runtime performance

The [paired build study](../bench/updates/) compared 07b14d6 with cfef96e
on one shared Linux x64 host. Median application build times fell 28–34%.
Both targets produced byte-identical images for each workload. The
[edit study](../bench/agent/changes/) at 048f3c5 found 26–40% lower median
time for four responses. The smallest first response took 6.7% longer.

[Default-build checks](../bench/agent/compiler-cost/) from 048f3c5 to
1e0e261 found nine generated jobs above the 5% slowdown threshold.
[Batching map output](../bench/agent/compiler-cost/batch.md) cut writes
from 32,786 to 15 for 8,193 functions. The [later compiler study](../bench/agent/const-cost/)
compared 69248b7 with d814013. Validation of input spans and reuse of
checked operands reduced x64 build medians by 16.43% for Oil, 19.37%
for ojq and 18.84% for oawk. This study used a different job set.
The [repeat at 1462112](../bench/agent/integrated-cost/) brought all
34 jobs under the 5% regression budget against both earlier builds.
The [next study at 15cafea7](../bench/agent/signed-cost/) found **all
34 jobs slower** than `1462112` on the shared x64 host. Paired median
increases were 2.82–6.65% across 201 pairs per job. The x64 forward
chain slowed 6.65% and 7.21% in a separate repeat. Compiling the
original Oil source took 3.00% longer targeting x64 and 3.46% longer
targeting ARM64. These are compiler times on x64.

Three independent studies narrowed the causes. [Numeric checking](../bench/agent/unsigned-cost/)
improved on all 38 build jobs versus `15cafea7`. [Dependency traversal](../bench/agent/cycle-cost/)
improved on 32 of 34, with small slowdowns for the two record workloads.
[Import loading](../bench/agent/import-cost/) improved on 27 jobs with
imports against `1e62d99e`, including 2,048-file and shared-dependency
graphs. Each study used its own host CPU and baseline. The percentages
cannot be added together.

The [combined build at 1e15b7d9](../bench/agent/recovery/) was faster
on all 34 jobs against `15cafea7`. Against `1462112e`, 30 improved and
ARM64 cross-builds of ofd and ojq were inconclusive. The records
workloads were 0.27% slower for x64 and 0.26% slower for ARM64.
Neither reached the 5% threshold. All 34 output images retained their
original bytes. The two comparisons used 201 fresh pairs per job each.

The [optional field run](../bench/agent/recovery/record-options.md) at
`90b6e9ec` used 61 new pairs per job and baseline. Against `1462112e`,
25 jobs improved, seven were inconclusive and two regressed. Even with
no optional fields in the workload, the records builds took 2.28% longer
for x64 and 2.05% longer for ARM64. All 34 jobs improved against `15cafea7`.

Two [Apple silicon runs](../bench/agent/apple-build/) measured five
of those inputs on real ARM64 hardware. Against `1462112e`, the records
build targeting x64 took 1.09% and 1.07% longer. Both native Mac runs
matched the ten expected Linux images. The ARM64-target records intervals
included zero. These are compiler timings only.

At `b1a49514`, compiling records for x64 improved against `1462112e`
by 4.46% on the [first run](../bench/agent/recovery/record-checks-first.md)
and 8.30% on the [repeat](../bench/agent/recovery/record-checks.md).
Nine other builds slowed on the first run and improved on the repeat.
All 34 jobs improved against `15cafea7` in both runs. The published
charts keep both sets of samples separate. This tests fixed inputs
on one shared host and predates the signed-width compiler.

The [command follow-up](../bench/updates/command-followup.json) compared
cfef96e with ea3d089. The median for odu fell from 7.877 to 6.613 ms.
GNU du measured 6.575 ms and bdu 7.105 ms. Both peer intervals included
zero. Only bdu and bawk were available from Blood for that run.

The [five command comparisons](../bench/updates/#all-five-command-peers-at-8d822e8)
at `8d822e8` checked output and status in 61 rounds. Oil finished first
in 272 of 305 pairs with Blood and 295 with native tools on these inputs.
Every interval against earlier Oil included zero. The [awk filter
study](../bench/updates/oawk-followup/) still found slower grouping
than GNU awk and bawk. [Short literal search](../bench/updates/ogrep-followup/)
improved on the targeted cases, with ripgrep ahead on some other inputs.

[File discovery](../bench/updates/ofd-followup/) improved on both
filesystems in a 201-pair repeat. The first tmpfs run was inconclusive.
[JSON ordering](../bench/updates/ojq-followup/) was faster in 248 pairs
against the previous Oil code. Native jq still won every ordering pair.
These studies used the compiler at b7478b0 to isolate the tool changes.

The [next ordering study](../bench/updates/ojq-order2/) cached keys and
merged equal values in input order. Updated ojq beat native jq in all
248 pairs on the original eight files. Across eleven ordering workloads
it won 310 of 341 pairs against jq and 62 against bjq. [Grouped awk
updates](../bench/updates/oawk-groups/) cut the median time for 8,000
unfiltered records from 11.148 to 3.329 ms. GNU awk measured 1.811 ms
and bawk 0.656 ms. Both studies retain the slower workloads and controls.

The [array lookup follow-up](../bench/updates/oawk-lookup/) cut that
grouping job to 2.947 ms on its host. GNU awk and bawk remained faster.
The [literal search follow-up](../bench/updates/ogrep-occurrences/) won all
306 pairs against ripgrep on six occurrence workloads. It records three
remaining late-NUL differences on binary inputs. The same study has no
Blood measurements. A [fresh three-way run](../bench/updates/ogrep-blood/)
compared ogrep, bgrep and ripgrep on ten fixed-string workloads.
The outputs and exit codes matched. All 51 rounds per workload favored
ogrep over both peers on this Linux x64 machine.

The [scalar ordering study](../bench/updates/ojq-radix/) compared `9ae15cc9`
with `fd10fa41` using the same earlier compiler. Six scalar workloads
used 62–83% less time. Over all eleven ordering inputs the new ojq won
510 of 561 pairs against jq and 220 against bjq. Close decimals still
trailed both. The x64 executable grew by 7,247 bytes.

**Next acceptance test.** Repeat matched builds on newer commits, separate
cold and warm costs and preserve the slow cases. Record every available
Blood and native competitor using identical inputs, verified output,
paired order and uncertainty. Measure command execution on ARM64 hardware.

## 5. Tools, libraries and platforms

[Linux address maps](../bootstrap/tools/oaddr/) translate a program counter
to its source. Use `--break PATH LINE[:COLUMN]` for the reverse lookup.
It requires the source list, image and expected snapshot. A missing or
ambiguous location yields no address. The [library](../bootstrap/lib/)
includes bounded files, binary codecs, HTTP, WebSocket frames, checked
numbers and task queues. The [platform report](platform-bootstrap.md)
distinguishes executable tests from image inspection.

[Oilbox](../bootstrap/tools/oilbox/) installs native tools and returns
a machine-readable manifest, including `ocycle` on Linux. The [language server](../bootstrap/tools/olsp/)
offers versioned, single-file diagnostics through a private local checker.
[Formatter edits](../bootstrap/tools/oformat/) carry URI, version and hash
guards. Libraries now include [signed decimal arithmetic](../bootstrap/lib/decimal/)
and [checked iteration](../bootstrap/lib/iter/). New examples include
[checked signed statistics](../bootstrap/lib/statistics/),
[software binary32](../bootstrap/lib/float32/), [task scheduling](../bootstrap/lib/schedule/)
and [stack resolution](../bootstrap/examples/stack-trace/) with real
addresses in a synthetic snapshot. The [live example](../bootstrap/examples/live-stack/)
also verifies a GDB capture on Linux x64 before and after a system call.
[File processing](../bootstrap/lib/files/) supports checked UTF-8 decoding
and folding bytes through pure callbacks. It reads the whole file first.
The [streaming decoder](../bootstrap/lib/utf8/) also accepts chunks from
other input sources and reports absolute byte offsets across splits.

At `626dd29c`, Apple silicon rebuilt its signed compiler twice,
reproduced both Linux seeds and five tool builds, and rejected an
incomplete import and oversized code without creating output. The
[Windows suite](../bootstrap/targets/windows/README.md#native-windows-verification-over-ssh)
passed 212 cases on Windows x64 and rebuilt the PE compiler twice.
The rebuilt compiler generated the Windows-hosted Linux compiler,
which reproduced both Linux seeds. The Intel Mac compiler rebuilt
twice using a Linux syscall adapter.

The [portable suite](../bootstrap/tests/portable/) ran 26 programs
and rejected 115 on each Linux target and on Apple silicon. Windows x64
on hardware and under Wine ran 22 programs and rejected 102.
Each Wasm mode ran 23 and rejected 102. Linux ARM64 ran under QEMU.
The additional Wasm case passes two eight-word records and a boolean.
The native backends reject a 17-word call.

**Next acceptance test.** Verify Intel Mac execution on hardware,
match compiler capabilities across targets and close standard library
and debugger gaps. Rebuild the whole toolchain on each supported host.
Keep Linux bootstrap and application execution independent of external
libraries. Python, Bash, Node, QEMU, Wine and Rust remain development and
verification dependencies for parts of the matrix.

## 6. Crude compatibility

With Oil at `9081eeba` and Crude at `f006dbf`, the [Wasm replay
test](../bootstrap/targets/wasm/verify-gallery.mjs) compared the trees and
104,393,728 pixels of 80 demos and 200 walkthroughs for both the original
and edited builds. The [event test](../bootstrap/tests/gallery/) checked
1,545 trees and 463,256,064 pixels against the locked `07b14d6`
reference. Coverage included 77 scene replays, 200 walkthroughs, five
focused cases, four edited replays and 1,259 events. All matched on x64,
QEMU ARM64 and Wasm. These checks use a separate Crude checkout and
leave its lock unchanged.

**Next acceptance test.** Expand per-input checks to more scenes,
repeat them on changed generators and test each actual window host.
Coordinate changes to the independent gallery with its maintainers.

## Reproduce

Run [scripts/verify.sh](../scripts/verify.sh) from a Linux checkout.
Set the emulator and Wine variables documented by each target when
available. For the optional gallery checks, set `CRUDE_ROOT` to a trusted
local checkout containing the matching lock, and `CRUDE_GALLERY=1`.
Native Mac verification uses [verify-ssh.sh](../bootstrap/targets/macos/verify-ssh.sh)
with a host you control. No native Mac or Windows pass is implied by a
default Linux run.
