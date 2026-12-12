# AWK byte regular expressions

[regex.oil](../regex.oil) implements the matcher used by [oawk](../README.md).
It compiles with the freestanding Oil seed. The library uses workspace
cells only. It has no runtime dependency on GNU awk, a C library or a
regular expression package.

## Calling the matcher

Load one byte per workspace cell. Subject and pattern spans may overlap.
All public functions below use `needs { native }`, except the pure
`ar_none()`. Integers are `u64`.

```oil
ar_ignorecase(false);
if ar_match(first, length, pattern, width, offset) {
    let start = ar_start(0);
    let end = ar_end(0);
    let size = wrap_sub(end, start);
    // The match begins at wrap_add(first, start).
} else {
    if ar_error() != 0 {
        let diagnostic = ar_error_text();
    }
}
```

- `ar_match` searches the original subject at or after `offset`.
  Anchors and word boundaries retain the original context. The result is
  a boolean. The matcher caches one compiled pattern by byte content and
  case mode, so callers can update a dynamic pattern in place.
- `ar_start(group)` and `ar_end(group)` give a half-open byte span relative
  to `first`. Group zero is the whole match. Groups 1 through `ar_count()`
  follow the order of opening parentheses. Both offsets equal `ar_none()`
  (the largest `u64`) for a missing group or a failed search. Equal, valid
  offsets denote a successful empty match. A new search replaces this state.
- `ar_ignorecase(enabled)` persists until changed. It folds ASCII letters.
  The default is false.
- `ar_pending()` reports whether a partial separator already in the input
  could extend or supersede the winning match. End assertions and word
  boundaries at a page boundary can also set it. Stream readers should
  append more input and retry from the original offset when this is true.
  Only the caller knows when EOF is final. A false value with no match
  still allows a new separator to begin in the next page.
- `ar_error()` returns zero for a successful search or an ordinary miss.
  Code 1 indicates an invalid span, offset or pattern byte. Code 2 means a
  malformed expression. Code 3 means a capacity limit. `ar_error_text()`
  returns diagnostic bytes for the oawk record reporter, or an empty
  string when the error code is zero.

## Grammar and storage

The matcher targets GNU awk with `LC_ALL=C`. It accepts embedded zero bytes,
literal escapes, control and numeric byte escapes, dot, anchors, groups,
alternation, greedy and shortest quantifiers, and repetition intervals.
Bracket expressions include negation, ranges, the twelve POSIX character
classes, and single-byte collating and equivalence elements. GNU word and
space classes, buffer anchors and word assertions are available. In an
AWK expression `\b` denotes a backspace and `\y` denotes a word boundary.

Literals use a cached Knuth–Morris–Pratt prefix table. A single byte,
wildcard or character class with an optional `+` loop scans directly.
Other expressions use a Thompson machine with an explicit stack.
If the entry jump leads directly to a beginning-of-input assertion, the
machine starts a search only at byte zero and stops once the last active
path ends. This covers `^(ERROR|WARN)`. A pattern such as `^ERROR|timeout`
can still match the second alternative anywhere in the subject.

The matcher records possible first bytes and a required second byte
when all paths with that first byte agree. For case-sensitive alternatives
that start with a literal after an optional begin assertion, the compiler
fills this table while parsing. Other patterns can build it by following
jumps, splits, captures and repetition tags to the first consuming
instructions. The walk visits each instruction at most once and includes
class members and case variants. For subjects with fewer than 256 bytes
left, it waits until the pattern is reused.

If the walk reaches a wildcard, an accepting instruction, an end assertion
or a word boundary before consuming a byte, the matcher searches normally.
This preserves empty matches and page-boundary dependencies. The matcher
skips bytes only while no paths are active. A final candidate byte still
reaches the machine so a separator split across pages can set `ar_pending()`.

When every branch consists entirely of literal bytes after a possible
begin assertion, the matcher compares the compiled bytes directly.
Each branch occupies two cells in the unused active path list. At the
first matching position the longest alternative wins. An incomplete
earlier or longer match still sets `ar_pending()`. Captures, case folding,
character classes and nonliteral instructions use the normal matcher.

An instruction can expand once at a given input position, except that
shortest-match alternatives can share an accepting instruction. Nullable
loops therefore terminate without recursively calling the matcher.

The workspace reserves cells 3,410,000 through 3,599,999 inclusive.
Nonempty inputs must fit entirely outside this range. Each subject cell
must contain a byte. The state supports one active search at a time.

| Resource | Limit |
| --- | ---: |
| Pattern bytes | 4,096 |
| Expanded instructions including entry and accept | 4,096 |
| Captures excluding group zero | 32 |
| Character class tables | 128 |
| Shortest-match tag pairs | 16 |
| Interval endpoint | 32,767 |
| Cells per active thread list | 50,000 |

For `P` instructions, `G` captures and `L` shortest-match tag pairs,
`(P + 1) * (3 + 2 * G + 2 * L)` must fit a list. Intervals expand the
preceding atom, so the instruction or list limit can apply before the
endpoint limit. Upper layers can impose smaller input limits.

## Verification and remaining differences

Run from the repository root with GNU awk and Python 3.10 or later.
The second command also reports exploratory differences without counting
those probes as passing assertions.

```sh
bootstrap/tools/oawk/regex/verify.sh
python3 -B bootstrap/tools/oawk/regex/survey.py
```

On Linux x64 set `QEMU_AARCH64` to a working qemu-aarch64 executable to
exercise ARM64 too. On Linux ARM64 use `QEMU_X86_64` for x64. The test
harness compares the cross-compiled driver byte for byte with the one
produced by the second seed. GNU awk versions without shortest-match
support skip comparisons specific to that extension.

On GNU awk 5.4.1 the strict suite checks 15,713 match results and 26
malformed patterns per target. Separate cases cover streaming,
binary inputs, cache invalidation and capacity boundaries.

There is no multibyte locale handling. Ambiguous alternatives use a
static priority for tied capture spans. Competing shortest quantifiers
can also affect the full span. The reproducible survey on both Linux
targets with GNU awk 5.4.1 found the following differences.

| Survey | Probes | Whole span differs | Only subgroups differ |
| --- | ---: | ---: | ---: |
| Nested alternatives | 6,138 | 0 | 63 |
| Shortest quantifiers | 7,440 | 38 | 37 |

For example, on `aba` the pattern `a*.??(a+?)` matches all three bytes
in Oil and just the first byte in GNU awk. The survey prints a concrete
example from each category so future changes can be checked directly.
