# Freestanding ofd

This command discovers files with the Linux Oil seeds. The entire implementation
is Oil, including option parsing, matching, the traversal stack, sorting and
buffered output. It reads packed names with `packed_dir_read` and asks
`file_info` for metadata only when required. No external program, C runtime
or regex library is linked into the executable.

Check and build the full command from the repository root in Bash on Linux
x64. Replace `oil-linux-x64` with `oil-linux-arm64` to build on ARM64.
The output path must be new.

```bash
(
  set -eu
  oil=bootstrap/seeds/oil-linux-x64
  sources=(bootstrap/lib/time/{calendar,arithmetic,parse}.oil
           bootstrap/lib/utf8/codec.oil bootstrap/lib/utf8/unicode/{fold_data,classify}.oil
           bootstrap/tools/ofd/{options,filter,walk,main}.oil)
  strict=(--must-use --strict-borrows)
  "$oil" check --json --all "${strict[@]}" "${sources[@]}"
  "$oil" build "${strict[@]}" "${sources[@]}" -o ./ofd
  ./ofd -j 1 -H -I -t f '' .
  ./ofd -j 1 -H -I -t f -e rs '' .
  ./ofd --glob -I -tf '*.oil' bootstrap
)
```

The first two searches use the arguments in the [three-way CLI
benchmark](../../../bench/run.py). The [hosted command](../../../tools/ofd)
has a broader set of options. Timings for that command do not apply here.

## Supported behavior

- Supply a pattern followed by one or more roots, or omit both to search the
  current directory. Alternatively, repeat `--search-path` to supply roots.
  `-C` or `--base-directory` resolves relative roots and explicit ignore files
  under another directory. `--` ends option parsing. `-H` includes hidden entries.
  As in fd, a name that starts and ends with a dot, such as `.config.`,
  remains visible without `-H`.
  `-u` selects `-HI`. Traversal is single-threaded and accepts `-j 1`.
- `-a` canonicalizes the selected roots for absolute output. `-p` searches
  the full path. Child symlinks retain their distinct names and recursive
  globs like `-pg '**/src/**/{lib,main}.rs'` can cross directory boundaries.
- `-t` selects files, directories, symlinks, sockets, FIFOs, block or character
  devices. `-te` selects empty files or directories and `-tx` selects executable
  files. Repeat `-e` to include multiple case-insensitive extensions.
- `-o` or `--owner` accepts `USER:GROUP` with optional sides. Prefix
  either with `!` to invert it. Use numeric IDs or names from local
  `/etc/passwd` and `/etc/group` files up to 1 MiB each.
- Repeated `-S` bounds intersect. For example, `-S+1k -S-1KiB` includes
  1,000 through 1,024 bytes. Supported units run from bytes to terabytes
  or tebibytes. Overflowing sizes are rejected.
- `--newer` and `--older` compare modification times with strict bounds.
  Use `@SECONDS` or an RFC 3339 timestamp for an absolute instant with
  nanosecond precision. Dates and times without an offset use UTC, which
  can differ from fd's local timezone. Relative bounds such as
  `--changed-within=1h30m` and `--older=2weeks` use a shared millisecond
  clock reading. The duration units must descend from years through
  nanoseconds. Fractional hours, minutes and seconds are supported.
- `-L` follows directory links while detecting cycles against the active
  ancestor chain. Multiple paths to the same target remain distinct.
  `--min-depth`, `--exact-depth`, `-d`, `--one-file-system` and `--prune`
  control descent.
- Rules in `.fdignore`, `.ignore`, `.gitignore` and `.git/info/exclude` support
  nesting, negation, anchors, directory suffixes, character ranges and `**/`.
  Ignore files and `-E` accept nested brace choices such as
  `{src,test}/**/*.{o,tmp}`. Escape literal braces and commas with a backslash.
  Supply more rules with `--ignore-file`, exclude globs with `-E`, or skip
  marked subtrees with `--ignore-contain`. `-I` disables automatic ignore
  files. `--no-ignore-vcs`, `--no-require-git` and `--no-ignore-parent` adjust
  which rules load. Each root inherits rules from its physical ancestors,
  including directories above the working directory. Anchored rules use
  that physical path even when the root is a symlink or output is relative.
  Linked Git worktrees can inherit shared `info/exclude` rules
  through `commondir`. Global `fd/ignore` and `git/ignore` files load under
  `XDG_CONFIG_HOME` or `$HOME/.config`.
