# Freestanding Oil regular expressions

[regex.oil](../regex.oil) searches one record of packed workspace bytes.
The Linux x64 and ARM64 seeds compile the matcher directly. It requires
only the Oil `native` effect and has no foreign runtime or regex library.

## Using the matcher

Compile the source before its caller. Set the input modes before preparing
a pattern and leave them unchanged through the last search for that pattern.

| Input cell | Meaning |
| --- | --- |
| 10 | 0 for normal matching, 1 for ASCII word boundaries, 2 for the entire record |
| 13 | 0 for LF, 1 for CRLF, 2 for NUL-delimited records |
| 14 | 1 permits literal NUL in text mode when NUL is not the delimiter |
| 15 | 1 for ASCII-insensitive matching |
| 88 | 1 to match bytes instead of UTF-8 scalars |

Call `regex_prepare(pattern: bytes, skip: u64) -> unit needs { native }`
once per pattern. The first `skip` bytes are omitted, for example when
the CLI passes a pattern attached to an option. Cell 101 is zero on
success or 2 on a syntax, size or storage error.

Call `regex_find(start: u64, size: u64, from: u64) -> result needs { native }`
with a packed byte address and a record length excluding its terminator.
The search begins at the relative byte offset `from`. The anchors still
refer to the original record. A hit returns `ok(offset)` relative to
`start` and sets cell 100 to the matched byte length. A miss returns
`err(1)`, including when `from` exceeds `size`. An invalid record span
or an unprepared or failed pattern returns `err(2)`. Failure clears
cell 100. Preserve the length before the next call.

For repeated non-overlapping matches, continue at the previous end.
Suppress an empty hit immediately after a nonempty one at that same end.
Advance one byte after an empty hit, stopping at the end of the record.
The API returns only the full match, including for named groups.

## Semantics and limits

- Search prefers the leftmost start, then the first successful alternative.
  A greedy repetition retains earlier threads that may extend the hit.
  A lazy repetition tries its exit first. The ordered state machine visits
  each instruction at most once per input position during a single search.
- Supported constructs include literals, dot, anchors, ASCII word
  assertions, ranges, complements, POSIX classes, Perl shorthand classes,
  hexadecimal and Unicode scalar escapes, grouping, alternation and greedy
  or lazy `*`, `+`, `?`, `{m}`, `{m,}` and `{m,n}`.
  Inline `i`, `s` and `U` flags can be scoped or toggled.
  `m` is accepted within a record and does not join records.
- Dot, literals and class ranges consume UTF-8 scalars in the default mode.
  Malformed subject bytes are skipped by consuming transitions. Byte mode
  supports raw `\xNN` escapes. Word, case, digit and space predicates use
  ASCII. Full Unicode properties, Unicode case folding, lookaround,
  backreferences, class set algebra and capture extraction are outside
  this implementation. Unsupported syntax is not exhaustively diagnosed.
- Patterns are limited to 8,192 bytes after the skip, 8,191 instructions,
  8,191 class entries and 2,047 nested groups. Counted repetitions consume
  instructions for each copy. A short pattern can exceed the instruction
  budget. A plain, unanchored ASCII literal can bypass compilation.
- The matcher uses cells 100–119 and 1,200,000–1,299,999 for one prepared
  pattern and one active search. Do not overlap the packed record with
  these cells or change mode cells during a search. Input validation
  rejects overlaps with both matcher regions.

## Verification

Run from the repository root with Python 3 and a user-mode emulator for
the other Linux architecture. On an ARM64 host use `QEMU_X86_64`.

```sh
QEMU_AARCH64=/path/to/qemu-aarch64 python3 bootstrap/tools/ogrep/regex/verify.py
QEMU_AARCH64=/path/to/qemu-aarch64 python3 bootstrap/tools/ogrep/regex/verify.py --oracle
```

The driver builds both target images with both compilers and compares
the corresponding binaries byte for byte. It tests match status, byte
offset and length, including repeated calls, zero-width matches,
malformed patterns, overlapping workspace ranges and long ambiguous
inputs. The optional oracle adds 1,000 comparisons against ripgrep by
default. Set `REGEX_PATTERNS`, `REGEX_SEED` and `RG` to select a pattern
count, deterministic seed and reference executable. Each pattern is
tested against eight records. This checks the first match on each record.
The CLI suite separately tests output formatting and repeated matches.
