# Freestanding Oil inode accounting

[The table](inodes.oil) charges the first occurrence of each device and inode
pair. The [filesystem command](walk.oil) traverses directories directly
using the Linux seed runtime, without a host adapter or external library.
The [record reader](main.oil) also accepts metadata supplied on stdin.

## Walking the filesystem

From the repository root, use a current Linux x64 seed, or replace
`oil-linux-x64` with `oil-linux-arm64` on ARM64.

```sh
bootstrap/seeds/oil-linux-x64 build --must-use --strict-borrows bootstrap/lib/time/calendar.oil \
    bootstrap/tools/odu/inodes.oil bootstrap/tools/odu/zone.oil \
    bootstrap/tools/odu/walk.oil -o ./odu
./odu -skl .
./odu -sbl .
./odu -a0b -- data
./odu --time=access --time-style=full-iso -bc .
./odu --help
```

The first two commands measure allocated KiB and apparent bytes. Both
count repeated hard links. Without `-l`, a single physical walk remembers
multiply linked files. With multiple operands or `-L`, all visited pairs
share one table. Active ancestors stop symbolic-link cycles even with
`-l`. The walker uses 512 counters in 4 KiB of previously unused workspace
to track the low nine bits of active directory inodes. An empty bucket
rules out a cycle. On a hit, the walker checks both device and inode
against the ancestors. Popping one directory leaves any colliding ancestors
in the count. The walker visits siblings in directory order, measures directory
metadata once and prints each directory after its children. It keeps
walking after errors such as missing operands and exits with status 1.
Rows use a 64 KiB packed output buffer. A failed flush stops the walk
and reports an output error with status 1. If a diagnostic write to stderr
fails, the walker exits immediately with status 1, even for an option warning.

This is a bounded subset of the [host-backed command](../../../tools/odu).
The path limit is 4,095 bytes. Directory listings use `packed_dir_scan`
and store a type byte, name and terminator per entry. The walker can
hold one directory open while `packed_usage_in` obtains mode, size,
blocks, device, inode and link count for each sibling. Timestamp output
uses `packed_file_info_in` for the full record. It releases the handle before
descending or leaving the directory. After a descent, the walker looks
ahead 64 bytes in shallow listings before reopening the parent. If the
next directory appears after at most four files, those entries use
`packed_file_info_at` on a reusable NUL-terminated path. This avoids
[repeated opens in mixed directories](../../../bench/du-next/). The
walker [extends that cutoff to five files](../../../bench/walk-followup/)
when the parent lookup has at most two components. The estimate includes
the operand prefix after skipping leading `./` and counts extra separators
conservatively. Parents deeper than three levels (including the root) or
longer than 32 path bytes skip this lookahead because repeated path
resolution can cost more.
Short tails under 64 bytes, filters requiring full-path matching and failed
handle selections also use full paths. Each retained entry still receives
a metadata lookup before
accounting. The directory type hint only guides selection of the lookup
method. Descendant lookups skip redundant leading `./` components using
one offset per operand. Output, diagnostics, exclusions and path limits
use the original spelling.

The walker can sum hidden regular files and symbolic links in batches,
including below the last visible depth with `-a -d N`. With `-l`, if all
remaining bytes in the listing fit after the parent path and separator,
the walker checks the path limit once for the batch. It still reads each
entry's metadata and uses the returned mode to detect directories, including
symbolic links to directories under `-L`. Longer listings keep the individual
length checks. For allocated space the walker converts each batch from
512-byte blocks to bytes once. The same batch contributes to the parent
and, with `-c`, the grand total.
`-S` keeps subdirectory sizes out of the parent without changing that
grand total. Hard links requiring deduplication still use the inode table.
Timestamp and single-filesystem checks keep individual accounting.