- Patterns use Unicode smart case with `-i` and `-s` overrides.
  `-F` selects literal substring matching, `--exact` matches the full basename,
  and `-g` supports `?`, `*`, character ranges and brace alternatives. Add
  required patterns with `--and`. Regex searches support anchors (`^`, `$`,
  `\A`, `\z`), word boundaries (`\b`, `\B`, `\<`, `\>` and the named
  `\b{start}`, `\b{end}`, `\b{start-half}`, `\b{end-half}` forms), groups,
  alternation, ASCII POSIX classes, class intersection, escapes such as
  `\d`, and counted or unbounded repetitions. Hexadecimal escapes accept
  two, four or eight digits with `\x`, `\u` or `\U`, respectively, or a
  braced scalar such as `\x{1F642}`. These escapes and `\a \t \n \v \f \r`
  work both as literals and as endpoints of bracket ranges. Brackets also
  accept Unicode properties, for example `[\p{Greek}\d_]`.
  Use inline or scoped `i`, `m`, `s` and `R` flags for case,
  multiline anchors, dotall and CRLF handling, for example `(?m-s:^foo.$)`.
  Dot matches newlines by default. Lazy suffixes and the `U` flag leave
  the set of paths unchanged. `-u` within regex flags switches word
  boundaries and shorthand classes to ASCII. It does not enable arbitrary
  byte matching. A Thompson state machine visits each instruction at most
  once per input position. Regex and fixed-string matching use Unicode
  scalars. Case-insensitive POSIX classes include Unicode equivalents of
  their ASCII members unless the group disables Unicode with `-u`.
  Globs use bytes and ASCII folding. Unicode properties include
  `\p{L}`, `\p{Greek}`, `\p{Nd}`, and their negations. This is a subset
  of fd's regex syntax. See the shared
  [Unicode tables](../../lib/utf8/unicode) and their
  [license](../../lib/utf8/unicode/LICENSE.txt).
- `-0` gives NUL-delimited output. `--path-separator` selects a custom field
  separator. `--format` accepts `{}` for the path, `{/}` for the basename,
  `{//}` for the parent and `{.}` or `{/.}` for path or basename without
  its final extension. Double braces to escape them. Templates and custom
  separators replace malformed UTF-8, while plain output preserves raw bytes.
  `--hyperlink=always` wraps each label in a percent-encoded file URL.
  The host comes from Linux procfs when available.
- `--stream` skips sorting and flushes the first match, including its newline
  or NUL, as soon as it is rendered. Later matches use the normal 32 KiB
  output buffer. For example, `./ofd --stream -HI0 -tf -F part000. .` lets a
  pipe consumer start processing a sparse listing while the search continues.
  Discovery order follows the supplied roots and a depth-first walk in
  filesystem order. A finite result limit still reverses each directory's
  entries before selection. Order can vary between filesystems and runs.
  `-q` still suppresses all output. This option is specific to freestanding ofd.
- `-l` or `--list-details` prints permissions, link count, owner, group,
  human-readable size, modification time, path and any symlink target.
  Oil renders the listing directly. As with fd and GNU `ls -lhd`, a
  followed link still shows its own metadata. Relative names normally
  start with `./`. Use `--batch-size N` to sort and align each group of N
  results separately. Zero selects the largest available batch.
  Details conflict with `-a`, `-0`, `-q`, `-1`, `--max-results`, `--format`
  and `--stream`.
  Output uses plain text, C-locale ordering and UTC. `TIME_STYLE` accepts
  `iso`, `long-iso` and `full-iso`. Other values use the default date style.
  Detailed listings read local account files up to 64 KiB each and fall
  back to numeric IDs. They omit ACL markers and show sizes for device
  nodes instead of major and minor numbers.
- `-c always` or `--color=always` colors directory prefixes, basenames and
  trailing directory separators separately. The built-in palette covers
  common file suffixes, executables, symlinks, broken links, FIFOs and
  sockets. It is a subset of fd's theme. `--color=auto` stays plain.
  Hyperlink auto mode follows forced color, even with `--format`, which
  emits uncolored template text.
- When `LS_COLORS` is set, forced color starts with standard file-type
  defaults and applies colon-separated indicators and suffixes. For example,
  `LS_COLORS='di=01;34:*.rs=38;5;48:or=31' ./ofd -calways` styles directories,
  Rust sources and broken links. Numeric styles include attributes,
  standard and bright colors, 256-color indices and RGB foregrounds and
  backgrounds. Unknown keys are ignored. Non-numeric values disable the
  corresponding style. Literal terminal escapes and custom output wrappers
  are unsupported.
