# Checking Oil edits across resizes and project changes

Both Linux targets matched fresh compiler responses on **36 single-file
frames in each checker mode**. Two additional import frames per mode
produced the expected unsupported-import diagnostic. The 14 project
snapshots also agreed between clean and cached commands, including on
failed assertions, missing tests and rejected projects.

This is a correctness study. The [observations](observations.json) contain
no timing data. The same 38 frames ran on x64 and ARM64 in both modes,
for 152 stream replies. The two seeds built byte-identical copies of
each target's checker.

## Single-file edits

Each [trace](traces.py) keeps one checker process alive for the whole
sequence. It starts with five functions including a forward call to
`stock` and an ordinary function named `test_remaining`. The table shows
selected frames. The middle columns give the exact executable sizes in
bytes. Reuse is the number of bodies skipped in that frame with `--stats`.

| Step | Source bytes | Tokens | x64 ELF | ARM64 ELF | Reused |
|---|---:|---:|---:|---:|---:|
| Cold | 181 | 88 | 18,054 | 16,024 | 0 |
| Grow two expressions | 185 | 92 | 18,062 | 16,032 | 3 |
| Shrink one | 183 | 90 | 18,058 | 16,028 | 4 |
| Shrink one and grow another | 183 | 90 | 18,058 | 16,028 | 3 |
| Widen two decimal literals | 183 | 88 | 18,070 | 16,048 | 3 |
| Widen one decimal literal | 182 | 88 | 18,070 | 16,048 | 0 |
| Change test body | 185 | 92 | 18,062 | 16,032 | 4 |
| Add test parameter | 189 | 95 | 18,062 | 16,032 | 0 |
| Introduce a constant | 216 | 99 | 18,062 | 16,032 | 0 |

* **Body reuse.** Nine repeats skipped all five bodies. Nine other frames
  skipped three or four. In the balanced edit, one body lost the tokens
  that another gained. Even the reported image sizes stayed unchanged.
  Both edited bodies were checked again. Across all 33 successes per
  target, the statistics stream skipped 75 of 165 bodies.
* **Full checks.** Fifteen successes skipped zero bodies. Changing just
  one literal's width without changing token count, changing a signature
  or test name, and introducing a constant all took this path. Repeating
  a program with a constant still skipped zero bodies. Repeating an
  eligible program after a repaired error skipped all five.
* **Diagnostics.** A zero divisor in the last resized body was reported
  at byte 181. Tightening the callee's range invalidated a forward call at
  byte 30. An unknown callee in the test was reported at byte 61. Each
  error matched the fresh diagnostic byte for byte in both modes. The
  next valid program after each error skipped zero bodies.
* **Scope.** The checker type-checks a function named `test_*` like any
  other function. It neither discovers tests nor evaluates assertions.
  It rejected `use receipt;` at byte zero twice even with the real sibling
  module on disk. The next valid frame was cold. Clients need a project
  or compiler check for imports. This study does not exercise a language
  server, editor buffers, or incremental checking across files.

## Locked project edits

The [imported constant sequence](../incremental/risk_cases.py) and the
[test membership edits](../incremental/cases.py) use the stock project.
The latter starts from the original example and applies just the rename,
retarget and signature edits, then undoes them. Each trace has a separate
private cache. The [runner](run.py) verifies each lock independently and
uses the [existing oracle](../incremental/oracle.py) and [clean versus
cached comparison](../incremental/risk.py).

* Changing `PACK_SIZE` from 4 to 5 in the imported receipt module kept
  the 1,319-byte source length unchanged. The program printed 10 instead
  of 12, and the selected test and full suite both reported E081.
  Updating the expectation repaired the test. Setting the constant to
  11 broke the declared range in `src/main.oil` at file byte 20, combined
  byte 979, line 3, column 7. The repeat also failed without a cache hit.
  Restoring the initial bytes hit both build caches, the check cache,
  the test snapshot and the focused runner.
* Renaming `test_remaining` to `test_inventory` preserved both executable
  hashes. Selecting the old name failed during discovery before cache
  lookup. The full-suite baseline reported the missing test. Retargeting
  the selection passed. Adding an argument to the renamed function
  passed source checking but gave E080 during testing, including on a
  test snapshot hit. No focused runner was available for that signature.

Each snapshot has four clean and cached command pairs covering host
checking, focused testing and builds for both targets. Cached and clean
results must have the same status and JSON after removing cache metadata.
Successful image pairs must match byte for byte and the clean copies must
print the expected output. Both target seeds also check all resolved
files directly. The Bash project driver checks and runs tests on x64,
including when it cross-compiles an ARM64 application. QEMU runs ARM64
compilers, checkers and applications.

In the report, `cache.build` is the common hit status required on both
targets. Null cache fields indicate paths without that lookup. The
`full` field records the separate clean suite or baseline result when
available. Stream `response` is the exact default reference line. On
success the statistics reply must differ only by the specified `reused`
value. Error replies have no reuse counter. Every successful source check
also has its reported source length and target image length checked against
the real input and a fresh ELF build.

## Reproduce

Use Python 3.11+ and a local Git repository containing the two pinned
commits. Compiler source, Linux seeds, project tools and fixtures come from
`1e15b7d97d62c6eced45703ae68a90f9b86b57bf`. The checker files come from
`a04df27ed1b261c420559861f0a8b9688fd8cc60`. The runner reads the archived
incremental study's input list, checks manifest hashes and checks that
the imported incremental helpers match the compiler commit. Project,
lock, build and cache writes use private temporary directories.

The first command checks the saved observations and fixtures without
executing Oil. Replay also needs Linux x64, Bash, GNU coreutils, executable
temporary storage and `qemu-aarch64` on PATH or set via `QEMU_AARCH64`.

```sh
python3 -B -m unittest bench.agent.resize-traces.test_traces
python3 -B -m bench.agent.resize-traces.run
```

Use `--record` to print a new report to stdout. The normal command
compares the complete replay with the saved observations.