Only an error diagnostic expands a path into individual
cells. Successful visits consume no immutable strings, so the cumulative
length of visited paths is unrestricted. At most 65,536 command-line
operands and one million remembered inode pairs fit.
The first 131,072 keys use a 3 MiB table. Only larger walks need to
populate the remaining 868,928 slots. Both tables are initialized on
first use, so a walk with no keys to remember leaves them untouched.
Duplicate checks always consult the first table, including once full.
The packed listing buffers for all active directories and seven-cell
stack frames share 1,120,192 cells, or 4,120,208 with `-l`. Each frame
starts on a cell boundary. Timestamp tracking adds two cells per frame.
Use stable trees because names can change between metadata reads and
opening a directory. The command reports exhaustion, without spilling to
disk. Display units default to 1,024 bytes. The first of `DU_BLOCK_SIZE`,
`BLOCK_SIZE` and `BLOCKSIZE` in the environment supplies an alternate
default. Explicit switches override the environment. Setting
`POSIXLY_CORRECT` changes the fallback to 512 bytes and stops option
parsing at the first operand. Long options accept unique prefixes.
`-B` accepts positive integers and binary or decimal units through
exabytes, including `-B2KiB`, `-B1KB` and `-BM`. Use `-h` or `--si` for
human-readable values. Positive units above the 64-bit limit fail with
`-B`. Environment defaults using oversized `Z` or `Y` units retain GNU's
saturated divisor without a suffix. The signed threshold parser accepts
units through `Q` when the scaled value fits, including `0QiB`.
Thresholds apply to raw sizes before display
rounding. For example, `-bkt-1KB` includes apparent sizes through 1,000
bytes and prints rounded KiB. Depth and threshold filters affect output
rows while totals still include the measured descendants.

`--files0-from=FILE` reads NUL-separated names, including an unterminated
final name. `--exclude=PATTERN` and `-X FILE` skip matching path components
before charging an inode. An empty `--exclude=` matches the empty final
component of paths ending in `/`. Exclusion files contain one pattern per
line. Trailing whitespace is trimmed and blank lines are skipped. An
embedded NUL ends the pattern but does not start another line.
Pass `-` for stdin. Operand lists stream through a 128 KiB input buffer
and share the reusable path. Oversized names produce a diagnostic and the
walk continues with the next name. Exclusions share the listing workspace. Patterns support literal
bytes, `*`, `?`, backslash escaping, bracket sets, ranges and POSIX classes
in the C locale. Bracket sets also recognize single-byte collating
symbols and equivalence classes such as `[[.a.]-[.c.]]` and `[[=a=]]`.
The walker compiles a single leading `*` followed by literal bytes, such
as `--exclude='*.tmp'`, into a suffix comparison. The star can span
slashes, so the suffix need not begin at a component boundary. For general
globs, a leading star covers every possible starting component in one
match attempt. Other patterns start at the original path or after a run of
slashes. When a star precedes a literal byte, the matcher searches for
that byte before retrying. It still checks overlapping candidates and
tries every position before a class, escape or another wildcard.

With a single exclusion such as `--exclude='*.r?'`, the walker can filter
the packed listing before looking up siblings. It handles a leading star
followed by one to eight literal bytes or single-byte wildcards. It checks
the suffix with one masked word and keeps the original order of surviving
entries. Short names use the parent path as well, since a suffix can span
slashes. This leaves directory-relative metadata lookups available. Other
patterns and combinations keep the full-path matcher.

For a literal suffix without slashes, optionally followed by `?`, the
walker can scan listings of at least 64 bytes in 64-byte blocks. It looks
for name terminators and a required literal byte near each one. It checks
the complete suffix and path limit at each candidate and copies runs of
retained entries together. An unknown directory entry type is encoded
as zero, so the scan ignores zeroes at the start of a record. Suffixes
that can match across a slash keep the individual checks.

`--time` prints each modification timestamp and tracks the latest value
in directory subtotals and the overall total. `--time=access` selects
access time and `--time=status` selects inode change time. The
[Oil calendar](../../lib/time/calendar.oil) handles leap days, ISO week
years and dates before 1970. The grand total and the
ancestors of the first completed record start at the Unix epoch, following
GNU du. Later directories can report earlier timestamps. Use
`--time-style=iso`, `long-iso`, `full-iso` or a custom format such as `--time-style=+%F=%T.%3N`.
`TIME_STYLE` supplies a default when no explicit style is selected.
The formatter accepts up to 4,095 format bytes.
It supports numeric date and time fields, C-locale day and month names,
12-hour and 24-hour clocks, ISO and Sunday/Monday week numbers, Unix
seconds and fractional seconds. C-locale `E` and `O` alternatives use the
ordinary fields for supported pairs. Combine padding and case flags, for
example `%^_12B` for an uppercase month or `%+6Y` for a signed year. The
formatter places spaces before a sign and zeroes after it. A precision
on `%N` truncates the fraction or extends it on the right.
Fields are limited to 4,096 columns.
Other locales and arbitrary GNU date extensions remain outside this subset.