- `-q` suppresses output and exits 1 on no match. Ordinary searches
  exit 0 even when empty. Invalid roots alone exit 1. Parser and workspace
  failures exit 2. `--max-results` and `-1` stop at a discovery-order limit.
  `--show-errors` prints directory read failures and symlink cycles to stderr.
  Diagnostic text is specific to Oil.
- If a write to stdout or stderr returns an error, ofd stops immediately
  with status 2. This includes help, version and warning messages. A closed
  descriptor has no effect until ofd writes to it. If a later diagnostic
  fails during `--stream`, the first flushed record remains visible and ofd
  discards any pending output. With default signal handling, a broken pipe
  can terminate ofd with `SIGPIPE` before the write returns.

For a full option summary, run `./ofd --help`. External command execution
and parallel traversal are unsupported.

## Bounds and verification

The active path uses at most 4095 bytes. The maximum root count is 1024
and 64 extensions of up to 255 bytes fit. The traversal stack holds up to
4096 frames. Directory records for active ancestors share 21,514,432
packed bytes. Ordinary file listings copy selected names directly from
those records into 32 KiB output batches after the ordering cutoff.
For plain regular files with no active ignore rules or metadata filters,
a single ASCII basename literal can match directly in the packed listing.
This includes fixed strings, exact names, literal regexes with optional
`^` and `$` anchors, and literal globs with optional leading or trailing
`*`. Literals of up to eight bytes use a single masked word comparison.
Only ASCII letters can have their case bit masked. Case-insensitive Unicode
searches use the general matcher when a filename contains non-ASCII bytes.

For other single basename patterns in these listings, the matcher caches
Thompson transitions for ASCII bytes across files. It stores up to 93
states, including the initial state, with 2,000 cells for their queues.
On a non-ASCII byte it retries the name with the general matcher.
Exhausting either cache limit disables caching for the rest of the walk
without affecting which files match.
Up to 128 search patterns share 4,096 bytes including one byte of bookkeeping
per extra pattern. The compiler accepts up to 256 nested groups including
the outer expression, 8,192 instructions and repeat counts through 4,096.
Automatic and explicit ignore files may each contain 65,536 bytes.
Active rules and pending brace expansions share 250,000 cells, including five
cells per completed alternative for metadata. Large products of alternatives
can exhaust this space and exit 2.
Colors have 3,968 cells for normalized SGR strings including length cells
and 3,000 cells for suffixes including two cells per rule. A single style
accepts up to 256 numeric parameters, each between 0 and 255.
Directory snapshots use the bootstrap runtime's 8 MiB arena. Metadata
filters use `file_info_at` directly on the reusable path. Each child
directory releases its listing storage on return. By default, ofd sorts
up to 1,000 results by path components when they fit the 995,000-cell
staging area.
Larger listings stream in discovery order. fd also has a time cutoff for
sorting, so slow or limited walks can differ in order or selected paths.
Detailed listings use a separate batch limit of 32,768 results and
800,000 cells for names, metadata and link targets. A full batch is printed
and its storage reused. For detailed batches and result limits, entries
within each directory are visited in reverse kernel order as in `fd -j1`.

Run `bootstrap/tools/ofd/verify.sh` with Python 3 and fd available. It checks
the linked sources and builds both Linux targets with `--must-use` and
`--strict-borrows`, then validates both ELF images. Set `QEMU_AARCH64` on
x64 or `QEMU_X86_64` on ARM64 to a user-mode emulator to repeat the check
and builds with the other seed, compare executable bytes and run both
targets. The tests cover closed descriptors, broken pipes, diagnostic text
and which records reach stdout before a write failure. They compare output
and status on private trees, nested patterns and ignore rules, the ordering transition,
raw Unix filenames, link cycles and the 16,384-file fixture. The fixture
checks file and extension listings, anchored regexes, alternation, character
classes, a glob and a literal substring. Detailed output is compared with
both fd and GNU ls. Large listings and `--stream` compare sorted records
with fd. A separate test checks the first flush and subsequent ordering
using a diagnostic from a later root as a marker. The
[latency study](../../../bench/agent/ofd-latency/) times complete records
arriving through a pipe.
