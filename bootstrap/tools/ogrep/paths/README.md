# Freestanding ogrep traversal

The Linux x64 and ARM64 search commands share [paths.oil](../paths.oil). It walks
directories iteratively in depth-first order, sorting each directory by unsigned
filename bytes with an in-place heapsort. It follows symlinks only on request.
When following a link, it checks the device and inode against active ancestors
so that a cycle is an error while sibling aliases remain searchable. With
`--one-file-system`, the walk skips directories on other devices. A link to a
regular file on another device can still match.

## Using the walker

The caller defines the first function below before compiling the traversal
module. The module provides the other two.

```oil
fn search_file(path: bytes) -> u64 needs { native, stdin, stdout, fs }
fn path_glob(pattern: bytes, insensitive: bool) -> unit needs { native }
fn walk_paths(path: bytes) -> unit needs { native, stdin, stdout, fs }
```

Initialize cell 120 to 1 once per invocation. Register command-line globs in
argument order before walking any directory operands. Pass an empty string for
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
| 123 | Disable ignore files |
| 124 | Maximum depth plus one, or zero for unlimited |
| 125 | Inclusive maximum file size in bytes plus one, or zero for unlimited |
| 126 | List files without searching their contents |
| 176 | Disable parent rules, retaining repository detection |
| 177 | Disable version control rules |
| 178 | Disable `.ignore` and `.rgignore` |
| 179 | Disable `.git/info/exclude` |
| 180 | Allow `.gitignore` outside a repository |
| 181 | Match ignore rules without ASCII case distinctions |
| 182 | Reverse path order |
| 183 | Stay on the root device when descending |

All switches use 1 for enabled and 0 for disabled.

## Selection rules and limits

Command-line globs take precedence. The last matching glob wins. Supported
syntax includes exclusions with `!`, escapes, `?`, `*`, recursive `**`
components, bracket ranges and nested brace alternatives. Matching is byte
oriented. A question mark consumes one byte. Case folding covers ASCII, and
POSIX named character classes have no special meaning.

Ignore sources in descending priority are `.rgignore`, `.ignore`, `.gitignore`
and `.git/info/exclude`. The nearest file and latest matching rule win within
one source. A `.git` or `.jj` marker starts a new scope for version control
rules. For named relative roots, the walker checks ancestor prefixes starting
at the working directory. It does not scan above those prefixes, inherit
ancestors for absolute roots, read global Git settings or resolve a linked
worktree's common Git directory. Hidden components are skipped by default.
An explicit positive match or ignore negation can admit a hidden component.

| Resource | Bound |
| --- | --- |
| Path or command-line glob | 4,095 bytes each |
| Scratch space and path buffer | Cells 2,600,000 through 2,619,999 |
| Ordered globs, including intermediate brace expansions | 80,000 cells starting at 2,620,000 |
| Active directory stack, entry indexes and ignore data | 800,000 cells starting at 2,700,000 |
| Immutable byte snapshots | 8 MiB shared across the process |

Each active ignore source uses one cell per input byte and six cells per
accepted rule. Individual rules longer than 4,095 bytes are skipped. Stack
space is reused on ascent. Oversized command-line globs exit with status 2.
An oversized path or exhausted directory stack records an error and skips
the affected entry or subtree. Immutable snapshots persist for the life of
the process. In listing mode the walker can emit known regular files directly
when neither size nor device checks are needed.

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
semantics on earlier reference versions. A separate-device test runs when
`/dev/shm` is writable and on another device. Local safety checks cover
capacity failures and non-regular files without relying on ripgrep's limits.
