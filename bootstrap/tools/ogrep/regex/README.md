# Freestanding Oil regular expressions

[regex.oil](../regex.oil) searches packed workspace bytes on Linux x64
and ARM64. Compile these Oil files in order before the caller.

1. [fold_data.oil](../../../lib/utf8/unicode/fold_data.oil)
2. [classify.oil](../../../lib/utf8/unicode/classify.oil)
3. [category.oil](../../../lib/utf8/unicode/category.oil)
4. [regex.oil](../regex.oil)

The matcher needs only the Oil `native` effect. It reads no external
data files and links no system regex library.

## Using the matcher

Set the modes before preparing a pattern and leave them unchanged
through the last search for that pattern.

| Cell | Input |
| --- | --- |
| 1 | 2 for smart case, which derives sensitivity from decoded literals |
| 10 | 0 for normal matching, 1 for word boundaries, 2 for a whole line |
| 13 | 0 for LF, 1 for CRLF, 2 for NUL-delimited records |
| 14 | 1 permits literal NUL in text mode when NUL is not the delimiter |
| 15 | 1 for case-insensitive matching |
| 88 | 1 for byte mode, otherwise UTF-8 scalars |
| 184 | 1 to enable capture lookup after a successful search |
| 188 | 0 for the default grammar, 1 or 2 to allow the extensions below |
| 189 | 1 to search a whole stream with line anchors |
| 190 | 1 for dot to match LF in whole-stream mode |

Call `regex_prepare(pattern: bytes, skip: u64) -> unit needs { native }`
once per pattern. The first `skip` bytes are omitted, for example when
a pattern is attached to an option. Cell 101 is zero on success or 2
on a syntax, size or storage error.

Call `regex_find(start: u64, size: u64, from: u64) -> result needs { native }`
with a packed byte address and a byte count. Pass a record excluding its
terminator, or include the line separators when searching a stream. The
search begins at the relative byte offset `from`. The anchors still
refer to the original input. A hit returns `ok(offset)` relative to
`start` and sets cell 100 to the matched byte length. A miss returns
`err(1)`, including when `from` exceeds `size`. Invalid spans, failed or
missing preparation and exhausted interpreter limits return `err(2)`.
Failure clears cell 100. Save the length before the next call.

For repeated non-overlapping matches, continue at the previous end.
Suppress an empty hit immediately after a nonempty one at that same end.
Advance one byte after an empty hit, stopping at the end of the record.

## Captures and replacements

Set cell 184 to 1 before preparing a pattern. Keep the input bytes intact
until the last capture lookup. Another search or preparation clears the
previous result.

- `regex_name_index(s: bytes, start: u64, length: u64) -> u64 needs { native }`
  resolves an exact, case-sensitive name from a replacement string slice.
  It returns zero for an unknown name or invalid slice.
- `regex_capture(index: u64) -> result needs { native }` returns a byte
  offset relative to the original input and puts the captured byte length
  in cell 100. Index zero selects the full match. Named and ordinary groups
  share one-based numbering in source order. An empty capture succeeds
  with length zero. A group skipped by an alternative, an unknown index
  or an unavailable match returns `err(1)`.

For `(?<key>[a-z]+)=(\d+)` on `id=42`, the full span is `(0,5)`.
The group named `key` has index 1 and span `(0,2)`. The second group
has span `(3,2)`. Save the original match end before reading a capture.

## Semantics and limits

- The default matcher uses an ordered state machine. It prefers the
  leftmost start and then the first successful alternative. A greedy
  repetition retains earlier threads that can extend the hit. A lazy
  repetition tries its exit first. Each instruction is visited at most
  once per input position in a search. A requested capture replays the
  winning span with one additional register.
- The compiler recognizes mandatory ASCII prefix bytes, pairs and
  two-way alternatives. It skips to candidates only while no earlier
  thread is live. Simple greedy ASCII range loops can scan a prefix
  or suffix directly when assertions and capture behavior allow it.
- Supported constructs include literals, dot, word and line assertions,
  absolute anchors `\A` and `\z`, ranges, complements, POSIX classes,
  hexadecimal and Unicode scalar escapes, grouping, alternation and greedy
  or lazy `*`, `+`, `?`, `{m}`, `{m,}` and `{m,n}`. Inline `i`, `s`,
  `m`, `R`, `x` and `U` flags can be scoped or toggled. The `R` flag
  treats CRLF as one boundary for line anchors and also recognizes
  individual CR and LF. It excludes both from dot unless dotall is on.
  The CLI uses cell 1298390 to indicate a stripped terminal CR for
  a streaming `(?-R:$)` assertion. Preparation resets that cell.
  Nested bracket sets
  support union, intersection `&&`, difference `--` and symmetric
  difference `~~`.
- UTF-8 mode uses the [Unicode tables](../../../lib/utf8/unicode/README.md)
  for `\w`, `\d`, `\s`, word boundaries and simple case folding. `\p`
  and `\P` recognize all 30 general categories, grouped categories,
  Greek script, ASCII, Alphabetic, Uppercase, Lowercase, White_Space,
  Join_Control and Any. Other script names and full multi-scalar folds
  are outside this subset. Non-ASCII ranges wider than 256 code points
  can miss some case equivalents. Consuming transitions reject malformed
  UTF-8 bytes. Byte mode supports raw `\xNN` escapes and ASCII predicates.
- Extension modes accept comment groups, positive or negative lookahead
  and lookbehind over fixed sequences of single-scalar predicates,
  the match-start reset `\K` and backward references such as `\1`
  and `\k<key>`. The latter two features use an ordered interpreter
  with a combined undo and alternative log of 24,600 entries. Each search
  allows 262,144 steps plus 64 per available input byte. These modes
  implement a subset of PCRE syntax. Unsupported forms may be rejected
  or interpreted differently.
- Patterns are limited to 8,192 bytes after the skip, 8,191 instructions,
  8,191 class entries, 1,599 named groups and 2,047 nested groups.
  Counted repetitions consume instructions for each copy. A short pattern
  can exceed the instruction budget. Plain ASCII literals can bypass
  compilation.
- The matcher uses cells 100–119 and 1,200,000–1,299,999 for one prepared
  pattern and one active search. It rejects packed input overlapping
  either region. Keep mode cells separate from the input as well.

## Verification

Run from the repository root with Python 3 and a user-mode emulator for
the other Linux architecture. On an ARM64 host use `QEMU_X86_64`.

```sh
QEMU_AARCH64=/path/to/qemu-aarch64 python3 bootstrap/tools/ogrep/regex/verify.py
QEMU_AARCH64=/path/to/qemu-aarch64 python3 bootstrap/tools/ogrep/regex/verify.py --oracle
```

The driver builds both target images with both compilers and compares
the corresponding binaries byte for byte. It checks match status,
byte offset and length, including repeated calls, zero-width matches,
malformed patterns, overlapping workspace ranges, long ambiguous
inputs, interpreter exhaustion and reuse.

The optional oracle adds 1,000 first-match comparisons against ripgrep
by default. Set `REGEX_PATTERNS`, `REGEX_SEED` and `RG` to select a
pattern count, deterministic seed and reference executable. Each
pattern is tested against eight records. A further 240 group probes
compare ripgrep replacement contents with independently calculated
byte coordinates from Python. The CLI suite separately checks output
formatting and repeated matches.
