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
  version each request checks every declaration again.
* [Multiple diagnostics](../bootstrap/tests/multi/) report at most one
  independent error per function, up to 32. Parse and dependency errors
  can stop recovery earlier. [ofix](../bootstrap/tools/ofix/) checks a
  limited set of call repairs against source spans, declared types and
  ranges, and checks the changes on private copies. Its output is a
  proposal for review.
* The [pilot](../bench/agent/pilot/) replayed five drafts through 38
  behavioral cases. The contexts shared an environment. A reproducible
  replay does not establish performance on unseen external projects.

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
arm. Every variant still needs an unconditional fallback. Constant
arithmetic rejects even intermediate overflow.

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

[oguard](../bootstrap/tools/oguard/) and [olint](../bootstrap/tools/olint/)
can flag lost errors. [oloan](../bootstrap/tools/oloan/) can trace overlapping
writes through aliases of borrowed slices. Its unknown cases need review.
[oeffects](../bootstrap/tools/oeffects/) explains the shortest required
capability sets through call chains in a closed bundle. Review any change
that grants a new capability. These gates are opt-in.

[Generational storage](../bootstrap/lib/owned/) and
[task cleanup](../bootstrap/lib/tasks/) check resource protocols at runtime.
Low-level workspace access can still bypass descriptor-level guarantees.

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

The [command follow-up](../bench/updates/command-followup.json) compared
cfef96e with ea3d089. The median for odu fell from 7.877 to 6.613 ms.
GNU du measured 6.575 ms and bdu 7.105 ms. Both peer intervals included
zero. Only bdu and bawk were available from Blood for that run.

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

At compiler 1e0e261, both Linux seeds reproduced both targets. Native
Apple silicon rebuilt the signed compiler twice and reproduced five
tool builds. The portable suite executed 12 programs and rejected 39 on
each Linux target and on Apple silicon. Each Wasm mode and Windows x64
under Wine executed nine and rejected 29. Linux ARM64 ran under QEMU.
The Wasm generator rebuilt its supported subset twice in Node.

**Next acceptance test.** Validate real Windows and Intel Mac execution,
match compiler capabilities across targets and close standard library
and debugger gaps. Rebuild the whole toolchain on each supported host.
Keep Linux bootstrap and application execution independent of external
libraries. Python, Bash, Node, QEMU, Wine and Rust remain development and
verification dependencies for parts of the matrix.

## 6. Crude compatibility

With Oil compiler 1e0e261 and Crude f006dbf, the [Wasm replay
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
