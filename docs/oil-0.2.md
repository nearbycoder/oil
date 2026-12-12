# Oil 0.2.0 release ledger

The [v0.2.0 release notes](releases/v0.2.0.md) summarize what shipped
and how to upgrade. These six sections record the evidence and remaining
limits for each area. Each study identifies its own revision. Use the
[agent guide](../AGENTS.md) for commands and the [platform matrix](platform-bootstrap.md)
for target boundaries. A successful check cannot guarantee that system
calls will succeed or that enough memory will be available at runtime.

**The release binaries passed the [command performance requirement](../bench/agent/commands-passes/v0.2.0/).**
The five required workloads were JSON `.status == 200`, CSV
`$3+0 >= 95` and `$3 >= 95`, and allocated and apparent disk usage.
In both order-balanced runs, each paired 95% interval for Oil time minus
peer time fell below zero against Blood and native tools. The
[candidate check](../bench/agent/commands-passes/#check-a-candidate-before-tagging)
checks all five executable hashes and fails if even one required interval
touches or exceeds zero. The result is specific to this shared Linux x64
host. Oil lost the disk comparisons when it ran before the other tool.

The [native seeds](../bootstrap/SHA256SUMS) added fixed arrays and
stricter slice checks at `873b4686`, constant-index updates at `be93fe4b`,
checked runtime reads at `51c800f5` and checked updates at `9a2de405`.
The `4dc90aff` seeds added generic option fields and direct checks for
overlapping workspace writes. In `5b773234` a checked update of a named
array skips copying the array on a miss. The `3225f800` seeds follow
slice fields through record updates, track selected payloads through
`try` and keep independent alias groups separate. The `23f4159c` seeds
add optional result successes and check selected writes across helper calls.
With the `ee4b705d` seeds the [ownership suite](../bootstrap/tests/ownership-probes/)
has **zero accepted mutations** on Linux x64, emulated Linux ARM64 and
Apple silicon. The `08aa53d3` seeds also protect the **14 additional
cases** identified at `335f9f8e`. The same targets agree on all 277
programs across the three suites. This is bounded evidence. Dynamic
ranges and later commits can still escape the checks.
The default [verification script](../scripts/verify.sh) passed on a clean
Linux x64 archive of `v0.2.0`. The coverage audit found 507 default
checks, nine conditional checks and no missing required checks. Separate
runs covered both Linux compiler hosts, Windows x64 and Apple silicon.
The [guide checks](../bootstrap/tests/guide-portable/)
exercise the documented Unix and PowerShell arguments, including an
optional lookup, zero requests and a rejected division with its guard
removed. The results below identify native hosts and emulators separately.

## Changes for existing programs

* At `2e2fd1ef`, the Linux checker accepts [guarded subtraction](../bootstrap/tests/ordered-sub/)
  on two immutable unsigned locals in either arm of an order comparison.
  The [locked tile example](../bootstrap/examples/tiles/) now uses ordinary
  subtraction. [Independent tests](../bootstrap/tests/tile-project/) compare
  53,819 spans per Linux target including reversed and maximum endpoints.
  At `8c1557bd` a [strict comparison](../bootstrap/tests/order-ranges/)
  of the same two locals also proves a positive difference. A weak
  comparison still permits zero.
* [Model replays](../bootstrap/models/#keep-replays-compatible-across-fixes)
  distinguish malformed tokens from incompatible versions, actions and
  actors. Keep the default revision for compatible changes. Bump it
  explicitly when event meanings change. At `558679fc`,
  [oagent](../bootstrap/tools/oagent/#model-replay-on-linux) refuses
  model renames because a saved replay includes the name. A private
  hook can still be renamed by position. Replay a saved schedule after
  the edit because the application image omits the model runner.
* With `--strict-borrows`, a [direct call](../bootstrap/tests/borrow-conflicts/)
  can now fail when two ordinary slice arguments share an origin. If the
  helper borrows one, move writes through the other outside that loan
  or pass a distinct buffer. If a direct workspace write overlaps a
  [known byte range](../bootstrap/tests/strict-spans/), shorten the loan
  or snapshot the bytes before the write. A second descriptor over the
  same range no longer avoids the check when both spans are known.
* As of `df7a2bd4`, Linux checks `--must-use` through calls that can end the
  process. Match a pending result **before** calling an assertion or helper
  that can exit. [The wire test](../bootstrap/lib/wire/tests/bounds.oil)
  saves the checked payload before testing overlapping writes.
* Ordinary functions remain shared. The [private helper tests](../bootstrap/tests/private-functions/)
  show how two files can each declare `private fn adjust`. Pass paths to
  the self-hosted compiler. [opack](../bootstrap/tools/opack/) refuses to
  merge those files because doing so would erase the visibility boundary.
  [The tile counter](../bootstrap/examples/tiles/) uses both scopes in
  one calculation. The locked project driver keeps separate inputs even
  for focused tests. For an ambiguous private name, use a file and
  byte offset in [osession](../bootstrap/tools/osession/) or a
  file-qualified owner in [orename](../bootstrap/tools/orename/).
  Private types, module aliases and independent linking are still open.
* [Signed widths](../bootstrap/tests/signed-narrow/) express constraints.
  Use the [wire library](../bootstrap/lib/wire/) for actual packet bytes.
  An `i16` in a record occupies a full word.

## 1. A checked edit loop

A useful loop starts with [a locked project](../bootstrap/tools/oproject/).
Ask [oagent](../bootstrap/tools/oagent/) for a declaration, its callers and
tests. Review [odelta](../bootstrap/tools/odelta/) after editing. Run the
affected tests first and the complete suite before shipping.

[oeffects](../bootstrap/tools/oeffects/) and [olint](../bootstrap/tools/olint/)
now introduce the loop index and accumulator at the body of a fold even
when the initializer contains an unparenthesized conditional, match or
another fold. Names declared inside the initializer stay local to it.

The [handoff regression](../bootstrap/tests/agent-handoff/) passes a prior
full test report through repair and rename. A focused pass alone missed an
unrelated failure. [oheal](../bootstrap/tools/oheal/) accepts the previous
report with `--baseline` to detect tests lost before the new lock was made.
This compares test identities and cannot detect a weakened assertion.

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
  [Signed signature reuse](../bootstrap/tools/ocheck/) at `6736834d`
  permits unchanged `i8`, `i16`, `i32` and `i64` signatures. A new range,
  width or header still requires a fresh check. At `d9a288d1`,
  [ocheck](../bootstrap/tools/ocheck/#reusing-checked-bodies) can reuse
  fixed-array signatures after numeric edits to elements or indices.
  Changing an array length in a signature forces a full check. With `9a2de405`
  each Linux host matched 1,120 consecutive requests and 1,378 edits
  with and without statistics, including changes to all operands of
  `array_get` and `array_set`, retries and same-name helpers.
  With `e6709839`, unchanged `result<[u64; N], u64>` signatures for
  lengths 1–7 also qualify for reuse. The current Linux x64 and QEMU
  ARM64 checkers matched 1,120 consecutive comparisons and 4,727 edits
  per host in both modes at `2661a4e8`. These include 249 generic record
  edits with 83 expected rejections and 300 optional result edits with
  89 expected rejections. A function with an optional result signature
  still requires a full check. [olsp](../bootstrap/tools/olsp/) also replays
  31 generic option snapshots. At `8328c646`, [ocheck](../bootstrap/tools/ocheck/#generic-record-prefixes)
  can skip unchanged scalar functions after a numeric edit if every
  byte of the generic record prefix still matches. Changing a field
  bound or even whitespace in that prefix forces a full check.
  At `4a6730df` a literal option array length of 1–4 in a signature
  also permits reuse, with a maximum of three elements in an update
  result. Computed lengths and scalar option signatures still require
  a full check. Each Linux host matched 1,120 consecutive comparisons
  and 5,934 edits in both ordinary and statistics modes, including
  1,207 option array edits. The [strict editor session](../bootstrap/tools/olsp/)
  accepts `checked.sh SERVER CHECKER --strict-borrows`. It rechecks each
  whole snapshot, so its reuse count stays zero. The editor and a fresh
  compiler agreed on 34 edits across two buffers in each mode.
  A [second replay](../bootstrap/tools/olsp/result_options.py) covered
  41 snapshots with optional results. Both modes rejected 18 edits.
  Strict checking rejected four additional writes that overlapped
  borrowed slices selected through `try`.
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
  The [project driver](../bootstrap/tools/oproject/) at `85b4cc2e` reuses
  verified test helpers and eligible runners for the full suite. It checks
  every changed snapshot and always executes the tests. The cache can
  still cost more than a clean run for a tiny project or a changed assertion.
  In the [helper reuse study](../bench/agent/project-reuse/), the new
  cached command beat the old cached command in 179 of 180 pairs. The
  new clean command beat the new cached command in 179 pairs as well.
  All 28 accepted requests ran their tests. Ten skipped a runner build.
* At `8205ec9f` cached builds reuse a verified `opack`. The
  [locked build study](../bench/agent/project-edits/) compared 1,920
  measurements on Linux x64. The updated driver won 227 of 240 first
  cached builds after edits. A separate [build key study](../bench/agent/project-edits-next/)
  at `d2731883` hashed the snapshot and context together. Against
  `558679fc` it won 565 of 768 first requests after valid edits and 640
  of 768 after invalid edits. Valid first requests saved 0.62–0.80 ms
  by paired median but still cost 4.17–4.81 ms more than clean builds.
  Warm hits beat clean builds on Protocol and lost on Diamond. All
  empty-cache intervals included zero. Neither study timed ARM64.
  A [later study](../bench/agent/project-edits-followup/) removed two
  intermediate shell processes on a successful cache miss. It saved
  0.325 ms on the first valid request by paired median across 768 pairs.
  Four of eight individual intervals excluded zero. Clean builds still
  led by 3.80–4.96 ms per case on this shared Linux x64 host.
  A [single copy of the compiler and candidate helpers](../bench/agent/project-edits-driver/)
  at `856a35d9` saved another 0.420 ms on first valid requests by paired
  median (95% interval 0.277–0.569 ms, 469 wins in 768 pairs). Clean
  builds still led by 3.92–5.40 ms per case on that host.
  The [image measurement change](../bench/agent/project-edits-tail/)
  at `70cca826` saved a further 0.110 ms across first valid requests
  (95% interval 0.019–0.197 ms, 415 wins in 768 pairs). Each individual
  edit interval included zero. Clean builds saved 0.316 ms, so the
  median penalty for the first cached request grew from 4.012 to
  4.226 ms. Only Linux x64 was timed.
  At `5282f1ba`, comparing a baseline reuses the freshly parsed test
  declarations. The counter project now makes two suite calls instead
  of three on a guarded success. A missing test stops the run before
  execution. The [Apple silicon project suite](../bootstrap/targets/macos/tests/projects/)
  repeated the baseline and cache recovery checks on hardware.
* The [cache recovery tests](../bootstrap/tests/project-cache-replay/)
  on Linux x64 and emulated ARM64 compared fresh builds with retries
  after interrupted helper, runner and image publication. A moved test
  still failed its baseline. Stale permissive entries could not hide a
  dropped result or a borrow conflict under the stricter flags. These
  tests cover process interruption. Filesystem crashes remain untested.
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
  At `47ba5369`, [orepair](../bootstrap/tools/orepair/#supported-repairs-and-limits)
  can check signed and scalar option parameters before the argument
  being repaired. With `13f90ba2`, a fixed array or a checked array
  result can also come first. Write the length as one digit, 1–8 for
  a bare array or 1–7 for an array in a result. Padded or computed
  lengths stop the edit. At `64919692`, records can precede the target
  if their type arguments bind every function type variable. The repair
  still unquotes only boolean and unsigned literals with an explicit
  unbounded scalar target.
* Follow a [locked repair](../bootstrap/examples/agent-cycle/) from
  diagnostics through verification. [orename](../bootstrap/tools/orename/)
  can plan a field or local rename and verify the inverse.
  [oagent](../bootstrap/tools/oagent/) checks test membership in both
  directions before publishing an edit. It rejects promoted private test
  helpers and same-count swaps even when all remaining tests pass. It
  checks the file and test name. Moving one test between files stopped a
  [private helper rename](../bootstrap/tools/oagent/) even with four
  passing tests and identical application binaries. Changes to assertions
  still need review.
  For recursion,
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
  to distinguish revisions with the same token layout. In the
  [two-file example](../bootstrap/examples/compact-issue/) at `55af12ce`,
  use the diagnostic's file and local byte 141 to find the invalid
  `grams` in `parcels.oil`. Original byte 211 and combined byte 353
  [match a fresh check](../bootstrap/examples/compact-issue/expected.json).
  A stale source digest or a separator between tokens yields no location.
  At `ce8388ed`, `ounmap --all` can translate a single-file report with
  up to 32 diagnostics in compiler order. The report contains no digest.
  Regenerate it alongside the map to rule out stale diagnostic positions.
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
  The collector includes startup in the deadline and pins the imported
  trial helper. An [observer export](../bench/agent/external/observer.md)
  carries exact answer and case bytes for independent execution.
  [Cost reports](../bench/agent/external/costs.md) distinguish missing
  measurements from zero tokens or zero elapsed time. The 59 offline
  tests cover this process. Only synthetic data has been scored. Independent tasks, external model
  submissions and trusted execution logs are still needed.

At `763d165e` the [project driver](../bootstrap/tools/oproject/#directory-creation-during-edits)
skips redundant directory creation during snapshot extraction. Source
directory processes fell from three to one for Tiles and from 32 to two
for a two-directory fixture. Reports, cache decisions and program bytes
agreed across three repeats. Flat projects and build hits saved no
processes. These counts do not measure latency. Both Linux hosts passed
the [cache replay](../bootstrap/tests/project-cache-replay/), including
changed test membership and interrupted writes.

**Remaining work.** Make the first cached build after a transitive
change faster than a clean build. Repeat the cold and warm comparisons
on larger projects, including renamed tests and failed edits.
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

The [constant folding tests](../bootstrap/tests/constant-folding/) compare
seven programs with literal replacements and check 280 rejections. At
`b1a49514`, both Linux seeds proved exact return values for 468 small
unsigned expressions as named constants and only 297 inline. For example,
the checker rejected `1/(3%2)` for possible division by zero. At
`d55ba3ef`, both Linux seeds proved all 468 inline expressions, including
this one. Both operands must have exact bounds and pass the ordinary
arithmetic checks. Their runtime effects still run in source order.
The [reference checker](../tests/reference_exact.rs), both [Wasm modes](../bootstrap/targets/wasm/)
and the [Windows generator](../bootstrap/targets/windows/) also proved
all 468 valid cases and rejected all 44 invalid small pairs.

[Scalar options](../bootstrap/tests/option/) cover unsigned words, booleans
and bytes. With `90b6e9ec` the native compiler can also store each in
a [record field](../bootstrap/tests/record-options/). The field counts as
two words of eight. Constructors and updates can infer the type of `none`.
All 79 mixed-width layouts passed on Linux x64 and emulated ARM64.
Linux, Apple silicon, Windows x64 and both Wasm modes accept
`record Box<T>(item:option<T>);`
when `T` resolves to `u64`, `bool` or `bytes`. Each Linux host matched
[81 substitutions](../bootstrap/tests/generic-options/) to the concrete
layouts byte for byte and rejected 41 invalid cases. The four-station
[reading cache](../bootstrap/examples/reading-cache/) checked 2,096
batches and ten usage errors on each target. A generic function still
cannot take `option<T>` or an unconstrained `Box<T>` of this form.
Nested options and generic record payloads in results remain open.

For a lookup that can fail or return nothing, use
[`result<option<u64>, u64>`](../bootstrap/tests/result-options/).
A successful `try` leaves the option intact. The [gauge log](../bootstrap/examples/gauge-log/)
keeps a blank row distinct from zero and reports the first bad byte.
The option can also hold `bool` or `bytes`. Only a plain `u64` error is
supported. At `8764281d`, the [shared checks](../bootstrap/tests/result-option-cross/)
ran 60 programs and verified 209 rejections across Linux x64, QEMU
ARM64, the Darwin adapter, Wine and both Wasm modes in Node.

The [shared generic tests](../bootstrap/tests/generic-cross/) at `8764281d`
ran 48 programs across six targets. All 24 generic and concrete pairs
produced identical images within each target. All 78 invalid builds
agreed on the diagnostic message and byte. Wasm ran in Node, PE in Wine
and Darwin through the Linux ARM64 adapter. The [bike station board](../bootstrap/examples/status-board/) uses the
same layout for availability and bike counts. The [telemetry example](../bootstrap/examples/telemetry-window/)
checks 729 combinations of absent and present readings in a three-second
window. The [reference checker](language-gaps.md#two-compilers-different-contracts)
accepts concrete fields.
The reference accepts a record of nine scalar fields. The Linux compiler
limits a record to eight physical words.

[Native fixed arrays](../bootstrap/tests/native-arrays/) at `5f4e01f9`
hold one to eight immutable `u64` values on Linux and Apple silicon.
Length is part of the type. Lengths and zero-based bracket indices accept
literals, module constants and checked constant arithmetic. Each read
has the full `u64` range. Internal calls
and folds preserve arrays within the 16 argument words and 64 live slots.
Each Linux compiler rebuilt both targets, ran three programs in three
modes, matched all 36 slots against records and checked 70 rejections.
Array fields, nested arrays, generic substitutions and
exported array signatures remain unsupported.

At `ddc5c87d`, [`array_with(a, K, value)`](../bootstrap/tests/array-with/)
returns a copy with one constant slot replaced. The original and its
aliases retain their values. Both Linux compilers checked all 36 updates
and 54 rejections and ran nine programs in three modes. The
[eight-LED example](../bootstrap/examples/array-kernel/) passes a whole
array between frames. Each Linux target matched 268 ten-frame runs
and rejected six invalid inputs.

[`array_get(a, i)`](../bootstrap/tests/array-get/) accepts a runtime
`u64` index. It returns `ok(value)` or `err(i)`, including the maximum
`u64` on either path. Both Linux compilers at `51c800f5` ran ten programs
in three build modes, compared all 36 positions against lowered Oil and
checked 45 rejections. The [binary event counter](../bootstrap/examples/event-counts/)
matched 269 streams per CPU, two bytewise pipes and I/O failures.
Both Wasm modes added checked reads at `35d2c677`. Windows added them
at `95829677`. The [shared fixture](../bootstrap/tests/portable/indexed.oil)
checks evaluation order, a nested read, early exit and full-width tags.

[`array_set(a, i, x)`](../bootstrap/tests/array-set/) returns
`result<[u64; N], u64>` for one to seven words. The tag occupies
the eighth word at the limit. A miss evaluates the replacement, returns
the full index and leaves the original unchanged. At `9a2de405` each
Linux compiler checked 28 positions and 74 rejections, and ran ten
programs in three modes. The [seat map](../bootstrap/examples/seat-map/)
matched 2,023 reservations and retries per implementation on each CPU.
The [cross-target test](../bootstrap/tests/array-set-cross/) ran 77 programs
and checked 384 failed builds across Linux x64, QEMU ARM64, both Wasm
modes and Windows under Wine. It also checked 29 lowering rejections.

Both [Wasm modes](../bootstrap/targets/wasm/#fixed-arrays) added literals
and constant reads at `5296a5c0` and `array_with` at `655d6765`. The
[shared tests](../bootstrap/targets/wasm/verify-arrays.mjs) covered
all 36 positions and matched native messages and byte offsets for 67
of 70 read and literal rejections and 52 of 54 update rejections.
Wasm rejects generic or borrow syntax earlier and accepts unused
result bindings that native `--must-use` rejects. The Wasm examples
replace the callback with a direct call.

In the separate [array comparison](../bootstrap/tests/array-cross/),
the two Linux compiler hosts matched all 48 images byte for byte.
Each host ran 12 programs and checked 94 rejections per Linux
target and Wasm mode. The [Windows PE tests](../bootstrap/targets/windows/#fixed-arrays)
at `857cfe98` checked all 36 positions for reads and updates and 128
array diagnostics. The Windows compiler rebuilt all 16 array programs.

[Callbacks](../bootstrap/tests/callbacks/) take named pure functions
with fixed signatures. They cannot capture local variables. Both Linux
targets passed ten programs and 48 rejections. The [dispatch example](../bootstrap/examples/dispatch/)
uses [oprotocol](../bootstrap/tools/oprotocol/) for static protocols
and reads the bay with native `array_get`. [oarray](../bootstrap/tools/oarray/)
still supports record elements and local constant aliases for fixed
reads and `array_with`.

The [tank gauge](../bootstrap/tools/oprotocol/tanks.oprotocol) combines
signed intervals, a pure callback and a fallible protocol method. The
specializer requires exact bounds and generates ordinary Oil calls.
At `05c0f498`,
[generic implementations](../bootstrap/tools/oprotocol/tests/batches.oprotocol)
must be disjoint even for unrequested types. The tests cover all 676
ordered pairs of two-argument patterns and 256 four-argument type lists.
At `2b8f763b`, the specializer checks optional field constraints before
choosing an implementation. All 144 mixed tuples across nine
implementations passed on both Linux targets. The compiler checks the
template body only for named specializations.

Generic records currently take up to four parameters over scalar values.
Records cannot yet substitute for scalar type variables. Narrow types
constrain values while retaining the existing word representation.
[Module visibility](../bootstrap/tools/ovis/) is a separate locked-project
gate. With `--direct-imports`, every reference to another file in the
same directory needs a direct `use`. The gate checks inactive branches
as well. The compiler shares ordinary names across files and resolves private functions locally.
[Import graph tests](../bootstrap/tests/module-graph/) check that each
imported function has a complete body in its source file. Command-line
fragments can still form a single declaration. A generic parameter
cannot shadow a global type or constant declared later.

[Signed integers](../bootstrap/tests/signed-native/) support checked
`i64` intervals, arithmetic, comparisons and decimal output. The
[portable corpus](../bootstrap/tests/portable/) exercises division,
remainder, overflow, sign guards and wildcard arms across backends.
The [language probes](language-gaps.md) track differences from the
reference checker. The Linux seeds at `281d4c5a` check
[signed narrow types](../bootstrap/tests/signed-narrow/) `i8`, `i16` and
`i32` as full-word intervals.
Both Linux compilers matched 9,813 values and 140 rejected builds per
target. [Both Wasm modes](../bootstrap/targets/wasm/#signed-integers)
at `8b8dd52b` and the [Windows PE tests](../bootstrap/targets/windows/verify.py)
at `776ff012` compare output bytes with equivalent explicit `i64` ranges.
Direct signed option and result payloads, native floating-point types
and packed scalar layouts remain open.

The [telemetry example](../bootstrap/examples/telemetry/#compare-windows-with-latency-budgets)
uses two named callback policies, optional means, signed summary statistics
and a typed error when a fourth window has no corresponding budget.
The three-slot budget array requires `oarray` for its signed elements.
At `aa96812d`, [oarray](../bootstrap/tools/oarray/) can also lower
inline optional elements with unsigned, boolean or byte string values.
The tests distinguish a missing value from zero, false, an empty string
and an invalid index. The [record examples](../bootstrap/tools/oarray/records.oil)
also support checked reads and updates of nongeneric records. A value can
use eight words, and an update returning a tagged result can use seven.

At `08aa53d3`, [native option arrays](../bootstrap/tests/option-arrays/)
store one to four optional `u64`, `bool` or `bytes` values. A checked
update needs a result tag and fits up to three elements.
[Charge board](../bootstrap/examples/charge-board/) keeps a missing
reading distinct from 0% and from an invalid device index. It runs
both directly and through the lowerer. The [cross-target suite](../bootstrap/tests/option-array-cross/)
ran 57 direct programs and 36 lowered controls, checked 682 rejected
builds and matched 87 lowerer errors. Each Linux host tested all 30
slots, five lowered comparisons and 157 rejections. Fixed indices
still require checked constant expressions. Use the lowerer for local
index aliases and arrays of nongeneric records.

**Remaining work.** Pass a generic container with optional elements
through a typed result and support nested array or record fields. Exercise
private names and independently compiled consumers. Check coherent
trait resolution, signed and floating-point operations, richer patterns
and bounded compile-time evaluation on every supported target.

## 3. Errors, ownership and effects

The compiler's [`--must-use`](../bootstrap/tests/must-use/) option checks
result reads on modeled paths. A read alone cannot prove correct recovery.
[`--strict-borrows`](../bootstrap/tests/exclusive/) rejects mutations through
tracked aliases of live loans. The flags can be combined. At `9282c9be`,
[ordinary slice parameters](../bootstrap/tests/borrow-conflicts/) must
have distinct origins if the callee borrows one while it may write
through the other. Direct calls propagate this requirement through
wrappers and changing fold state. Read-only use can share a source.
Both Linux compilers checked all 120 pairs of 16 parameters, 11 accepted
cases and 20 strict rejections. At `1d6cf755` the compiler clears
loan summaries before ordering the generated model driver. The
[workspace checks](../bootstrap/tests/layout/) compare the bounds and
lifetimes of callback and loan tables that share storage.

The [view examples](../bootstrap/tests/loan-views/) cover 19 strict-only
rejections, two errors in both modes and two runnable programs. In
[one ordinary build](../bootstrap/tests/loan-views/fail/aliased_params.oil),
a borrowed view reads 55 then 60. Strict checking rejects the call.
Disjoint subslices of one origin can still conflict. Neither mode proves
safety across arena resets.

The [ownership probes](../bootstrap/tests/ownership-probes/) at
`9a2de405` show where strict checks stop. Each Linux host rejected
four alias conflicts and accepted 37 stable controls. It also accepted
46 cases in which a live view observed a mutation, 41 through raw
workspace operations and five through independent slice writers.
End the loan before reusing storage or use
[`snapshot_take_packed`](../bootstrap/lib/snapshot/) with disjoint
scratch. The snapshot checks the full reservation before copying.

The [interval suite](../bootstrap/tests/loan-intervals/) at `396d00cb`
varied the loan, destination and write width in 6,770 cases per Linux
target. On x64 and emulated ARM64, [oloan](../bootstrap/tools/oloan/)
flagged all 2,588 observed mutations and cleared all 4,182 controls.
`--strict-borrows` accepted every mutation. This test covers seven
operations at known offsets. It leaves hidden writes, partial I/O
and arena lifetimes open.

At `83ba8fc8`, [oloan](../bootstrap/tools/oloan/#limits-and-verification)
also checks transfers into cells and captured output. On the separate
46 mutation probes, it flagged 26 conflicts, reported four unknowns
and missed 16 writes across function boundaries. None of the 37 stable
controls raised a conflict. Four still required review.

With the `5b773234` compilers, [strict checks](../bootstrap/tests/strict-spans/)
rejected all **2,588** overlapping writes and accepted all **4,182**
controls in the interval suite on Linux x64 and QEMU ARM64. The direct
writer suite covered 25 operations, 112 controls, 64 strict rejections
and 64 live loans. The check depends on knowing both byte ranges.

At `4dc90aff` the broader ownership suite caught 24 of the 46
previously accepted mutations. The remaining 22 changed live bytes across
helpers, aggregate payloads, unknown offsets or captured writes. The
four alias rejections and 37 stable controls held. After adding helper
analysis in `ed94b6f0`, oloan classified the original 46 mutations as
39 conflicts and seven unknowns. Of the stable controls it classified
30 as clear and seven as unknown. Use `--deny-unknown` to require review
of uncertain cases. A successful compiler check alone cannot guarantee
that a borrowed view stays unchanged.

At `3225f800` the [record tests](../bootstrap/tests/loan-records/) ran
174 ordinary programs on each Linux target. Strict checking rejected
all 82 previously missed mutations and both required conflicts. All 90
stable controls passed, including a replacement that left the borrowed
field untouched. The [field probes](../bootstrap/tests/field-spans/)
cover independent alias groups, `try` and both arms of a result. The
[literal tests](../bootstrap/tests/loan-literals/) verified 34 executions
and 14 strict rejections per target on Linux and adapted Darwin. The
compiler follows the decoded length through parentheses and immutable
local copies. Branches and calls can still hide the length.

The broader ownership suite still found 22 mutations that passed the
compiler at `3225f800`. With the [oloan changes](../bootstrap/tools/oloan/)
in `fb118fbe`, the separate tool flagged all 46 original mutations and
four tracked conflicts. It cleared all 37 stable controls. These tests
include a non-exported helper called only from `main`. Multiple callers,
opaque payloads and exhausted analysis storage can still yield unknowns.

At `23f4159c` the [helper checker](../bootstrap/tests/helper-loans/)
can follow one straight-line store across direct calls. On both Linux
targets it rejected 2,108 actual overlaps and passed 3,012 stable
traces. The [independent checks](../bootstrap/tests/helper-overlap/)
confirmed ten protections and 12 stable cases. In the broader
[ownership suite](../bootstrap/tests/ownership-probes/), that revision
rejected 39 of 46 mutations. The remaining seven still reproduced at
`ce202e53` on Linux x64, QEMU ARM64 and an Apple silicon Mac.

At `ee4b705d`, all three hosts rejected **46 mutations and four tracked
conflicts** under `--strict-borrows` and executed all **37 stable controls**.
All 87 ordinary programs still ran. For each Linux target the x64 compiler
reproduced all 87 ordinary executables from `ce202e53` byte for byte.
The integrated verifier now requires `--exact`. It also checks the seven
cases together in both file orders with `--all`.

The rerun at `66b949f3` used the same 87 source programs as `ce202e53`.
Exactly the seven decisions below changed. Fresh builds and checked-in seeds
passed `bootstrap/tests/ownership-probes/verify.sh --both --exact`
on Linux x64 and QEMU ARM64. Apple silicon ran the same matrix natively.
All three hosts agreed on the changed bytes, diagnostic messages and offsets.

| New diagnostic site | What the checker now follows |
| --- | --- |
| `capture_end`, two cases | The cells written by a [local stdout capture](../bootstrap/tests/capture-loans/), including zero padding |
| `run` | The [unconditional first handler](../bootstrap/tests/deferred-loans/) of a deferred plan |
| `poke`, three cases | A [record field](../bootstrap/tests/record-positions/) holding the destination, an [enum wrapper](../bootstrap/tests/wrapped-loans/) returning the view, and a [guard](../bootstrap/tests/guard-loans/) consuming the position |
| `edit` | A [result-carried slice](../bootstrap/tests/pair-spans/) covering the same byte as an independently created view |

The [editor replay](../bootstrap/tools/olsp/) checked all seven edits
and repairs on two documents in UTF-8, UTF-16 and UTF-32. Both Linux
hosts matched fresh compiler diagnostics. The separate [oloan](../bootstrap/tools/oloan/)
checker reported 50 conflicts and 37 clear cases, with no unknowns in
this suite.

### Fourteen additional strict checks

The three suites below ran with `--exact` at `08aa53d3` on Linux x64,
QEMU ARM64 and Apple silicon. All 277 ordinary programs ran. On each
Linux target the x64 compiler produced byte-identical ordinary
executables and maps compared with `335f9f8e`. Exactly 14 strict decisions
changed. The [coverage audit](../bootstrap/tests/coverage-audit/) requires
the flag to reach all three runners.

| Suite | Ordinary programs | Stable controls | Previously rejected | Additional rejections |
|---|---:|---:|---:|---:|
| [Ownership](../bootstrap/tests/ownership-probes/) | 87 | 37 | 50 | 0 |
| [Helper chains](../bootstrap/tests/helper-chains/) | 78 | 41 | 35 | 2 |
| [Capture boundaries](../bootstrap/tests/capture-edge/) | 112 | 55 | 45 | 12 |

* [Two stores](../bootstrap/tests/helper-stores/) expose the second write
  in `multi.13`. [Immutable address aliases](../bootstrap/tests/helper-alias/)
  preserve the destination of `local-alias.14`. Each Linux host also
  tested 5,120 second-store intervals and 5,795 alias intervals.
* [Five value cases](../bootstrap/tests/capture-values/) use known packed
  bytes to select lengths, destinations and capacities. [Three flow cases](../bootstrap/tests/capture-flow/)
  cover a condition, an arm and a fixed loop.
* [Two output cases](../bootstrap/tests/capture-output/) count direct
  and deferred stdout. [Two helper-owned captures](../bootstrap/tests/capture-helpers/)
  commit through a caller's loan or borrowed argument.
  The [relay suite](../bootstrap/tests/capture-relay/) separately tests
  helpers that end a capture opened by the caller.
* [Byte lengths](../bootstrap/tests/loan-literals/) also survive a branch
  when both arms agree. Linux x64, emulated ARM64 and adapted Darwin
  each passed 37 executions and 16 exact rejections.

The checker retains three recent byte stores, one eligible initialization
loop, up to two fixed-width helper writes and one helper-owned commit.
With an unknown condition it can keep the longer possible output. This
can reject a shorter execution or miss a shorter commit when the longer
one overflows. General lifetimes, dynamic bounds, interrupted loops and
later writes remain open. In particular, `dynamic-start` and
`dynamic-capacity` in the literal tests still change borrowed bytes.

[oproject](../bootstrap/tools/oproject/) carries both choices through
its caches. In the [result-use matrix](../bootstrap/tests/obligations/),
846 functions passed and 1,678 failed as expected with either borrow
setting. Four historical false positives now pass the exact checks,
including a direct enum constructor and a zero-trip fold. Immutable
aliases retain known enum tags when all reachable arms agree. A changing
fold or a call returning an enum leaves the tag unknown.

[Execution traces](../bootstrap/tests/result-paths/) at `2e2fd1ef`
agreed with `--must-use` on 456 functions, with 8,269 executions on
each Linux target. The original missed drop through an exiting helper
and extra rejection through a generic identity now have required tests.
The compiler summarizes exit and return paths for the first boolean,
option or result parameter. It can lose correlations among arguments.
The guard test now follows a known boolean enum payload across aliases.
The former [fold outcome](../bootstrap/tests/fold-truth/) and
[loop index](../bootstrap/tests/index-reads/) discrepancies now pass
the required suite. These proofs cover invariant boolean outcomes and
specific guaranteed indices. General loop reasoning remains open.

[oguard](../bootstrap/tools/oguard/) and [olint](../bootstrap/tools/olint/)
can flag lost errors. [oloan](../bootstrap/tools/oloan/) can trace overlapping
writes through aliases of borrowed slices. Its unknown cases need review.
[oresource](../bootstrap/tools/oresource/) checks arena, owned and region
handles for stale uses after resets or release. At `be265c92` its
[contract table](../bootstrap/tools/oresource/model.oil) recognizes the
revised ownership helpers. Unknown paths still require review.

On both Linux targets [oguard](../bootstrap/tools/oguard/#native-arrays)
matched `--must-use` on 456 functions, 233 boolean folds and 58
loop index programs. It also checked 24 array evaluation orders. Every
literal element runs, even if a read selects another slot. The whole
receiver of `array_with` runs before its replacement. The effect, lint,
loan and resource tools follow calls inside these expressions. An array
read used as a slice offset can still cause a conservative conflict.
`oresource` reports an unknown handle for a key read from an array.

[oeffects](../bootstrap/tools/oeffects/) traces inferred capabilities
through a closed bundle. At `288faf95`,
[`oeffects --diff`](../bootstrap/tools/oeffects/#gate-an-edit-against-a-prior-snapshot)
compares declared and inferred permissions per public function across
two bundles without imports. A helper that starts reading stdin can
fail the gate even when both versions compile with identical declarations.
The tests compare up to 16,384 exports per side. A changed call chain
alone passes. These gates are opt-in.

[Generational storage](../bootstrap/lib/owned/) and
[task cleanup](../bootstrap/lib/tasks/) check resource protocols at runtime.
At `5bea2ec3`, `own_finish` and `own_scope_finish` preserve the operation's
tag and full 64-bit payload on successful cleanup. A cleanup error takes
precedence. [Five mutations](../bootstrap/lib/owned/#verify) compile
with both policies and fail runtime assertions.

The [Linux session helper](../bootstrap/lib/session/) shares one deadline
across accept, receive and reply and reports cleanup failures separately.
This covers one framed request on a private local stream.
The [cooperative scheduler](../bootstrap/lib/schedule/) can cancel a
group in cutoff order. It reports each job's cleanup outcome separately.
The scheduler and task libraries consume the supplied outcome before
attempting fallible delivery. The complete suites pass with both policies.
The [group cancellation example](../bootstrap/examples/cancel-group/)
at `360d116a` simulates five batches, including empty and partial setup
failures. It checks 26 joins and 49 handle retirements, including one
loan ended early. The caller handles retries and resources
outside the scope. Cleanup cannot run after a trap or process exit.

At `44771c4a` an [independent model](../bootstrap/tests/task-retirement/)
matched 758 traces per Linux target. Each target ran 11,766 polls and saw
1,404 joins across success, failure, timeout and cancellation. Cleanup
retired 4,356 handles and callers ended 56 loans early. In 96 traces,
112 owners remained blocked at the retry limit. Matching runs released
the readers late and completed cleanup. The tests use simulated ticks.
They cannot establish eventual cleanup if a reader never releases its loan.

The [live deadline suite](../bootstrap/tests/live-deadlines/) repeats
eight traces on each Linux target using the host monotonic clock and a
fixed-tick control. Each run saw 16 outcomes across success, failure,
timeout and cancellation, 12 joins and 28 visible handle retirements.
Four owners stayed blocked until readers released them. All four
allocations could then be reused. Public observations cannot count
redundant internal cleanup calls that leave no trace.

The [framed reader tests](../bootstrap/tests/frame-deadlines/) cover
107 scripted traces, 214 joins and 107 successful storage refills per
Linux target. A separate five-millisecond timeout used the live monotonic
clock and resumed a partial frame. The arrivals were scripted. A second
[pipe test](../bootstrap/tests/frame-pipes/) used 80 nonblocking Linux
pipes per target, with real reads, EOF and deadlines. It checked 273 joins,
32 stops and 14 recoverable rejections. The driver controlled the
fragment boundaries and when each writer closed.

**Remaining work.** Reject dropped results, escaping references,
write conflicts and use after reset in the compiler, including through
calls. Check the internal release count at real deadlines. Require a
bounded response when a reader never releases a loan.

## 4. Compiler and runtime performance

The [optional result comparison](../bench/agent/optional-results/) at
`86f9d878` measured two programs returning an option directly or in a
record. Direct returns saved 4–8 bytes on x64 and 16–40 on ARM64.
On Linux x64 the alerts program took **4.32–4.72% longer** across two
configurations in 64 paired runs and 32 fresh pairs. Gauge log's intervals
included zero. Changing function order reduced the alerts difference.
These are whole-program timings on a shared host. QEMU verified ARM64
output only.

At `69977683` the [checked-read study](../bench/agent/array-reads/)
compared native `array_get` with the same programs lowered by `oarray`.
The fare calculation with 62 hits in 64 requests took 2.68% longer
over 64 pairs and 3.30% longer in a fresh 32-pair run. The other five
traces took less time in both runs. Native builds saved 5.33–8.11%
against already lowered source and over 94% when counting the separate
lowering step. Timings cover whole programs on one shared Linux x64
host. Both Linux targets matched the independent oracle on all six
traces and 89 individual requests. ARM64 ran under QEMU.

[Direct reads](../bootstrap/tests/array-local/) at `65e192ea` avoid
copying a named local or parameter to the expression stack. The
[repeat study](../bench/agent/array-reads-next/) checked executable
identity with the combined compiler. The previous native fares case
took 2.84% and 3.47% longer than lowered Oil. Direct reads took 3.45%
and 3.23% less time than lowered Oil, and 5.81% and 6.06% less than
the previous native implementation in separate pairs. All six traces
improved against both controls in both runs. Timings cover these
specific programs on Linux x64. Computed receivers still use the stack.

The [first checked-update study](../bench/agent/array-updates/) found
four of eight native traces slower than the `oarray` versions in both
runs. At `7edde802`, `array_set` evaluates the index and replacement
before copying a named array, and skips the copy on a miss. The
[repeat study](../bench/agent/array-updates-next/) used the compiler
bytes in `5b773234`. In 64 paired runs and 32 fresh pairs, all eight
runtime medians fell against the previous implementation. Seven
improvements held in both runs with simultaneous 95% intervals.
The mixed roster took 13.75% and 13.64% less time. Spread, hot and
mixed pulses still took 2.57–10.10% longer than lowered Oil. Build
intervals against the old compiler included zero. Each form passed
eight traces and 619 additional probes per target. Only Linux x64
was timed, on shared hardware.

A [separate experimental change](../bench/agent/array-hotspots/) to
`3225f800` returned arrays directly from a match arm. On shared Linux
x64 it cut spread time by 5.20% and 5.77% in two runs. Spread still
took 3.81% and 4.13% longer than lowered Oil. Mixed pulses moved ahead
of lowering by 8.63% and 9.04%. The hot repeat interval against lowering
included zero. The distributed compilers do not contain that patch.

[Exact loan checks](../bench/agent/checker-spans/) also cost compile
time. Comparing `bdf6d0c0` with `9b8bc89a` on shared Linux x64, checking
4,800 direct writes took roughly 5% longer without a live loan, 23%
longer with one and 30% longer with 60. Steady builds of real programs took
0.84–3.47% longer. This revision range includes generic option changes.
The study measured earlier compiler revisions under variable load.

A [follow-up](../bench/agent/checker-spans-next/) compared `cf78e59a`
with both earlier compilers on shared Linux x64. Across 64 pairs and
a fresh 32-pair repeat, steady checks with one or 60 live loans took
10.29–11.49% less time than at `7dd04cad`. They still took 7.89–8.10%
longer with one loan and 14.47–14.72% longer with 60 than at `bdf6d0c0`.
These timings predate the field checks in the current seeds.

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

The [record checker study](../bench/agent/record-cost/) used temporary
compilers from `32929a89`. Against `1e15b7d9`, the 201-pair run cut
record build time by 9.30% targeting x64 and 9.33% targeting ARM64.
Even identical copies of the baseline showed six apparent slowdowns
in 40 comparisons.

At `b1a49514`, compiling records for x64 improved against `1462112e`
by 4.46% on the [first run](../bench/agent/recovery/record-checks-first.md)
and 8.30% on the [repeat](../bench/agent/recovery/record-checks.md).
Nine other builds slowed on the first run and improved on the repeat.
All 34 jobs improved against `15cafea7` in both runs. The published
charts keep both sets of samples separate. This tests fixed inputs
on one shared host and predates the signed-width compiler.

In [two follow-ups](../bench/agent/placement/) at `aafc9f54`, the
`b1a49514` copy with the most L1 instruction-cache misses in each run
took longer than `1462112e` to build ofd and ojq. The test requested
that Linux discard cached pages, then warmed the same file again.
Both builds became faster than the baseline. The compiler bytes stayed
fixed. The study selected extreme cases. The cause of the earlier
reversals remains unknown.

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

The [oawk regex study](../bench/updates/oawk-starts/) compared `e6d51ff8`
with `35540f85` on 50 cases. Grouping 8,000 log rows filtered by
`^ERROR|timeout` fell from 42.348 to 3.474 ms, ahead of GNU awk and
bawk in all 51 rounds. Across the suite, 25 paired intervals favored
the change, 22 favored the baseline and three included zero. Unfiltered
grouping slowed 4.19%. Three bawk cases failed output or status checks
and have no timings.

The [ojq comparison study](../bench/updates/ojq-compare/) used `35540f85`
and `88d315f9`. Nine single-value filters improved by 29.76–60.30%.
jq and bjq still won every one of those 279 pairs. Across all 27 cases,
ojq won 524 of 837 pairs against earlier Oil, 341 against jq and 159
against bjq. The literal control slowed 3.89%. Both command studies
timed Linux x64 and checked Oil output on emulated ARM64.

[Literal branches](../bench/updates/oawk-literals/) at `1395758a`
improved 48 of 50 oawk workloads by paired interval. On the
three-alternative grouping input, oawk ran in 2.527 ms, gawk in
3.177 ms and bawk in 1.237 ms. The repeat preserved that ordering.
The [JSON scanner](../bench/updates/ojq-scan/) at `2d4cf143` improved
26 of 35 workloads by paired interval. The nine direct comparisons still
lost every round to jq and bjq. Two CSV pilots regressed. The larger
study did not resolve the difference. These samples predate the
direct field and subscript optimization at `abaff72f`.

The [grouped regex replay](../bench/updates/oawk-groups-next/) tested
`8691a458` against its parent with the same `480db0b7` seed. Six paired
intervals favored the update, four favored the baseline and two included
zero. oawk had lower medians than GNU awk on 4 of 12 workloads and
bawk on 3 of 11. The case-insensitive Blood result differed and was
excluded. The [field array study](../bench/updates/ojq-field-next/)
showed lower medians than the prior ojq on all six targeted filters.
jq still led all six. One comparison control regressed on the repeat.
The 41-case replay also reports a separate optional-access discrepancy.
Later [selector tests](../bootstrap/tools/ojq/tests/compatibility.py)
check the corrected error scope and stream order. A narrower
[Linux x64 study](../bench/agent/select-followup/) lowered the median for
`select(.ok) | .user.name` from 35.45 to 1.06 ms over 31 pairs.
Changing layouts, names and paths were inconclusive.

The [callback study](../bench/agent/guard-cost/) found an 8–9% slowdown
from `480db0b7` to `2e2fd1ef` on a project with one callback and 768
forward calls. Both targets were built on x64. Direct calls and the
same source ordered by dependency avoided the regression.

The [follow-up](../bench/agent/guard-followup/) tested temporary Linux
compilers on x64 before the array and loan changes. At `1a5e81f1` the
compiler skips scope tracking in short bodies with no possible callback
receiver. Against `f282dda1`, steady build time for the same project
fell 13.48–13.87% across two runs and both targets. All 256 copy pairs
favored the change and every output image matched. Direct calls,
dependency-ordered source and Oil itself took 0.40–0.86% longer.
A separate comparison against `65061691`, before lexical callback
tracking, measured a 5.82% improvement for x64 output and 6.42% for
ARM64 output. The refreshed seeds were outside this study.

Three [hosted Linux x64 runs](../bench/#general-commands) at `d3b55c5d`
recorded lower Oil wall medians in 33 of 33 comparisons with Blood and
32 of 33 with native tools. The exception against GNU du was inconclusive.
The [third run](../bench/results/command-gaps.md) crossed the 5% slowdown
threshold on nine workloads against the previous study. Load varied
sharply and file discovery used one worker throughout.

In three [freestanding runs](../bench/#self-hosted-tools-on-linux-x64)
at `caa5c363`, Oil won 942 of 1,023 pairs against Blood and 979 against
native tools. The paired intervals favored Oil in 65 of 66 comparisons.
Apparent disk usage against GNU du was inconclusive in run three.
All eleven Oil wall medians in that run rose against the earlier study.

In [two later runs](../bench/agent/commands-current/) at `7dd04cad`,
Oil had lower median elapsed time, CPU time and peak RSS on all eleven
tasks in both runs. Oil won 649 of 682 elapsed-time pairs against Blood
and 665 against the native tools. All 44 individual paired intervals
favored Oil. The ojq binary was larger than jq. These runs used the
same shuffle on shared x64 hardware and warm tmpfs. The Oil medians for
sparse counting, listing all files and allocated disk usage more than
doubled on the second run. The peers also slowed. The measurements do
not isolate compiler improvements or cover the latest seeds.

The [nine-workload comparison](../bench/agent/commands-options/) at
`6166a08f` repeated five commands and varied JSON and CSV expressions.
It also exposed discarded results in ogrep and odu. At `eb9798d1`,
ogrep checks the matched span before using replayed captures. Its final
error message is best effort when it is already exiting with status 2.
odu now exits 1 if it cannot write a diagnostic, even for a warning.
Both tools passed their command suites on Linux x64 and QEMU ARM64.

In [two fresh runs](../bench/agent/commands-checked/) all five commands
built with both strict flags and matched their default images. The two
runs recorded 1,944 timed launches on shared Linux x64 CPU 9. Oil won
all 72 rounds against each peer for sparse counting and JSON field
reads. It lost all 72 against each for JSON comparison and CSV arithmetic.
The latter took about 33 ms versus 3 ms for bawk and 6.5 ms for GNU awk.
All eight disk usage intervals included zero. Inputs were warm and other
tests ran concurrently. These timings cover whole programs.

At `47016264`, [two new runs](../bench/agent/commands-passes/nine/results.md)
used the same commands, peers and inputs, with 360 rounds each. All
20 required paired intervals favored Oil. The JSON reader now replays
numeric comparisons on validated input shapes. Both CSV filters share
the same packed scanner but preserve different conversions for fields
such as `3kg`. Median JSON comparison time was 1.66 ms in both runs.
CSV arithmetic took 1.15 ms in each. Oil also beat bawk in 717 of 720
rounds on the simpler filter.

For compact listings, odu checks the path limit once per eligible batch.
The [order splits](../bench/agent/commands-passes/nine/orders.md) still
showed a disadvantage when Oil ran before GNU du. The paired median was
0.84–1.01 ms slower in that order and 2.11–2.34 ms faster in reverse.
Both modes favored Oil overall against both peers. The longer runs
cannot establish how much the walker edit contributed.

The other four workloads and [six larger stream controls](../bench/agent/commands-passes/streams/results.md)
also favored Oil against both peers in both runs. The 15 workloads
produced 12,467 winning pairs, 1,357 losses and no ties. Individual
intervals assume independent pairs and have no adjustment for multiple
comparisons. Timing was on shared Linux x64 CPU 9 only.

Updating the version text changed the ojq, oawk and odu binaries at
`3e9796e3`. The [release runs](../bench/agent/commands-passes/v0.2.0/)
repeated the same protocol with the new images. Oil won 12,425 pairs
and lost 1,399, with no ties. All 20 required and 40 control intervals
favored Oil. In the [launch-order breakdown](../bench/agent/commands-passes/v0.2.0/nine/orders.md),
all eight earlier disk intervals favored the other tool and all eight
later ones favored Oil.

Two follow-ups paired the `e3054759` and `caa5c363` builds on warm inputs.
The [stream repeat](../bench/agent/stream-controls/) used 256 pairs per
workload. CSV summation slowed 0.71%, losing 176 pairs. TSV summation
and both JSON queries improved. The three searches were inconclusive.
For [directory walks](../bench/agent/walk-controls/) on tmpfs and Btrfs,
all eight intervals included zero across 1,024 pairs. These comparisons
cover whole builds on shared Linux x64 hardware.

In [two physical Apple M6 runs](../bench/agent/apple-tools/) at
`fbf7c9ff`, eight commands ran 17 workloads against macOS tools.
Oil had lower medians on 14 workloads in each run. Reading the last
1,000 lines, selecting fields and filtering JSON were slower. Each run
used 31 pairs per workload. There was no Blood executable for this host.
The [updated comparison](../bench/agent/apple-tools/updated.md) and
[repeat](../bench/agent/apple-tools/updated-repeat.md) at `e19e7308`
favored Oil on 16 of 17 paired workloads. The last 1,000 lines had
an inconclusive interval in each run.

The [19-workload runs](../bench/agent/apple-tools/#adding-line-and-byte-counts)
added line and byte counts. At `6a275ad8`, counting bytes took 13.20%
and 17.61% longer than macOS `wc`. At `d4287493`, both
[follow-ups](../bench/agent/apple-tools/#counting-bytes-from-the-open-descriptor)
still favored the system command, by 5.02% and 5.46% of its runtime.
Oil was faster on 17 workloads in each run. Tail remained inconclusive.
The [site](https://nearbycoder.github.io/oil/?suite=apple#benchmarks)
keeps the earlier results alongside the current comparisons.

In the [million-entry study](../bench/agent/million-walk/), freestanding
ofd used 562 KiB peak RSS at the median and returned the first full
listing path in 0.575 ms. For a sparse search it buffered results for
91.177 ms of the 91.259 ms walk. These are warm Linux x64 measurements.
On a [separate 64,000-entry tree](../bench/agent/ofd-latency/),
`ofd --stream` cut the median wait for the first sparse match from
4.408 to 0.209 ms across 16 pairs. Completion time was inconclusive.
Only the first record is flushed immediately.

Separately, [hosted ofd](../tools/ofd/README.md#directory-workers)
at `68d4afe5` can search directories with up to eight workers. Tests
compare result sets at one, two and eight workers. Command execution
stays serial and parallel discovery order can vary.

**Remaining work.** Repeat matched builds on newer commits with
independent compiler copies. Separate cold and warm costs and preserve
the slow cases. Compare every available Blood and native competitor
using identical inputs, verified output, paired order and uncertainty.
Repeat the full general-command matrix on physical ARM64.

## 5. Tools, libraries and platforms

The [agent profile](../bootstrap/agent/profile/) command `profile language`
describes driver arguments, checked constants, fixed arrays, optional
elements and result limits. At `90575699` Linux x64 and QEMU ARM64 each
ran 48 examples and rejected 236. Both Wasm modes each ran 38 and
rejected 223. Rust ran five and rejected 22. The Windows profile checked
40 builds and 220 rejections, and Darwin checked 40 builds and 228
rejections by cross-compilation. All 103 builtin signatures remain
unchanged.

The [frame library](../bootstrap/lib/frames/) reads big-endian length
prefixes through a borrowed slice and returns the next offset. Separate
writers handle disjoint buffers and in-place movement. Tests include
all 260 incomplete prefixes and 1,183 overlapping layouts.
The incremental reader distinguishes a partial frame, a complete frame
and a truncated stream at EOF. On Linux, [`frame_next`](../bootstrap/lib/frames/input.oil)
reads one frame from stdin. It returns `ok(some(0))` for an empty frame,
`ok(none)` for clean EOF and an error for truncation. The caller reserves
two cells and space for a complete wire frame. The reader can block.
On both Linux targets, the [resume test](../bootstrap/tests/frame-resume/)
ran 4,365 calls across two pipes including 1,469 retries after EAGAIN,
524 partial ends of input and 1,315 deliveries. It checked both readers
and every interior split of a 260-byte frame.
[Packet log](../bootstrap/examples/packet-log/)
combines signed decoding and arrays of records to apply a whole batch
of clock corrections or preserve the previous state. The
[controller filter](../bootstrap/examples/framed-recovery/) handles a
failed sample without committing the rest of its message, then accepts
a retry on the same stream.

[Linux address maps](../bootstrap/tools/oaddr/) translate a program counter
to its source. Use `--break PATH LINE[:COLUMN]` for the reverse lookup.
It requires the source list, image and expected snapshot.
For the adjacent instructions in a stack trace, add `--image EXE --json --neighbors`
to an address or stack query. [oaddr](../bootstrap/tools/oaddr/) can tell
whether a saved return immediately follows a call in the supplied image. A missing or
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

At `df1518a4`, [oindex](../bootstrap/tools/oindex/) preserves signed
widths and [olint](../bootstrap/tools/olint/) checks literal bounds.
[`odoc --diff`](../bootstrap/tools/odoc/#compare-releases) treats
`i8` and `i64[-128..=127]` as compatible. The [PCM mixer](../bootstrap/examples/pcm/)
at `e17bd323` scales `i16` samples by `i8` gains, sums in `i32` and
clips to `i16`. Tests cover all 65,536 sample values per channel and
split or incomplete frames.

The Linux [indexer](../bootstrap/tools/oindex/) follows references in
array lengths and indices. [odoc](../bootstrap/tools/odoc/#native-fixed-arrays)
preserves the declared length expression. The [formatters](../bootstrap/tools/ofmt/)
keep array types and reads together. At `3ba95850` they also wrap
typed `array_set` assignments and indent continued `match` expressions.
The tests map compact diagnostics back to the original arguments and
parameters, including UTF-16 edits. [olsp](../bootstrap/tools/olsp/)
checks diagnostic ranges across interleaved edits. At `03b051c8`
[odescribe](../bootstrap/tools/odescribe/) read the current compiler
and two earlier type printers on both Linux targets.

The Linux verifiers for `ofmt`, `oformat`, [ofd](../bootstrap/tools/ofd/),
[oawk](../bootstrap/tools/oawk/) and [ojq](../bootstrap/tools/ojq/)
now apply `--must-use` and `--strict-borrows` to the complete linked
sources. The earlier command timings retain their original build flags.

The [Apple silicon runtime](../bootstrap/targets/macos/) at `e4d4a652`
adds `packed_file_info_at` for up to 4,095 path bytes followed by NUL.
At `d4287493` [owc](../bootstrap/tools/owc/) falls back to `/dev/fd/0`
for file-list alignment and byte counts on macOS. Apple silicon passed
the [descriptor tests](../bootstrap/tools/owc/descriptor.py) with a file
larger than 4 GiB, repeated input, pipe and EOF cases.
[Native path tests](../bootstrap/targets/macos/tests/tools/cell-path.oil)
cover both symlink modes, bounds and overlapping output.

The [hardware runs](platform-bootstrap.md) used the compiler source at
`e4d4a652` matching the seeds recorded at `873b4686`. Apple silicon
verified 130 signatures and 167 sample and replay runs, rebuilt its
signed compiler twice and reproduced both Linux seeds and five tools.
Separate checks ran [window.oil](../bootstrap/tests/native-arrays/window.oil)
and rejected the aliased call under `--strict-borrows`. At `79e38139`,
Apple silicon repeated the suite with `be93fe4b` and reproduced both
Linux seeds. A separate run of [copy.oil](../bootstrap/tests/array-with/copy.oil)
checked array updates and the order of effects. The Apple silicon
suite at `9a2de405` again reproduced the native compiler twice,
both Linux seeds and five tools.

The [Windows suite](../bootstrap/targets/windows/README.md#native-windows-verification-over-ssh)
passed 224 cases at `e4d4a652`, 230 at `ee11c9af`, 240 at `857cfe98`,
247 at `69977683`, 255 at `95032c38`, 271 at `3225f800` and 281 at
`8764281d` on Windows x64. The last run rebuilt the PE compiler twice. The third stage checked
203 array, 112 generic and 39 optional result rejections. It reproduced the Windows-hosted Linux compiler,
which rebuilt both Linux seeds. The
[JSON checks](../bootstrap/tests/pe-json/) matched six successes and
51 rejections on Windows.

At `66b949f3` Windows x64 repeated all 281 cases and both PE
self-rebuilds. The Windows compiler reserves `write` as a builtin.
Renaming the two origin masks in `remember_pair` allowed it to compile
the updated Linux driver. That driver reproduced both Linux seeds.
The rename left all three shipped compiler images byte-identical.
Windows also passed 26 portable programs, 122 expected rejections
and all 57 JSON checks. The Windows frontend still lacks
`--strict-borrows`. The ownership results above cover Linux and
Apple silicon.

On Apple silicon, the same revision reproduced the native compiler
twice and verified five tool builds and 35 comparisons with Linux.
The portable suite ran 30 programs and rejected 135 on the Mac.

The [full Wasm suite](../bootstrap/targets/wasm/verify.sh) went from
532 modules and 3,937 rejections with fixed reads to 569 modules and
4,064 rejections with updates. Adding checked reads brought the total
to 591 modules and 4,122 rejections. Checked updates at `a8c0cde1`
brought it to 613 modules and 4,222 rejections. Generic records at
`3225f800` brought it to 634 modules and 4,441 rejections.
At `8764281d` the suite verified 653 modules and 4,536 rejections,
including optional results. We checked capacity limits
with both Linux generators and [rebuilt the compiler](../bootstrap/examples/wasm-compiler/)
twice under Node. Six programs matched both native targets.

The [portable suite](../bootstrap/tests/portable/) at `8764281d`
includes checked reads, updates and generic option fields. Each Linux target and Apple
silicon ran 30 programs and rejected 135. Linux ARM64 ran under QEMU.
Windows x64 on hardware and under Wine ran 26 and rejected 122.
Each Wasm mode ran 27 and rejected 122. The additional Wasm case passes
two eight-word records and a boolean. Native backends reject a 17-word call.

At `8764281d`, a physical Apple silicon Mac rebuilt the
native compiler twice, reproduced both Linux seeds and compared five
native tools with 35 Linux results. The [Darwin span probes](../bootstrap/tests/darwin-spans/)
ran 12 programs and rejected 11 on the Mac, including a write whose
decoded string writes a newline to the borrowed cell. The [address reader](../bootstrap/tools/oaddr/)
checks stack and instruction positions for direct and computed updates
on Linux and through the Darwin adapter. On the Mac the ordinary
[record example](../bootstrap/tests/loan-records/slot.oil) printed 66.
Strict checking rejected the write at byte 148 without emitting a file.

The same Mac ran the seven optional result programs, rejected 77
invalid inputs and caught an [overlapping helper write](../bootstrap/tests/helper-loans/relay.oil)
at byte 507. The ordinary build printed 65 then 66 through one loan.

At `8764281d` the Intel Mac compiler rebuilt twice and passed 233 runs
using a Linux syscall adapter. The [locked project suite](../bootstrap/targets/macos/tests/projects/)
at `f62e9904` checked 19 tests across five applications and matched the
12 cross-built images on Apple silicon.

At `08aa53d3`, Windows x64 hardware passed 293 cases, 111 new
option array diagnostics, both PE self-rebuilds and both Linux seed
rebuilds. Apple silicon reproduced the native compiler and both Linux
seeds, ran the three strict suites above, and passed 35 tool comparisons.
Both Linux Wasm generators passed 678 modules and 4,692 rejections.
The [platform matrix](platform-bootstrap.md) distinguishes native,
emulated and cross-build checks.

**Remaining work.** Match compiler capabilities across targets
and close standard library and debugger gaps. Rebuild the whole toolchain
on each supported host. Intel Mac remains experimental and nonblocking.
Keep Linux bootstrap and application execution independent of external
libraries. Python, Bash, Node, QEMU, Wine and Rust remain development and
verification dependencies for parts of the matrix.

## 6. Crude compatibility

With Oil at `08aa53d3` and Crude at `4f0e1e31`, the [gallery fixture
check](../bootstrap/tests/gallery/) compared the trees and
104,393,728 pixels of 80 demos and 200 walkthroughs for both the original
and edited builds. The [event test](../bootstrap/tests/gallery/) checked
1,545 trees and 463,256,064 pixels against the locked `bdf6d0c0`
reference. Coverage included 77 scene replays, 200 walkthroughs, five
focused cases, four edited replays and 1,259 events. All matched on x64,
QEMU ARM64 and Wasm. The replay ran on a private archive of the
committed Crude sources. Its lock stayed unchanged.
The separate [Wasm comparison](../bootstrap/targets/wasm/verify-gallery.mjs)
at `90575699` also matched native frames and trees in 77 scenes,
including ten at 992 × 736.

**Remaining work.** Expand per-input checks to more scenes,
repeat them on changed generators and test each actual window host.
Coordinate changes to the independent gallery with its maintainers.

## Reproduce

Run [scripts/verify.sh](../scripts/verify.sh) from a Linux checkout.
Set the emulator and Wine variables documented by each target when
available. For the optional gallery checks, set `CRUDE_ROOT` to a trusted
local checkout containing the matching lock, and `CRUDE_GALLERY=1`.
Native Mac verification uses [verify-ssh.sh](../bootstrap/targets/macos/verify-ssh.sh)
with a host you control. For Windows x64, follow the
[native verification instructions](../bootstrap/targets/windows/README.md#native-windows-verification-over-ssh).
The default Linux run does not exercise either physical host.
