# Freestanding ogrep traversal

The Linux x64 and ARM64 search commands share [paths.oil](../paths.oil). It walks
directories iteratively in depth-first order. By default an in-place heapsort
orders each directory by unsigned filename bytes. It follows symlinks only on request.
When following a link, it checks the device and inode against active ancestors
so that a cycle is an error while sibling aliases remain searchable. With
`--one-file-system`, the walk skips directories on other devices. A link to a
regular file on another device can still match.

## Using the walker

The caller defines the first function below before compiling the traversal
module. The module provides the remaining functions.

```oil
fn search_file(path: bytes) -> u64 needs { native, stdin, stdout, fs }
fn path_glob(pattern: bytes, insensitive: bool) -> unit needs { native }
fn path_glob_not(pattern: bytes) -> unit needs { native }
fn path_ignore_file(file: bytes) -> unit needs { native }
fn path_select_type(name: bytes, exclude: bool) -> unit needs { native }
fn path_type_clear(name: bytes) -> unit needs { native }
fn path_type_add(spec: bytes) -> unit needs { native }
fn path_types_ready() -> unit needs { native }
fn path_type_list() -> unit needs { native, stdout }
fn walk_paths(path: bytes) -> unit needs { native, stdin, stdout, fs }
```

Initialize cell 120 to 1 once per invocation. Register all globs, explicit
ignore files, type definitions and selectors in argument order. Set the
`insensitive` parameter of `path_glob` only for `--iglob`. Use cell 185
for `--glob-case-insensitive`. After registration call `path_types_ready()`
before processing operands, even if all are explicit files. For `--type-list`,
call `path_type_list()` and exit successfully if it returns.

Pass an empty string for
the implicit current directory and `"."` for an explicit dot to retain the
`./` output prefix. The caller handles explicit file operands directly.

`search_file` returns 0 for a selection, 1 for no selection and 2 for an error.
The walker combines these statuses in cell 120 across all roots. Errors take
precedence except when a quiet search finds a match. The walker reports errors
through status only. Output written before a traversal error is retained.

| Shared cell | Meaning |
| --- | --- |
| 9 | Quiet |
| 12 | NUL terminator in file listings |
| 120 | Aggregate status |
| 121 | Include hidden paths |
| 122 | Follow symlinks |
| 123 | Disable automatically discovered ignore files |
| 124 | Maximum depth plus one, or zero for unlimited |
| 125 | Inclusive maximum file size in bytes plus one, or zero for unlimited |
| 126 | List files without searching their contents |
| 127 | Optional packed ANSI prefixes prepared by the CLI, zero for plain listing |
| 176 | Disable parent rules, retaining repository detection |
| 177 | Disable version control rules |
| 178 | Disable `.ignore` and `.rgignore` |
| 179 | Disable `.git/info/exclude` |
| 180 | Allow `.gitignore` outside a repository |
| 181 | Fold ASCII case for automatically discovered ignore rules |
| 182 | 0 path, 1 reverse path, 2 directory order, 4–5 modification time, 6–7 access time |
| 183 | Stay on the root device when descending |
| 185 | Fold ASCII case for all command-line globs |
| 186 | Disable explicit ignore files |
| 187 | Listing separator byte plus one, or zero for the default slash |

Boolean switches use 1 for enabled and 0 for disabled.

Time sorting is a CLI operation. The walker visits directories in filesystem
order, saving each selected path with its timestamp. After all roots the
CLI sorts the saved indexes and lists or searches the files. Odd time modes
reverse the timestamp comparison. Ties always retain the order of discovery.
The stored recursive flag keeps binary detection separate for discovered
files and explicit filenames.

## Selection rules and limits

Command-line globs take precedence. The last matching glob wins within its
group. Ripgrep applies `--iglob` overrides after the ordinary `-g` and `-G` group
regardless of their order on the command line. Supported
syntax includes exclusions with `!`, escapes, `?`, `*`, recursive `**`
components, bracket ranges and nested brace alternatives. Matching is byte
oriented. A question mark consumes one byte. Case folding covers ASCII, and
POSIX named character classes have no special meaning.

Ignore sources in descending priority are `.rgignore`, `.ignore`, `.gitignore`,
`.git/info/exclude` and explicit `--ignore-file` rules. The nearest file and
latest matching rule win within a source. An explicit file resolves patterns
from the working directory and remains case-sensitive. Missing explicit
files are nonfatal. The walker skips them without printing a warning.

