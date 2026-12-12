# Lexical paths in Oil

The caller selects the syntax with a `windows: bool` argument. Use
`false` for POSIX paths on Linux or macOS and `true` for Windows.
Processing is independent of the host OS and uses no filesystem calls.
A lexical comparison cannot establish filesystem identity or enforce
directory containment. Symlinks, junctions, mount points and case rules
can all affect real lookup.

## Command-line example

Build [opath](example.oil) from this directory with the matching seed
for your CPU. Each invocation processes one path or pair.

```sh
../../seeds/oil-linux-x64 build layout.oil parts.oil normalize.oil join.oil compare.oil example.oil -o ./opath
./opath posix normalize /src/lib/../tests/
# /src/tests
./opath windows resolve D:/src/app ../lib
# D:\src\lib
./opath windows relative //h/s/src/lib //H/S/out
# ..\..\out
```

Single-path commands are `normalize`, `components`, `anchor`, `volume`,
`basename`, `parent`, `stem` and `extension`. Use `join`, `resolve`,
`relative` and `common` with two paths, or `replace-extension` with a
path and a suffix. Results end in a newline. The `components` operation
returns one line per component after the anchor. Invalid input produces
a diagnostic on stderr and exits 2. Put `--zero` before the syntax
name for NUL-terminated records, for example
`./opath --zero posix components "$path"`. This preserves embedded
newlines and non-UTF-8 bytes.

## Roots

Build [layout.oil](layout.oil) before the caller. Pass NUL-free
`bytes` of at most `path_limit()` (4096 bytes). This is a library
limit. It does not imply the host will open a name of this length.
`path_kind(text, windows)` returns a checked numeric kind.

| Kind | Example | Rooted | Absolute |
| --- | --- | --- | --- |
| 0 | `tmp/log`, empty input | No | No |
| 1 | `/tmp`, `///tmp` | Yes | Yes |
| 2 | `//tmp` on POSIX | Yes | Yes |
| 3 | `C:tmp` | No | No |
| 4 | `\tmp` on Windows | Yes | No |
| 5 | `C:\tmp` | Yes | Yes |
| 6 | `\\host\share` | Yes | Yes |

`path_rooted` and `path_absolute` have the same arguments and return
`ok(1)` or `ok(0)`. `path_volume_end` returns the byte length of
the drive or UNC prefix, zero for a path with no volume. `path_separator(windows)`
returns the canonical separator byte and `path_is_separator(byte, windows)`
recognizes separators. Windows accepts slash and backslash.

