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
  Use `offset` and `limit` on session queries to page through large graphs.
* The [locked-project study](../bench/agent/incremental/) matched 1,147
  paired outcomes. Both focused runs missed a failure outside the selected
  tests. Always repeat the full suite before accepting changes.
* [Multiple diagnostics](../bootstrap/tests/multi/) report at most one
  independent error per function, up to 32. Parse and dependency errors
  can stop recovery earlier. [ofix](../bootstrap/tools/ofix/) checks a
  limited set of call repairs against source spans, declared types and
  ranges, and checks the changes on private copies. Its output is a
  proposal for review. [oheal](../bootstrap/tools/oheal/) diagnoses a
  locked application and tests a candidate repair on copies. It can emit
  a source and lock patch after verifying unchanged test membership.
* The [pilot](../bench/agent/pilot/) replayed five drafts through 38
  behavioral cases. The contexts shared an environment. A reproducible
  replay does not establish performance on unseen external projects.
  The [external collector](../bench/agent/external/) archives first
  replies, errors and timeouts. Tests used local fixtures. Independent
  model submissions and private held-out checks are still needed.

**Next acceptance test.** Change a body, then a signature, an imported
constant and a test name. Compare every incremental result to a clean
build, including failures. Record actual reused work and cold costs.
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
and bytes. [Callbacks](../bootstrap/tests/callbacks/) take named pure
functions with fixed signatures. They cannot capture local variables.
The [dispatch example](../bootstrap/examples/dispatch/) uses two standalone
source transformations for [fixed arrays](../bootstrap/tools/oarray/) and
[static protocols](../bootstrap/tools/oprotocol/). Their additional syntax
requires preprocessing and the output goes through the compiler.

Generic records currently take up to four parameters over scalar values.
Records cannot yet substitute for scalar type variables. Narrow types
constrain values while retaining the existing word representation.
[Module visibility](../bootstrap/tools/ovis/) is a separate locked-project
gate. The compiler still shares a namespace across files.

**Next acceptance test.** Compile a reusable container with optional
elements, nested payloads, array indexing and a typed callback. Exercise
private names and independently compiled consumers. Check coherent
trait resolution, signed and floating-point operations, richer patterns
and bounded compile-time evaluation on every supported target.

## 3. Errors, ownership and effects

The compiler's [`--must-use`](../bootstrap/tests/must-use/) option checks
result reads on modeled paths. A read alone cannot prove correct recovery.
[`--strict-borrows`](../bootstrap/tests/exclusive/) rejects mutations through
tracked aliases of live loans. Separately constructed views and raw memory
writes can bypass that protection. The flags can be combined.

[oguard](../bootstrap/tools/oguard/) and [olint](../bootstrap/tools/olint/)
can flag lost errors. [oloan](../bootstrap/tools/oloan/) can trace overlapping
writes through aliases of borrowed slices. Its unknown cases need review.
[oeffects](../bootstrap/tools/oeffects/) explains the shortest required
capability sets through call chains in a closed bundle. Review any change
that grants a new capability. These gates are opt-in.

[Generational storage](../bootstrap/lib/owned/) and
[task cleanup](../bootstrap/lib/tasks/) check resource protocols at runtime.
The [Linux session helper](../bootstrap/lib/session/) shares one deadline
across accept, receive and reply and reports cleanup failures separately.
This covers one framed request on a private local stream.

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
Rerun the original 34 jobs before closing the regression report.

The [command follow-up](../bench/updates/command-followup.json) compared
cfef96e with ea3d089. The median for odu fell from 7.877 to 6.613 ms.
GNU du measured 6.575 ms and bdu 7.105 ms. Both peer intervals included
zero. Only bdu and bawk were available from Blood for that run.

[File discovery](../bench/updates/ofd-followup/) improved on both
filesystems in a 201-pair repeat. The first tmpfs run was inconclusive.
[JSON ordering](../bench/updates/ojq-followup/) was faster in 248 pairs
against the previous Oil code. Native jq still won every ordering pair.
These studies used the compiler at b7478b0 to isolate the tool changes.

**Next acceptance test.** Repeat matched builds on newer commits, separate
cold and warm costs and preserve the slow cases. Record every available
Blood and native competitor using identical inputs, verified output,
paired order and uncertainty. Measure ARM64 speed on hardware.

## 5. Tools, libraries and platforms

[Linux address maps](../bootstrap/tools/oaddr/) translate a program counter
to its source and can validate the paired executable. The [library](../bootstrap/lib/)
includes bounded files, binary codecs, HTTP, WebSocket frames, checked
numbers and task queues. The [platform report](platform-bootstrap.md)
distinguishes executable tests from image inspection.

[Oilbox](../bootstrap/tools/oilbox/) installs native tools and returns
a machine-readable manifest. The [language server](../bootstrap/tools/olsp/)
offers versioned, single-file diagnostics through a private local checker.
[Formatter edits](../bootstrap/tools/oformat/) carry URI, version and hash
guards. Libraries now include [signed decimal arithmetic](../bootstrap/lib/decimal/)
and [checked iteration](../bootstrap/lib/iter/).

At 7ed8987, both Linux seeds reproduced both targets. Apple silicon rebuilt
the signed compiler twice and reproduced five tool builds. The portable
suite executed 20 programs and rejected 68 on each Linux target and on
Apple silicon. Each Wasm mode and Windows x64 under Wine executed 14 and
rejected 49. Linux ARM64 ran under QEMU. Native Apple silicon also ran
[four locked projects](../bootstrap/targets/macos/tests/projects/) after
a macOS Bash array fix. Eleven signed images matched Linux cross-builds.

**Next acceptance test.** Validate real Windows and Intel Mac execution,
match compiler capabilities across targets and close standard library
and debugger gaps. Rebuild the whole toolchain on each supported host.
Keep Linux bootstrap and application execution independent of external
libraries. Python, Bash, Node, QEMU, Wine and Rust remain development and
verification dependencies for parts of the matrix.

## 6. Crude compatibility

With Oil at fd72f82 and Crude at f006dbf, the [Wasm replay
test](../bootstrap/targets/wasm/verify-gallery.mjs) compared native and
Wasm trees and RGB before and after replay for 77 scenes, including ten
at 992 × 736. The [event test](../bootstrap/tests/gallery/) compared
39 trees and 12,594,432 pixels across five scenes with the locked
07b14d6 reference. All matched on x64, QEMU ARM64 and Wasm. These checks
use a separate Crude checkout and leave its lock unchanged.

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
