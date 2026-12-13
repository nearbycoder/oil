# Oil 0.3.0 release ledger

**Experimental · [Release notes and downloads](releases/v0.3.0.md) · [Machine-readable results](oil-0.3.json)**

The [Crossing migration](../bootstrap/examples/transit/migration/) shows
how an agent can change one record across a command, a service and an
editor. [Play the result](https://nearbycoder.github.io/oil/crossing/),
then [review the patch](../bootstrap/examples/transit/migration/speed-limit.diff).
For a smaller example, use [ochange](../bootstrap/tools/ochange/) to inspect
a symbol, request a page of callers, test a private copy and roll back the
change. The [humidity logger](../bootstrap/tests/release-edit/) shows why
an independent behavior check still matters when project tests pass.

This release rests on technical verification. **The 384-attempt blind
study is deferred.** The local protocol records a prospective design.
No measured improvement in agent success, context use or token cost is
claimed. The 2× first-edit target also remains open. The original one-shot
[build and editor results](../bench/agent/edit-latency/) and the later
[session measurements](../bench/agent/build-native03/) use different
compiler revisions. Compare each with its own clean control.

## Release evidence

Each task links to its implementation, verifier or results. “Verified”
covers the stated tests and platform scope. The [platform record](platform-bootstrap.md)
distinguishes physical hosts from emulators and adapters. The
[roadmap](roadmap.md) tracks remaining work.

### Agent workflow and evaluation

| Task and evidence | Status | Result |
|---|---|---|
| [AGENT-1](../bootstrap/tools/otransaction/) | Verified | The v1 contract checks snapshot, identity, intent and source bytes in a private copy. A validated edit includes its inverse. |
| [AGENT-2](../bootstrap/tools/ocontext03/) | Verified | Paginated queries reconstructed 59 declarations, 288 references and 19 tests across five locked projects. |
| [AGENT-3](../bootstrap/tools/omigrate/) | Verified | A journal supports apply, interrupted recovery and rollback. The route migration rejects stale sources, ambiguous changes and removed tests. |
| [AGENT-4](../bootstrap/tools/oprojls/) | Verified | The editor matched project diagnostics across UTF-8 and UTF-16 changes. Nine addresses per Linux target resolved with matching executable and map hashes. |
| [EVAL-1](../bench/agent/edit-study/) | Partial | A local commitment covers 32 tasks. Fourteen synthetic tests passed. Independent custody and novelty review remain open. |
| [EVAL-2](../bench/agent/edit-study/) | Deferred | Zero scored attempts. Independent review, an isolated runner and two approved configurations must precede collection. |

### Crossing and Crude

| Task and evidence | Status | Result |
|---|---|---|
| [APP-1](../bootstrap/examples/transit/events/) | Verified | The v1 codec validates 10,000 ordered events. Seed 42 reproduces the 160,016-byte recording. |
| [APP-2](../bootstrap/examples/transit/core/) | Verified | Two replays matched an independent model at all 9,977 ticks across six execution paths. |
| [APP-3](../bootstrap/examples/transit/server/) | Verified | The four-client Linux service survived interruption and duplicate retries and cancelled a blocked subscriber. Power loss remains outside the guarantee. |
| [APP-4](../bootstrap/examples/transit/editor/) | Verified | At both scales, 35 checkpoints matched state, frames and accessibility trees in the native renderer, Chromium and an X11 window. |
| [APP-5](../bootstrap/examples/transit/migration/) | Verified | One reversible transaction added optional speed limits. Legacy, zero, invalid input, restart and recovery checks passed. The editor replays local input and keeps its session in memory. |
| [APP-6](../bootstrap/tests/crude-03/) | Verified | Crude at 860a1c64 matched 80 demos, 200 walkthroughs and 1,480 checkpoints. Six transit execution paths agreed for every event and tick. |

### Language and numeric operations

| Task and evidence | Status | Result |
|---|---|---|
| [LANG-1](../bootstrap/tools/ointerface/) | Verified | Two consumers checked qualified interfaces and rejected stale pins. Each invocation lowers one provider and one consumer at source level. |
| [LANG-2](../bootstrap/tests/route-cross/) | Verified | Concrete generic records work in either result arm. Six configurations passed 30 legacy controls, 42 direct runs and 731 rejected builds. |
| [LANG-3](../bootstrap/tests/layout/) | Verified | Fixed array fields allow 16-word records or 15-word result payloads. Other records retain the 8-word and 7-word limits. |
| [LANG-4](../bootstrap/tools/oprotocol/) | Verified | Opt-in source specialization emitted two instances identical to direct calls and rejected missing or ambiguous implementations. |
| [LANG-5](../bootstrap/tests/numeric-core/) | Verified | Each Linux CPU passed 373,968 binary32 arithmetic comparisons and 17,401 conversions. Native arithmetic assumes the default floating-point environment. |

### Ownership, resources and effects

| Task and evidence | Status | Result |
|---|---|---|
| [SAFE-1](../bootstrap/tests/ownership-model/) | Verified | Replayed 277 legacy programs and added an independent model with 100 witnesses and seven standalone reproductions. |
| [SAFE-2](../bootstrap/tests/helper-lifetimes/) | Verified | Both Linux targets passed 73 focused examples. The bounded pool holds up to 199 stores and shares space with nested bounds. |
| [SAFE-3](../bootstrap/lib/scoped-regions/) | Partial | 11,826 model cases passed. Generation and escape checks protect explicit API boundaries. Arbitrary copies can still escape. |
| [SAFE-4](../bootstrap/tests/ownership-model/) | Verified | Checked mode rejected 54 mutations and seven reproductions and preserved 46 controls. Strict borrowing alone still accepts 12 dynamic mutations and one reproduction. |
| [FX-1](../bootstrap/tests/resource-exits/) | Verified | An independent oracle checked 11 resource exit paths and caught all 11 injected cleanup faults on both Linux targets. |
| [FX-2](../bootstrap/lib/scope/) | Verified | Nested scopes passed the exit oracle and three retained-task scenarios. Callers must invoke cleanup explicitly. |
| [FX-3](../bootstrap/tests/route-effects/) | Verified | Three working programs and 19 rejections per Linux target covered 15-word payloads, named errors, declared capabilities and cancellation. |

### Project builds

| Task and evidence | Status | Result |
|---|---|---|
| [BUILD-1](../bench/agent/edit-oracle/) | Verified | The 0.2 clean baseline covers 17 snapshots on each of two graphs, including failures and rollback. |
| [BUILD-2](../bootstrap/tools/oinvalidate/) | Verified | Structural invalidation reports matched expected affected declarations and test identities for all 34 snapshots. |
| [BUILD-3](../bootstrap/tools/obuild/) | Verified | Each Linux target passed 515 clean and incremental comparisons including maps, diagnostics, stale inputs and interrupted publication. Body reuse is restricted to eligible expressions. |
| [BUILD-4](../bench/agent/build-native03/) | Target missed | The large ordered session reached 1.25× including input preparation. Capturing a fresh locked snapshot lost to a clean build. Editor P95 was 2.26 ms and 37.23 ms on the small and large projects. |

### Platforms and distribution

| Task and evidence | Status | Result |
|---|---|---|
| [HOST-1](../bootstrap/agent/capabilities/) | Verified | The matrix records 186 probes per backend, including unsupported features, OS operations and diagnostic differences. |
| [HOST-2](../bootstrap/tests/portable-03/) | Verified | Across 0.2 and 0.3, six shipping configurations passed 150 executions and 78 rejections including migration and location checks. |
| [DIST-1](../bootstrap/tests/install-deps/) | Verified | The tagged 0.2 baseline covers 114 guest commands and 44 images, including commands that need extra checkout tools. |
| [DIST-2](../bootstrap/tools/odriver/) | Verified | Standalone Linux x64 and ARM64 drivers check, build, test, format and document vendored projects. Under QEMU a test runner can be emitted for separate execution. |
| [DIST-3](../bootstrap/tests/install-03/) | Verified | Two isolated installs reproduced the six downloads and per-target outputs. Thirteen damaged stages were rejected. The browser checks ran in Chromium. |

### Performance and release

| Task and evidence | Status | Result |
|---|---|---|
| [PERF-1](../bench/agent/perf-baseline/) | Verified | The tagged 0.2 replay verified the recorded schedules, executable identities and untimed output checks. |
| [PERF-2](../bench/agent/disk-03/) | Verified | 11,664 timed launches matched output and status. Oil won 60 of 72 balanced comparisons, lost ten and had inconclusive results in two. GNU du led on hard-link deduplication. |
| [PERF-3](../bench/agent/streams-03/) | Verified | Across 16,800 timed launches, Oil led on nine of ten full workloads against native tools and four against Blood. Mixed JSON lost to both. |
| [PERF-4](../bench/agent/apple-tools/v0.3.0/) | Partial | Apple silicon led against system tools on 17 of 19 cases in each run. The Linux x64 comparison includes Blood. Physical Linux ARM64 and Blood on macOS remain unmeasured. |
| [RC-1](releases/v0.3.0.md) | Verified | The release pins four compiler hashes and two Linux project drivers. The native Apple silicon and Windows bundles passed. Linux ARM64 used QEMU. |
| [RC-2](../bench/agent/commands-passes/v0.3.0/) | Verified | The strict Linux x64 images matched the timed binaries. All 20 required and 40 control intervals favored Oil. Some launch-order splits were inconclusive. |
| [RC-3](../bootstrap/tests/release-edit/) | Verified | The isolated humidity logger exercise caught an incorrect boundary that passed the project tests, rejected a stale lock and verified exact reversal. |

## Original proposal and targets

The sections below preserve the initial plan for comparison with the
results above. They describe goals set after [v0.2.0](releases/v0.2.0.md).
The [40 task records](oil-0.3.json) retain the ten independent starting
points, prerequisites and original acceptance criteria.

## The demo we should ship

Build a playable transit simulation with a live route editor. The
player places stops, adjusts timetables and watches vehicles move. A
headless command replays a saved run. A freestanding Oil server saves
events and feeds clients. Crude draws the desktop and browser views.
Start from the [fixed-step game library](../bootstrap/lib/game/), the
[persistent notes example](../bootstrap/examples/notes/) and
[Crude](https://github.com/nearbycoder/crude). Keep Crude in its own
repository and pin the exact revisions used for each comparison.

**The release challenge** is to add an optional speed limit to a route in
one agent session. A missing value keeps the old behavior. Zero closes the
route. An invalid value returns a typed error and leaves state unchanged.
The change must reach the file format, server, CLI, desktop and browser.
Run a second, previously unseen change to check that the tooling generalizes.

- Replay a fixed seed and 10,000 events. Compare the canonical state hash
  after every tick across Linux x64, Linux ARM64, Apple silicon, Windows
  x64 and Wasm. Use integer ticks and stable ordering for the shared logic.
- Reopen old fixture data after migration, exercise a partial final record,
  reconnect a slow client and cancel a save. Acknowledged events survive
  restart exactly once. Failed loads leave the previous state usable.
- Compare Crude frames and accessibility trees after each input at both
  supported scales. Include keyboard, pointer, text input and an edited
  route. Check the actual native window and browser independently.
- Publish an offline replay, a browser demo, the agent's patch and a
  machine-readable report relating the patch to the tested artifacts.

## Decisions to settle first

| Question | Proposed starting point | What would change the decision |
|---|---|---|
| Should the source format change for agents? | Keep ordinary Oil source and labels. Generate a smaller view with stable source mappings for a single snapshot. | A held-out study finds that a different representation improves verified task completion or cost without losing information. |
| How should the backends converge? | Share type checking and the typed program representation. Keep the code generators and operating system interfaces separate. Migrate a feature at a time against the same fixtures. | Timing or memory data shows that a mandatory intermediate form breaks the direct compilation budget. |
| How should old programs upgrade? | Preserve the 0.2 source profile. Generate an explicit migration patch before a project opts into stronger defaults. | An old behavior can silently change program meaning. Diagnose it and require a migration choice. |
| What has to be written in Oil? | The shipped compiler, ordinary offline build path and demo application logic. Document OS interfaces, browser bindings and optional test oracles. | A target cannot provide a needed operation. Publish its capability boundary and narrow the claim for that target. |

## What has to change

All six workstreams can start together. Agree on public type
identity, target capabilities, effect summaries and snapshot identities
before sharing cached data. Each workstream owns a runnable example and
at least one deliberate rejection.

### 1. One portable language contract

0.2 supports [optional array elements](../bootstrap/tests/option-arrays/)
and [optional success values](../bootstrap/tests/result-options/) separately.
Start by passing a generic record containing an array of options through
a typed result across two packages.

- Give public types a package and declaration identity. Keep private
  declarations distinct even when names match. Describe exported types,
  effects and layout in a versioned interface a consumer can check.
- Compose records, arrays, enums, options and results. Specify tag layout,
  alignment, evaluation order and a checked passing convention for values
  larger than eight words. Reject recursive layouts with the field path.
- Add constrained generic functions and explicit interface implementations.
  Reject ambiguous selections. Emit only used specializations and report
  their compile time and code size. Keep direct calls for known targets.
- Bring checked signed arithmetic to the portable core. Add native binary32
  operations with explicit rounding and conversion rules. Compare boundary
  values to the existing [software implementation](../bootstrap/lib/float32/).
  Keep deterministic simulation independent of floating-point differences.

**Acceptance.** Compile the same package and an independently built consumer
on the five targets above, including both Wasm modes for pure code.
Compare values, errors, evaluation order and diagnostic spans. Reject stale
interfaces and unsupported capabilities before writing an executable.
Generate the supported feature list from the [agent profile](../bootstrap/agent/profile/).

### 2. Check ownership and cleanup across calls

The [277 cases](oil-0.2.md#fourteen-additional-strict-checks) in 0.2 are
a regression floor. They do not establish that a third store, a dynamic
range or a later capture is safe.

- Track region identity, generation, ranges, reads and writes across calls,
  joins, loops, variants and deferred effects. Represent unknown facts
  explicitly. A summary that runs out of space must preserve uncertainty.
- Offer a checked profile that proves disjoint access, requests an explicit
  range check or refuses the operation with both source spans. Preserve
  a clearly identified compatibility mode for existing projects.
- Check ownership transfer, reset and escape. Require every exit from a
  scope to release its resources once, including early `try`, deadline,
  cancellation and failed acquisition of the next resource.
- Extend [effect plans](../bootstrap/lib/effect/) with typed success and
  error values. Build scoped tasks, bounded channels and cancellation on
  [the existing scheduler](../bootstrap/lib/tasks/). Start with deterministic
  scheduling and explicit I/O readiness. Reserve parallel execution for
  tasks with checked sharing rules.

**Acceptance.** Preserve all 144 strict rejections and 133 valid programs
in the three suites. Compare
new generated programs against an independent byte-level model. Include
three or more writes, unknown lengths, region reuse and delayed commits.
Instrument resource counts at every exit. A stalled reader must return
a typed timeout without leaking a handle, loan or queued task.

### 3. Give agents a complete edit cycle

Build on [oagent](../bootstrap/tools/oagent/), [osession](../bootstrap/tools/osession/),
[olsp](../bootstrap/tools/olsp/) and [oproject](../bootstrap/tools/oproject/).
Use a single project snapshot for the editor, a headless agent and CI.

1. **Describe.** Return the minimum declarations, invariants, effect paths,
   references and affected test identities for a symbol. Offer a token
   budget, pagination and a source map for the compact view.
2. **Propose.** Accept typed edits for adding a field, changing a signature,
   adding a variant or moving a declaration. Enumerate every affected use.
   Require a policy for ambiguous migrations such as an absent speed limit.
3. **Validate.** Check the entire proposed snapshot in isolation. Reject
   a stale symbol, a lost test, an unrequested effect or an incomplete
   migration. Record explicit authorization for an intended API change.
4. **Apply.** Return a reviewable diff, lock changes, an inverse patch, test
   identities, target results and executable hashes. Recheck preconditions
   before writing. Recover atomically if the writer is interrupted.

**Acceptance.** Replay conflicting edits, two private names, UTF-8 positions,
a moved test with an unchanged name and a weakened assertion. Use independent
behavioral tests to detect semantic mistakes. Compile success and a complete
test list alone cannot do that.

Run a [preregistered evaluation](../bench/agent/external/) on at least
30 unseen tasks with two independently configured agents and three fresh
attempts per agent, task and condition. Compare the 0.2 workflow with
the 0.3 workflow on common tasks. Score new-language tasks separately.
Retain refusals, timeouts and failed patches. Publish first-pass success,
verified completion, total tokens, time and edit count. Divide all measured
tokens, including failed attempts, by the number of verified changes.
If none succeed, report the cost per success as undefined. Target at least
25% fewer tokens per verified change without a lower completion rate.
Report uncertainty by task and flag inconclusive results.

### 4. Make the first edit fast

In the [earlier project study](../bench/agent/project-edits-tail/), clean
builds beat the first cached request in 750 of 768 pairs. Reusing a finished
binary for unchanged input solves a different problem.

- Cache checked declarations, interfaces and function bodies in Oil.
  Include compiler identity, target, flags, source digest, public types,
  relevant constants, generic instantiations and effects in invalidation.
- A body edit should leave unrelated packages alone. Adding a required
  effect or changing a layout must invalidate every affected caller.
  Explain the decision per declaration in the build report.
- Make a clean build the oracle for diagnostics, binaries, source maps,
  test identities and behavior. Exercise deletion, failed edits, renames,
  rollback, interrupted writes and independent simultaneous readers.

**Acceptance.** Freeze a small project, a large dependency graph and the
demo before tuning. Target a 2× median speedup on the first valid cached
edit in each large project, with a paired 95% interval favoring Oil's
incremental build. Record cold, clean, rejected, transitive and repeat
builds separately. Measure the editor's 95th-percentile response on a
fixed machine and aim for under 50 ms. Keep one-shot compilation available.

### 5. Make the toolchain installable as a unit

Ship a self-hosted driver for locked package resolution, check, build,
test, format, documentation and machine-readable diagnostics. A fresh
installation should build a vendored project offline. Require only Oil
and the host OS for that path. Keep host operating system APIs and the Wasm
embedding contract explicit. Separate verification tools from runtime
dependencies in the manifest.

- Support a read-only package cache, reproducible source order and API
  compatibility reports. A lock mismatch should identify the package and
  digest before compilation. A build must never fetch undeclared inputs.
- Package a portable library subset for text, binary buffers, collections,
  parsing, time and streams. Use typed errors for I/O, exhaustion and
  malformed input. Generate examples and signatures from the tested revision.
- Give each diagnostic a stable code, target, primary span, related spans
  and a proposed correction when mechanically checkable. Map a failing
  instruction back to its source using the matching artifact digest.

**Acceptance.** Start with empty directories on Linux x64, Linux ARM64,
Apple silicon and Windows x64. Verify the installation manifest, build and
edit the same locked package, test it offline, explain a broken call and
reproduce the fixed artifacts. Exercise Wasm in a browser and a standalone
host. Report physical, emulated and cross-built results separately. Keep
Intel Mac **experimental and nonblocking** until hardware results exist.

### 6. Keep the speed wins and find the next loss

Preserve the [0.2 benchmark method](../bench/agent/commands-passes/).
Separate whole-process time, compilation, startup, work per byte, peak
memory and artifact size. Compare identical outputs and exit statuses
before timing. Keep raw samples, hashes, tool versions and losing cases.

- Rebuild all five strict tools. Run the five required workloads against
  Blood and the native tools twice with 360 balanced rounds each. Require
  every paired 95% interval to favor Oil. Repeat the ten other workloads
  as controls and investigate any reproducible regression.
- Treat disk order as a separate challenge. In the [0.2 runs](../bench/agent/commands-passes/v0.2.0/),
  both competitors beat Oil when Oil ran first. Report launch
  order, dataset size, filesystem and cache conditions. Target a win for
  `odu` even when it runs first. Include deep trees, hard links and
  million-entry walks. Preserve results where intervals include zero.
- Vary field names, numeric formats, invalid inputs and record lengths.
  Prove that the `ojq` and `oawk` speedups survive unseen data. Include
  `ogrep` and `ofd` on real source trees. Only compare workloads with
  equivalent semantics and record unsupported cases.
- Run the full command matrix on physical ARM64. Keep emulation for
  correctness. Measure a shared performance budget for the compiler,
  tools and demo per physical target. Reject speedups that weaken checks.
- Prototype target-specific vector code for scanning and image operations
  behind a tested scalar implementation. Measure generated instructions, build time and wall time with each
  backend selected. Keep a fast direct compiler path for development.

## Delivery order

| Milestone | Work that can proceed together | Evidence to move on |
|---|---|---|
| Baseline | Freeze 0.2 binaries, fixtures and historical timings. Record target capabilities, edit traces and public interface format. | Reproduce the old build and freeze the first event trace. Publish known unsupported cases and the candidate evaluation protocol. |
| First playable build | Implement the generic route type, scoped storage and cleanup, headless simulator, project dependency graph and compact agent context. | Two packages exchange the route type. The same replay produces identical state in a native binary and Wasm. A failed edit leaves the project unchanged. |
| Alpha | Add typed service plans, persistent replay, Crude clients, native project driver and multi-file agent edits. | Serve a route change, reopen it offline and replay a cancellation. Prepare the speed-limit patch and its inverse. |
| Beta | Complete the portable feature matrix, held-out evaluation, performance passes and release tooling. | Complete the migration across all clients. Freeze the language and protocol. Publish evidence, limitations and upgrade instructions. |
| Release candidate | Rebuild from a clean commit on independent hosts. Exercise downloads, Crude, failed installs, prior projects and the unseen change. | Candidate artifacts reproduce. All required checks pass. Hashes match the exact downloads. Every exception is documented with its impact. |

### How to divide the work

| Owner | First deliverable | Depends on |
|---|---|---|
| Language | Two-package generic route fixture with success, absence and typed failure | 0.2 fixture |
| Compiler | Checked layout and specialization report for that fixture | Language fixture |
| Ownership | Model for three writes and region reset through a helper | 0.2 strict suites |
| Effects | Resource counter and cancellation traces for a stalled subscriber | Existing task groups |
| Project tools | A manifest of exactly which declarations changed and why | Frozen edit traces |
| Agent tools | Versioned edit proposal, conflict report and reversible field migration | Snapshot and type identity |
| Runtime | Record, recover and replay 10,000 events in the CLI | Fixed event schema |
| Platforms | Publish the same acceptance corpus per backend and host | Target capabilities |
| Crude integration | A route canvas and keyboard-only route editor using recorded events | Event schema and Crude agreement |
| Performance | Reproduce the five release workloads, then isolate disk order and first-edit cost | Pinned binaries and fixtures |
| Independent evaluation | Reserve unseen tasks and precommit scoring before implementation | Trial protocol |

To select independent starting points from the repository root with Python 3,
read the backlog as data. Update the completed set only after reviewing
evidence for each prerequisite.

```python
import json
from pathlib import Path

plan = json.loads(Path('docs/oil-0.3.json').read_text())
completed = set()
for task in plan['items']:
    if task['id'] not in completed and completed.issuperset(task['requires']):
        print(task['id'], task['title'], task['start'])
```

A task’s milestone is the latest phase when it should be complete.
The dependency list determines when work can start. Keep one integration
owner for the shared compiler and seed refresh. Integrate narrow changes with their tests,
then regenerate seeds and manifests from a combined revision. Run the
[repository verifier](../scripts/verify.sh), [Pages checks](../scripts/pages.sh)
and [Crude compatibility checks](../bootstrap/tests/gallery/) on the
candidate. Keep tool-specific changes independent of the compiler when possible.

## Stretch work with separate acceptance tests

- **Parallel workers.** Execute disjoint simulation partitions on multiple
  cores and reproduce the single-worker state hash under cancellation.
- **Live reload.** Replace a Wasm view while preserving compatible state.
  A changed schema must trigger a migration or a clean refusal.
- **Browser authoring.** Use the [Wasm compiler](../bootstrap/examples/wasm-compiler/)
  to edit, check and run the demo offline. Reproduce compiler bytes and
  report unsupported host operations before launch.
- **More targets.** Prototype Windows ARM64 and a small freestanding
  RISC-V program. Advertise a target only with an execution record.

Keep stretch work off the release path until its prerequisites are
reproducible. List execution, emulation and cross-build evidence separately.
