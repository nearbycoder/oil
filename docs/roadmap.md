# Oil roadmap and implementation record

[Oil v0.4.1](releases/v0.4.1.md) is an experimental release. Try
[one portable project](../bootstrap/examples/readings/) or follow
[Relay](../bootstrap/examples/relay/) from a local board to a shared
desktop and browser deployment. The [release checks](oil-0.4.md)
connect the acceptance plan to the verifiers.

## Work after 0.4

- [Native Mac apps](mac-apps.md) now have a checked ARM64 object backend,
  a typed AppKit host, a starter and a bundle workflow on main. The
  [hardware run](platform-bootstrap.md#mac-app-development-after-041)
  exercised native controls and a disposable update. Next, verify full
  Xcode icon builds, Developer ID distribution, sleep and accessibility
  on a range of macOS versions. Keep the [model](../bootstrap/tools/omac/mac-app/src/)
  portable and expand the typed interface as real apps need new controls.
- Test the [Windows project commands](../bootstrap/targets/windows/#locked-projects)
  on hardware. Record OS and tool revisions. Keep Intel Mac experimental.
- Extend [checked lifetime analysis](../bootstrap/tests/ownership-model/)
  beyond bounded helper summaries and explicit region APIs. Check deferred
  cleanup inside callbacks and bring block cleanup to more targets.
- Extend the [store](../bootstrap/lib/store/) beyond its current file
  budget. Measure synchronized writes and test power interruption.
  Keep the file format and engine independent of external databases.
- Test [Relay](../bootstrap/examples/relay/deploy/) on separate machines.
  Exercise degraded networks, extended disconnects and larger teams.
  Extend [Crossing sharing](../bootstrap/examples/transit/sync/) to the
  desktop editor. Its current desktop workflow exchanges files.
- Investigate [SQL health-check latency](../bench/agent/sql-04/),
  [small build costs](../bench/agent/build-04/), mixed JSON and hard-link
  accounting. Include snapshot preparation, publication and regressions.
- Improve source locations through [extension passes](../bootstrap/tools/oextend/).
  Expand supported patterns in the native grammar where behavior matches.
- Run the [blind study](../bench/agent/edit-study/) with independent
  custody, an isolated runner and two approved configurations. Keep it
  separate from the public regression examples.

## Earlier milestones

[Oil 0.3.1-dev](releases/v0.3.1-dev.md) introduced project templates,
the browser lab and persistent Crossing sessions. [Oil 0.3.0](releases/v0.3.0.md)
introduced [Crossing](../bootstrap/examples/transit/migration/) and reversible
edits to locked projects. The [0.3 ledger](oil-0.3.md) and
[40 task records](oil-0.3.json) link those goals to results and limits.

## Earlier 100-item plan

This round starts at [04c2886](https://github.com/nearbycoder/oil/commit/04c2886b801c80b3d5663218f284dad97fe6b955).
The first four items in each section are the initial parallel assignments.
A check means the work landed and passed its stated checks. A speed change
can land without winning against Blood. [The lab](../bench/README.md) records
the measurements and remaining gaps for the general commands.

## Discovery · ofd

- [x] 01. Skip redundant metadata lookups when directory entry types answer every active filter.
- [x] 02. Reuse path storage on recursive walks and verify deep paths survive buffer growth.
- [x] 03. Match literal extensions directly and keep case and repeated extension behavior consistent with fd.
- [x] 04. Test optimized traversal against fd with symlinks, explicit roots and metadata filters.
- [x] 05. Test conflicting nested ignore rules, including negations and escaped leading punctuation.
- [x] 06. Detect symlink cycles without suppressing distinct paths to a shared directory.
- [x] 07. Add a long listing mode and compare permissions, sizes and timestamps under a fixed locale.
- [x] 08. Execute a user-supplied argument vector per result and test spaces, quotes and leading hyphens. [Hosted ofd](../tools/ofd/README.md)
- [x] 09. Support bounded parallel traversal and test result sets at one, two and eight workers. [Hosted ofd](../tools/ofd/README.md#directory-workers)
- [x] 10. Measure peak memory and first-result latency on a generated million-entry tree. [Full and sparse walks](../bench/agent/million-walk/)

## Text processing · oawk

- [x] 11. Reduce interpreter work repeated for every input record and time both tabular workloads.
- [x] 12. Avoid eager copies of read-only fields with single-byte separators.
- [x] 13. Accelerate numeric field accumulation while retaining coercion and rounding behavior.
- [x] 14. Compare mutation, assignment, separators and difficult numeric cases against gawk.
- [x] 15. Add GNU CSV input with quoted delimiters, escaped quotes and embedded newlines.
- [x] 16. Make paragraph mode stream records without buffering an entire input file.
- [x] 17. Test UTF-8 length, index and substring positions against gawk under a UTF-8 locale.
- [x] 18. Support nested arrays and test deletion and iteration across inner arrays.
- [x] 19. Implement and test sorted array traversal with PROCINFO["sorted_in"].
- [x] 20. Port a complete streaming field reader to freestanding Oil and compare its output with the host reader.

## JSON · ojq

- [x] 21. Profile parsing, filtering and output costs for the general JSON command.
- [x] 22. Accelerate raw field projections at arbitrary keys and depths with a compatible fallback.
- [x] 23. Reduce streaming I/O overhead on multi-record JSON input and measure both projections.
- [x] 24. Test escapes, Unicode, duplicate keys, missing fields, malformed data, options and statuses against jq.
- [x] 25. Match jq exit status when a missing input file precedes valid data and the filter emits no values.
- [x] 26. Compare stream events for deeply nested empty arrays and objects against jq.
- [x] 27. Add a freestanding Oil tokenizer for JSON strings with surrogate pair and error-offset tests.
- [x] 28. Implement a checked numeric tokenizer in Oil covering exponent boundaries and invalid leading zeroes.
- [x] 29. Implement an iterative JSON reader in Oil and reject excessive nesting with a structured error.
- [x] 30. Run a raw field query end to end with the self-hosted compiler and no libjq.

## Search · ogrep

- [x] 31. Reduce line-number formatting overhead for fixed-string search and time numbered matches.
- [x] 32. Avoid redundant copies or writes on matching lines and preserve output order.
- [x] 33. Check sparse and dense counts for correct output and compare elapsed time with the previous build.
- [x] 34. Exercise boundary-spanning matches, final records, context and binary fallback against rg.
- [x] 35. Combine multiline search and JSON output with byte-offset checks.
- [x] 36. Combine multiline search and before/after context without repeating overlapping records.
- [x] 37. Test Unicode case-insensitive literal searches for multi-byte and non-ASCII case pairs.
- [x] 38. Match rg ignore precedence across parent repositories and nested worktrees.
- [x] 39. Support parallel directory search with deterministic sorted output on request. [Hosted ogrep tests](../tools/ogrep/test_tree_jobs.py)
- [x] 40. Implement a freestanding Oil literal matcher that handles matches across input buffers.

## Disk accounting · odu

- [x] 41. Add GNU du comparisons for timestamp options and custom time formats.
- [x] 42. Set fixed timestamps and verify nested directories, multiple roots and link policies.
- [x] 43. Repair timestamp discrepancies and retain a minimal native comparison for each repair.
- [x] 44. Verify threshold filtering before rounding and precedence between environment and explicit units.
- [x] 45. Traverse trees deeper than the process descriptor limit with bounded open directories.
- [x] 46. Test unreadable subtrees as an unprivileged user and verify partial totals and status.
- [x] 47. Exercise sparse files larger than 4 GiB and compare allocated and apparent size reporting.
- [x] 48. Test cross-filesystem boundaries with a private mount namespace and no host mount changes.
- [x] 49. Compare human-readable and SI rounding at every unit transition through exabytes.
- [x] 50. Implement a freestanding Oil inode deduplicator and measure memory at a million entries.

## Performance evidence

- [x] 51. Reject comparisons across incompatible platforms, reference versions or metric layouts.
- [x] 52. Reject incomplete studies, invalid medians, nonfinite samples and invalid regression margins.
- [x] 53. Generate a Markdown gap report ordered by absolute wall-time loss to Blood.
- [x] 54. Test the comparison CLI and fail on a lost lead even inside the noise allowance.
- [x] 55. Preserve the original general-command samples with the sources that produced them.
- [x] 56. Rebenchmark all eleven general workloads with 31 shuffled trials after checking each participant’s output.
- [x] 57. Publish the measured gaps and name the next experiment for each losing command.
- [x] 58. Compare peak memory and CPU costs alongside wall time in the regression report.
- [x] 59. Add paired uncertainty estimates for shuffled trials and test ties and extreme outliers.
- [ ] 60. Publish a second full general-command run on physical ARM64 with pinned reference versions.

## Self-hosted language and libraries

- [x] 61. Parse unsigned decimal text in Oil with explicit 63-bit overflow and invalid-digit errors.
- [x] 62. Parse and emit hexadecimal numbers in Oil and test round trips at the payload limit.
- [x] 63. Supply reusable ASCII classification and case-insensitive equality for byte strings.
- [x] 64. Run boundary tests on the new libraries using native executables built entirely by Oil.
- [x] 65. Preserve proven integer bounds across immutable local bindings.
- [x] 66. Bound loop indices using the checked upper limit without narrowing mutable accumulators.
- [x] 67. Merge numeric bounds from conditional branches and test overflow on either path.
- [x] 68. Report input file, line and column for errors in multi-file builds.
- [x] 69. Add machine-readable self-hosted diagnostics and test JSON escaping for file paths.
- [x] 70. Introduce [checked byte slices](../bootstrap/README.md#checked-slices) in the freestanding compiler and reject invalid spans before use.

## Effects and model testing

- [x] 71. Model a bounded queue, then demonstrate a broken and a repaired implementation.
- [x] 72. Model expiry with virtual time and reproduce a deadline bug and its repair.
- [x] 73. Check deterministic shrinking and replay the saved failures against both versions.
- [x] 74. Provide one executable verification command and document the limits of both models.
- [x] 75. Add a cancellation model and catch a callback delivered after cancellation.
- [x] 76. Test retry budgets against a deterministic service that fails the first N calls.
- [x] 77. Track resource release and catch duplicate closes and leaks during error recovery.
- [x] 78. Let a deferred plan require two independently typed services and diagnose omissions statically.
- [x] 79. Add a deadline combinator driven by an injected clock and test success at the boundary.
- [x] 80. Reject replay tokens for incompatible model revisions with a clear version diagnostic. [Replay contract](../bootstrap/models/README.md#keep-replays-compatible-across-fixes)

## Targets and portability

- [x] 81. Check both ELF seeds offline for architecture, segment bounds, executable entry and permissions.
- [x] 82. Reject truncated, overlapping and out-of-range executable images in negative tests.
- [x] 83. Demonstrate self-compilation in a minimal filesystem without external tools or libraries.
- [x] 84. Compare scalar and byte-oriented program outputs across x64 and emulated ARM64.
- [x] 85. Default the self-hosted compiler to its own CPU and retain explicit cross-compilation.
- [x] 86. Test cross-target byte identity for stdin compilation and multi-file builds.
- [x] 87. Generate a minimal Windows x64 PE executable and verify its entry and section layout.
- [x] 88. Run an Oil stdout and argument smoke test on Windows with native OS calls.
- [x] 89. Generate a minimal ARM64 Mach-O and validate load commands and signing on macOS.
- [x] 90. Emit a standalone WebAssembly integer function directly from the self-hosted compiler.

[Win64](../bootstrap/targets/windows/README.md) stdout, arguments and exit
statuses passed under Wine and in the [212-case native Windows x64
bundle](platform-bootstrap.md).
The [Apple silicon suite](../bootstrap/targets/macos/README.md#native-apple-silicon-verification)
passed native signature checks on 126 images and 162 execution checks on
macOS 27.3. The Mac compiler also rebuilt itself twice byte for byte,
then rebuilt all five [agent tools](../bootstrap/targets/macos/tests/tools/). The
[Wasm compiler](../bootstrap/targets/wasm/README.md) supports checked
integer and boolean expressions, byte strings, results, deferred effects,
output and workspace memory. Its optional runtime mode also supports
event loops, dynamic indices and snapshots for Crude scenes.

## Website and application examples

- [x] 91. Keep the custom menus visible near viewport edges and above clipping containers.
- [x] 92. Handle repeated-character navigation, Enter and Escape consistently in both pickers.
- [x] 93. Dismiss open pickers without stealing pointer focus and restore focus on keyboard cancellation.
- [x] 94. Test keyboard and focus behavior and reuse of the prerendered trigger without a browser dependency.
- [x] 95. Add a chart filter for workloads where Oil trails Blood, retaining the native result for context.
- [x] 96. Offer a CSV export of the displayed measurements with units, query names and sample counts.
- [x] 97. Expose a link to the prior general-command measurements next to the current study.
- [x] 98. Measure layout shift on reload at desktop and mobile sizes with delayed fonts and data. [Six Chromium reloads](../tests/site-layout/) measured zero CLS and zero pixel movement at 1440×900 and 390×844.
- [x] 99. Build a keyboard-navigable list in [Crude](https://github.com/nearbycoder/crude/blob/main/examples/list.oil) and replay focus transitions in its own repository.
- [x] 100. [Render a Crude example](https://github.com/nearbycoder/crude/blob/main/tests/verify.sh) on both Linux targets and compare the resulting pixel buffers byte for byte.