The [time-zone parser](zone.oil) reads optional OS data only with
`--time`. When `TZ` is unset it checks `/etc/localtime`. With `TZ` set
it accepts a simple relative zone name such as `America/Chicago` under
`/usr/share/zoneinfo/`, or a POSIX fixed offset such as `UTC-05:30`.
The POSIX sign is reversed from the displayed UTC offset. Names are
limited to 255 bytes. Absolute paths, dot components and empty components
are rejected. Missing, unsupported or malformed zone data falls back to
UTC. Set `TZ=UTC` to skip zone files.

Explicit POSIX daylight-saving rules work without a zone file, for
example `TZ=EST5EDT,M3.2.0,M11.1.0`. Use `Mmonth.week.weekday` (week 5
means last), `Jn` (1–365, skipping leap day) or a zero-based day including
leap day. Transition times default to 02:00 in the preceding offset and
accept a sign and hours through 167. The default daylight offset is one
hour ahead. Both transition rules are required for a daylight setting.
Explicit rules use the UTC year, anchored at 1970 for earlier dates to
match GNU du on glibc.

Zone files may use TZif versions 1–4 and occupy up to 16,384 cells in
the listing workspace. Recorded transitions cover summer time and
historical offsets. The initial type applies before the first transition.
After the last recorded transition, the walker uses the POSIX footer
of a version 2–4 file when present and valid. A table with no transitions
uses that footer for all dates. Empty, unsupported or malformed footers
leave the final recorded type in effect. Footers are limited to 255
printable non-space ASCII bytes. Leap-aware zone files are unsupported.

## Streaming metadata

From the repository root on Linux x64, use the [record reader](main.oil)
to sum a stream of device numbers, inode numbers and sizes. Use the ARM64
seed on ARM64. The compiler creates a new output path.

```sh
bootstrap/seeds/oil-linux-x64 build bootstrap/tools/odu/inodes.oil \
    bootstrap/tools/odu/main.oil -o ./odu-accumulate
printf '1 7 100\n1 7 100\n2 7 300\n' | ./odu-accumulate --capacity 2
```

This prints `400`. The second record repeats a key. The third has the same
inode on a different device and contributes its full size.

Supply regular file or link metadata using GNU stat, for example
`stat -c '%d %i %s' -- file1 file2 | ./odu-accumulate`. The example
itself accepts metadata on stdin and never opens paths. It counts apparent
bytes when the third field is a byte size. To sum allocated blocks, supply
the block count as the third field instead.

Each nonempty line must contain three unsigned decimal 64-bit fields
separated by spaces or tabs. The reader accepts LF, CRLF or a final line
without a newline and keeps partial fields across 4096-byte reads. It
prints the full decimal sum, even when the high word is nonzero. The
default limit is 65,536 distinct pairs. `--capacity N` accepts 1 to
1,396,728 pairs after reserving 4,112 workspace cells for input and
parsing. Invalid input, read errors and excess unique keys cause status 2
and a diagnostic on stderr. No partial total goes to stdout.

## Using the table

Build `inodes.oil` before the calling program. Allocate a non-overlapping
range starting at `base` in the caller’s workspace. Use a separate range
for each independent total, for example when resetting per-root state.
All parameters and counters are unsigned 64-bit integers. Only
`odu_cells` is pure. Other calls need the `native` effect.

| Function | Result |
| --- | --- |
| `odu_cells(capacity)` | Required workspace words for 1 to 1,398,099 distinct entries, or 0 for an invalid capacity. |
| `odu_reset(base, capacity)` | `ok(0)` initializes or clears the range. `err(1)` rejects an invalid range before writing. |
| `odu_record(base, device, inode, amount)` | `ok(1)` charges a new pair, `ok(0)` ignores a duplicate, `err(2)` rejects an additional pair at capacity. `err(1)` indicates an invalid range or table state. |
| `odu_count(base)` | Number of distinct pairs. |
| `odu_low(base)`, `odu_high(base)` | Exact total as `high × 2^64 + low`. |
| `odu_total(base)` | Total saturated at the largest unsigned 64-bit value. |