A `.git` or `.jj` marker starts a new scope for version control rules.
For a linked worktree, a regular `.git` file naming a Git directory and
its `commondir` file locate the shared `info/exclude`. Relative `gitdir`
paths start at the working directory, and relative `commondir` paths start
at the Git directory. Each metadata file is limited to 4,095 bytes. For
named relative roots the walker probes ancestor prefixes starting at the
working directory. It does not read global Git settings, scan above those
prefixes or inherit ancestor rules for absolute roots.

The built-in catalog follows the 231 file type names and filename patterns
reported by `rg 16.0.0 --type-list`. A custom definition accepts a glob such
as `oil:*.oil` or a list such as `code:include:rust,py`. Includes retain
the definitions in effect when added. Selectors are resolved after parsing
and the last applicable selector wins. An ignored file remains excluded
from a type selection. A matching positive type can select a hidden file
inside a visible directory. Hidden directories remain skipped by default.

| Resource | Bound |
| --- | --- |
| Path, glob or custom type definition | 4,095 bytes each |
| Scratch space and path buffer | Cells 2,600,000 through 2,619,999 |
| Globs, brace expansions, type data and explicit ignore filenames | 80,000 cells starting at 2,620,000 |
| Active directory stack, entry indexes and ignore data | 800,000 cells starting at 2,700,000 |
| Time sorting | Cells 3,500,000 through 4,194,303, shared with `--in` and `--in0` |
| Immutable byte snapshots | 8 MiB shared across the process |

Directory records are packed. Each entry uses its filename length plus
two bytes for type and terminator, plus an eight-byte sort index. The
directory stack and ignore sources share the 800,000 cells. Listing output
uses a 6,400-byte buffer, flushed at complete filename boundaries and before
returning from each root.

Each active ignore source uses one cell per input byte and six cells per
accepted rule. Individual rules longer than 4,095 bytes are skipped. Stack
space is reused on ascent. Oversized command-line globs exit with status 2.
An oversized path or exhausted directory stack records an error and skips
the affected entry or subtree. Immutable snapshots persist for the life of
the process. Directory and metadata reads use borrowed cell paths and
need no snapshots. A call to `search_file` still needs a snapshot, as do
reads of ignore sources and linked worktree metadata.

Time sorting stores two timestamp cells, a length and recursive flag in
one cell, one index cell, and the filename rounded up to whole eight-byte
cells. Records grow upward after any input lists and indexes grow downward.
An overlap returns status 2 before the first search.

## Verification

From the repository root, run the independent driver with Python 3 and
ripgrep on Linux.

```sh
python3 bootstrap/tools/ogrep/paths/verify.py
```

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the corresponding
user-mode emulator executable to exercise both seeds and both binaries.
Each available seed builds both targets. The harness checks that both seeds
produce identical bytes per target when both run.

The private [driver](driver.oil) selects fixtures up to 8,192 bytes containing
a literal `X`. This isolates file selection, output order and exit status
from the main CLI and regex engine. The reference runs use `rg --files` or
`rg -Fl X` with explicit path ordering. Two whitespace cases pin ripgrep 16
semantics on earlier reference versions. Complete type-list comparisons
run only with ripgrep 16. A separate-device test runs when
`/dev/shm` is writable and on another device. Local safety checks cover
capacity failures and non-regular files without relying on ripgrep's limits.

## Timing the integrated CLI

Build the [freestanding ogrep binary](../README.md) first. From the repository
root, supply its path to the [listing benchmark](benchmark.py).

```sh
python3 bootstrap/tools/ogrep/paths/benchmark.py bootstrap/tools/ogrep/ogrep --repeats 10
```

The benchmark creates temporary trees with 10,000 files in one directory,
100 directories of 100 files, 8,000 long names, and 10,000 mixed names with
ignore and negation rules. Two additional nested runs use `-g '*.rs'` and
`-t rust`. Every workload requires successful exit and identical sorted
output before timing. Each timed run includes process startup, writes to
the null device and alternates execution order between repetitions. JSON
includes individual wall times, medians, file counts and output digests.
These measurements cover warm-cache listings on the current host. They
do not measure content search or other operating systems.