A UNC volume must have both a server and share separated by exactly
one separator. Its length excludes any trailing separator. Empty, `.`,
`..` and `?` anchor names are rejected. Windows extended and device
namespaces such as `\\?\` and `\\.\` are unsupported.

Error 1 means an oversized input and error 2 an unsupported or malformed
Windows anchor. The library treats component names as opaque bytes.

## Byte spans

Add [parts.oil](parts.oil) after the layout file.
`path_anchor_end(text, windows)` counts the volume plus the root separator when present. A
POSIX double root counts two separators. A bare UNC volume needs no
trailing separator.

`path_span(text, first, end)` checks a half-open byte range and returns
one compact value. Recover the byte offsets with `path_span_start(span)`
and `path_span_end(span)`. There is no Unicode boundary check.
`path_copy(text, span, start, capacity)` needs `native` and writes one
byte per cell without a terminator. It checks the span against the supplied
text and checks the entire destination before writing. The returned count
may be zero. Error 3 indicates a bad source range. Error 4 indicates a
short or invalid destination.

`path_basename(text, windows)` and `path_parent(text, windows)`
return source spans. They ignore trailing separators, keep dot names
literal and leave interior separator spelling unchanged. A root has an
empty basename and is its own parent. The parent of a single relative
name is empty. The parent of `C:folder` is `C:`.

`path_stem(text, windows)` and `path_extension(text, windows)` split
the basename at its final dot, including the dot in the extension.
Leading dots remain part of the stem. Thus `.config` has no extension,
`a.tar.gz` has `.gz` and `a.` has `.`.

For iteration, `path_index(text, windows, start, capacity)` writes one
span per nonempty component after the anchor. The result is the number
of spans. Read each with `cell(start + i)` and pass it to `path_copy`
or inspect its endpoints. The index preserves `.` and `..` as names.
It needs `native` and leaves the output untouched on error. A capacity
of 2048 components is enough for any supported input.

`path_replace_extension(text, suffix, windows, start, capacity)` writes
the original path through the end of the stem and appends the supplied
suffix. It needs `native` and no scratch. Use an empty suffix to remove
an extension. A nonempty suffix must begin with a dot and contain no
path separators. Error 7 indicates a bad suffix or an unsuitable leaf
(empty, `.`, `..` or a path ending in a separator). The destination
may need 8192 cells when both inputs reach their maximum lengths.

## Normalization

Add [normalize.oil](normalize.oil) after the layout and parts files.

`path_normalize(text, windows, work, start, capacity)` needs `native`.
Reserve `path_workspace()` (8196) cells at `work`. Supply a separate
destination at `start`. The scratch and destination ranges must fit
entirely and must be disjoint. Success returns `ok(length)` with one
byte per destination cell, no terminator. A short or overlapping
destination gives `err(4)`. Scratch contents are unspecified after a
call. An error leaves the destination untouched.

Normalization merges separators, removes `.`, cancels a name with the
following `..` and discards parent steps above a root. An unmatched
parent survives in a relative path. An empty relative path becomes
`.`, a drive alone stays `C:`, and a bare UNC volume gains its root
separator. On Windows, if removing components would expose a drive-like
name at the start of a relative path, the output keeps a leading `.\`.
For example, `logs/../c:today` becomes `.\c:today`.
An output of 4097 cells covers every supported single input.

## Joining

Add [join.oil](join.oil) after normalization. Use
`path_join(left, right, windows, work, start, capacity)` with the
same buffer contract and `native` effect. The normalized result can
occupy 8193 cells. Both inputs must be well formed.

An absolute right side replaces the left. A Windows root-relative
right side keeps the left volume. A drive-relative right side inherits
the left components only on a matching drive, ignoring ASCII letter
case. Thus joining `C:/a/b` with `c:../k` yields `c:\a\k`, while
joining it with `D:k` yields `D:k`. Joining never consults the current
directory or per-drive process state.

`path_resolve(base, text, windows, work, start, capacity)` requires an
absolute base and produces an absolute result. An incomplete base or
an input like `D:foo` without an explicit base on drive D gives error 5.
An absolute replacement on another drive is allowed. This is lexical
resolution only and does not follow links.

## Comparisons

Add [compare.oil](compare.oil) after normalization.
`path_common(left, right, windows, work, start, capacity)` returns
the longest shared path in whole components. Both operands must be
absolute (error 5). Distinct roots give error 6, including `/` versus
`//` on POSIX or different Windows volumes. Comparison folds ASCII
letters only on Windows, preserving the left operand’s spelling in
the result. Non-ASCII text compares byte for byte.

`path_equal(left, right, windows, work)` and
`path_is_prefix(base, target, windows, work)` return `ok(1)` for a
match or `ok(0)` for a mismatch, including a different root. Equality
counts as a prefix. `/a` is a prefix of `/a/b` but not of `/ab`.
Both need absolute inputs and the same scratch space as normalization.
These predicates are unsuitable for filesystem access control.

`path_relative(base, target, windows, work, start, capacity)` treats
the base as a directory. It emits one `..` per unmatched base component,
then the unmatched target components. Equal paths give `.`. A result
can take 10,239 cells, for example 2048 parent steps before a 4095-byte
name. Results longer than 4096 bytes exceed the library's input limit.
A Windows result starting with a drive-like component gains a leading
`.\` to preserve its relative interpretation.

## Tests

Run `./verify.sh` for differential checks against Python's `posixpath`
and `ntpath`, explicit edge cases and workspace canaries. The generated
[round-trip tests](tests/laws.oil) repeat normalization, resolve relative
paths and verify shared components across 2000 pairs of absolute paths.
The compiler checks that syntax and source-span queries need no effects,
and that transformations need only `native` for the caller's workspace.
All file and environment access stays outside the library.
Tests use Python. The library and command require only Oil.

Use `QEMU_AARCH64` on x64
or `QEMU_X86_64` on ARM64 to execute the other target as well and
check byte-identical compiler output.