Initialize before using a table and keep its entire range private. Lookups
use a scratch cell. Concurrent calls on one table are unsupported. Duplicate
amounts are ignored even if they differ from the first amount. Use a
consistent unit, such as apparent bytes or 512-byte allocation blocks,
throughout a run.

The table contains six header words and two words per slot. A hash chooses
the first slot, then linear probing compares both original words exactly.
No deletion takes place between resets. The pair `(0, 0)` has its own
membership flag, so every possible pair is representable. A full probe lap
terminates with an error. Adversarial collisions can still make a lookup
linear in capacity.

## Verification

Run `bootstrap/tools/odu/verify.sh` from the repository root. The CLI
needs [Oil 70e9eb7](https://github.com/nearbycoder/oil/tree/70e9eb7/bootstrap)
or newer. It lists entries and checks sibling metadata through the same
handle before closing it to descend. The [CLI tests](check_cli.py) use Python 3.11+
and GNU du to check shuffled records, wide totals, input failures, hard
links, a symlink and a sparse file larger than 5 GiB.
The [walker tests](check_walk.py) also compare output bytes and exit status
on real directories with nested symlink cycles, FIFOs, non-UTF-8 names,
hard links, failure paths and 128 levels of nesting. A separate group
limits the walker to one descriptor in addition to standard input,
output and error during traversal, including failed lookups. Two cases exceed
8 MiB of cumulative path bytes using streamed operands and children under
a 3,800-byte root. They include all
[30 general disk usage cases](../../../tests/cases/odu-sizes.json)
and [80 edge cases](../../../tests/cases/odu-edge.json).
The [zone parser tests](check_zone.py) use synthetic tables based on
[RFC 9636 section 3](https://www.rfc-editor.org/rfc/rfc9636.html#section-3)
to check signed and 64-bit transitions, malformed records, truncated
headers, optional rule footers and invalid type or designation indexes.
The walker comparisons include both historical and post-2038 dates
when system zone files are present. The parser checks use a
[test-only entry point](test_zone.oil) with private files.
Diagnostic wording differs from GNU du.
On x64, set
`QEMU_AARCH64` to an absolute path to run ARM64 and check both compilers'
output byte for byte. On ARM64 the corresponding variable is
`QEMU_X86_64`. The [tests](test.oil) exercise full-hash collisions,
probe wraparound, the workspace boundary, independent tables, duplicate
hard links at capacity, reset and carry across multiple words.

## Million-entry replay

[The benchmark](million.oil) initializes a table, records 62,500 inode
numbers on each of 16 devices and replays all one million keys in reverse
order. The first amounts run from 1 to 1,000,000. Every second amount is
the maximum unsigned 64-bit value. The executable checks every decision.
The harness checks the final count, total of 500,000,500,000 and workspace
size of 3,000,008 cells (24,000,064 bytes). This leaves 1,194,296 cells
for a caller. The regular verification script runs the same workload.

For the optional measurement, run from this directory on Linux with an
available CPU. The [measurement parent](../../../bench/meter.c) needs a
C compiler. The measured child is a freestanding Oil executable.

```sh
taskset -c 8 ./measure.sh
```

[Two batches](million-x64.txt) on 11 December 2026 used CPU 8 of an AMD
Ryzen AI Max+ 395 on Linux x86-64 7.2.10 and the [Oil seed at
2c1d73d](https://github.com/nearbycoder/oil/tree/2c1d73d/bootstrap).
Each batch used two warmups and eleven fresh timed processes. Across all
22 samples, median peak RSS was **24,588 KiB**, median wall time was
162.03 ms and median CPU time was 161.47 ms. The timings cover process
startup, reset, insertion, duplicate checks and final output. The machine
was shared. These synthetic measurements exclude filesystem traversal
and cannot establish the speed of a complete disk usage command.
