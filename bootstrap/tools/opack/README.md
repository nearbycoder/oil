# Offline Oil projects with opack

`opack` reads a local package graph, orders its sources and writes a
single Oil program to stdout. It can check every input against a committed
SHA-256 lock before emitting the first byte. The tool is freestanding
Oil. It runs no build scripts, invokes no compiler and needs no network,
registry or cache.

Use the [oproject Bash driver](../oproject/) for a single command that
checks a locked project, builds a native executable or runs its pure tests.

## Run the example

In Bash at the repository root, choose the Linux seed for your machine.
Use `linux-arm64` on ARM64. A compiler reading stdin builds for its own CPU.

```bash
set -euo pipefail
target=linux-x64
tmp=$(mktemp -d)
project=bootstrap/tools/opack/example
bootstrap/tools/opack/build.sh "$tmp/opack" "$target"
"$tmp/opack" list "$project"
"$tmp/opack" graph-locked "$project"
"$tmp/opack" locked "$project" | "bootstrap/seeds/oil-$target" >"$tmp/hello"
chmod +x "$tmp/hello"
"$tmp/hello" Ada
"$tmp/hello"
```

The last two commands print `Hello, Ada` and `Welcome, visitor`. The
[example](example/Oil.pack) has two vendored packages, `greet` and
`label`, that share `base`. The list contains `vendor/base/name.oil`
once. The [greeting](example/vendor/greet/greeting.oil) imports
`prefix.oil`, so the prefix appears first even though the manifest
lists it second. The label and the application's main follow.
Use fresh output paths. Shell redirection opens its destination even if
a command in the pipeline fails.

## Project format

Place `Oil.pack` in the project directory. Here is a smaller example.

```text
root demo
package demo
  dep math
  source src/main.oil

package math
  source vendor/math/integer.oil
  source vendor/math/total.oil
```

- Give one `root NAME` and one `package NAME` per package. A package
  owns the following `dep NAME` and `source PATH` lines until the next
  package. Names are case sensitive and contain 1–64 ASCII letters,
  digits, underscores or hyphens.
- Dependencies can refer to packages declared later. Starting at the root,
  `opack` visits dependencies depth first in the order written, then adds
  the package's own files in source order to the explicit input list.
  A shared package is visited once. Changing the order of package blocks
  preserves the bundle.
- Each package must be reachable and contain at least one source. A cycle,
  unknown package, repeated edge, duplicate declaration or repeated source
  path is an error. Ordinary functions share a namespace and can call
  functions defined later.
- Write one directive per line in printable ASCII. Spaces and tabs separate
  words. Use LF or CRLF. Blank lines and comments starting with `#` at the beginning
  of a word are allowed. No quoting, interpolation or globbing is performed.
- Paths are relative to the project directory, end in `.oil` and use
  `/` separators. Each component begins with an ASCII letter, digit or
  underscore and may continue with those characters, dots or hyphens.
  Empty components, absolute paths, `.`, `..` and symlinks are rejected.

## Sibling imports

Start a source with `use helper;` to import `helper.oil` in its own
directory. Add both files to `Oil.pack`. Every command follows the
[seed's import order](../../tests/imports/) over the explicit inputs.
It visits each file's imports depth first, in source order, then emits
that file once. Repeated imports are allowed. An unlisted path fails
even if the file exists. The resolver never opens additional files.
Missing files and import cycles fail before output.

Use an ASCII letter or underscore first in an import name, then letters,
digits or underscores. Whitespace and `//` comments may separate tokens.
Only leading directives are resolved. In the bundle, spaces replace the
`use`, name and semicolon tokens. This preserves the size of the import
header, line breaks, comments and string literals. Lock entries always
hash the original file bytes.

## File-local functions

A `private fn` is visible only in its original source file. Two files can
each define their own `private fn helper()`. Combining them would erase
that boundary, even if only one file declared a private function.
For a multi-file project containing any such declaration, `bundle` and
`locked` exit 2 with the source path and leave stdout empty. A single
source still passes through unchanged.

`list`, `lock`, `graph-locked` and both snapshot commands still work.
To check and build the example manifest above with a native compiler
that supports `private fn`, run these commands in the project directory
with `oil` on PATH. Pass all source paths as separate arguments.

```sh
oil check vendor/math/integer.oil vendor/math/total.oil src/main.oil
oil build vendor/math/integer.oil vendor/math/total.oil src/main.oil -o demo
```

These compiler commands read the files directly and do not check
`Oil.lock`. For a locked build, the [project driver](../oproject/)
uses `snapshot-locked` to keep the verified files separate.

## Record and enum declarations

Place records and enums after imports and before functions in each source. For
example, a file can declare `record Point(x: u64, on: bool);` and a
function returning `Point`. Another file can import it, declare its own
types such as `enum Event { Move(u64), Toggle(bool) }` and call the function.
To make a single valid module, `bundle` and `locked` emit the leading type
sections of all files first, then
their remaining code. Both passes follow the order shown by `list`.
Each file appears once in the lock, including files that contribute
both types and functions.

One newline separates parts from different files. Reordering can change
the offsets of functions in the bundle. The packager leaves syntax, name,
field and type checks to the compiler. Both checked-in Linux seeds support
these declarations.

## Commands and locks

Run `opack COMMAND [DIRECTORY]`. The directory defaults to the current
directory. Every command reads all listed sources. Errors go to stderr
and exit 2. Input failures leave stdout empty. Output errors can leave a
partial write.

| Command | Output |
|---|---|
| `list` | One project-relative source path per line in build order |
| `bundle` | Import-resolved sources with type declarations first, ready for a compiler on stdin |
| `lock` | SHA-256 of the exact manifest followed by each source in build order, in `sha256sum` format |
| `locked` | The bundle after an exact check against `Oil.lock`, including line order and final newline |
| `graph-locked` | JSON inventory of packages, modules, direct dependencies and file hashes after the same exact lock check |
| `snapshot` | Original paths and source bytes in build order, for tools that need file-local positions |
| `snapshot-locked` | The same snapshot after an exact check against `Oil.lock` |

Snapshots use a binary stream. Each entry contains a relative path, NUL,
the unmodified source (including imports), then NUL. One extra NUL marks
the end with an empty path. A source may be empty. Both snapshots enforce
the same graph, import and size checks as `bundle`. Consumers should check
the exit status and final marker before using the stream. For example,
the project driver can compile copies of exactly the checked bytes without
reopening the original files or losing their names in diagnostics.

For a cache key that includes the exact manifest bytes, use
`opack snapshot-locked DIRECTORY --manifest-digest` or
`opack snapshot DIRECTORY --manifest-digest`. Specify `.` for the current
directory. The flag prefixes the binary stream with the first line of
the candidate lock, consisting of the SHA-256 digest in lowercase hex,
two spaces, `Oil.pack` and LF. The digest covers the same bytes the
packager parsed, including comments and line endings. The locked form
still verifies the entire lock before writing any output.

For a new project or an intentional update, run the following from the
project directory with `opack` on your PATH. Review and commit `Oil.lock`
with the source changes.

```sh
opack lock > Oil.lock.new && mv Oil.lock.new Oil.lock
sha256sum -c Oil.lock
```

Only `locked`, `graph-locked` and `snapshot-locked` require or check the lock.
Changing a manifest comment changes the lock. Compiler versions, targets, directory names and
timestamps are excluded. Use a trusted lock and a stable local tree.
The caller chooses the project directory. Below it, `opack` checks
directory components and regular files without following symlinks.
Metadata checks and file reads are separate system calls. Keep other
writers out of the directory during a build.

## Inspect a locked graph

`opack graph-locked DIRECTORY` writes one compact JSON object followed by LF.
It uses the same in-memory manifest and sources as the lock check. A missing,
stale or malformed lock leaves stdout empty. The report contains only
project-relative paths, so identical projects in different directories
produce byte-identical output.

| Field | Meaning |
|---|---|
| `schema` | `oil.pack.graph.v1` |
| `root` | Name of the root package |
| `manifestSha256` | Lowercase hex SHA-256 of the original `Oil.pack` bytes |
| `packages` | One entry per package in dependency-first traversal order. Each has a unique `name` and direct `dependencies` by name in manifest order. |
| `modules` | One entry per source in `list` order. Each has its unique `path`, owning `package`, original file `sha256` in lowercase hex, and direct `imports` by project-relative path in build order. |

Repeated `use` directives produce a single edge. A sibling import can cross
package boundaries, so use the module's `package` field to identify its
owner. Each edge points to an earlier entry in the corresponding array.

For example, with the variables above and `jq`, find every file that
directly imports the greeting prefix. This prints `vendor/greet/greeting.oil`.

```bash
"$tmp/opack" graph-locked "$project" |
    jq -r --arg file vendor/greet/prefix.oil \
        '.modules[] | select(.imports | index($file)) | .path'
```

Compare module hashes by path between two verified reports to find edits.
The graph describes declared `dep` and `use` edges. Oil's shared namespace
also allows cross-file references without imports. Use
[oindex](../oindex/) for declaration references and check the full project
before skipping work based on a changed file.

## Bounds and verification

The manifest fits in 128 KiB with at most 256 packages, 2048 dependencies
and 1024 source files. Source paths are limited to 1024 bytes, 255 per
component and 4095 including the project directory and slash. Each
NUL-free source can occupy up to 3 MiB and the combined program up to
4 MiB including separators. The seed applies its own [compiler limits](../../README.md).

Run `bootstrap/tools/opack/verify.sh` from the repository root. It checks
both ELF targets, exercises the JSON graph and lock against independent
Python oracles, checks exact snapshot bytes and compares piped executables to
direct multi-file builds with mixed enums and records and with
the importer listed both before and after its dependency.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the absolute path
of a user-mode emulator to execute both targets and compare both seeds'
builds. The verification helpers use Python and `sha256sum`. The command
itself reuses the repository's [Oil SHA-256](../../targets/macos/sha256.oil)
on both Linux CPUs. Set `OIL_REFERENCE` to the absolute path of the
reference compiler to compare record and definition hashes between an
imported project and its bundle, then execute a record-valued fold test.
Set `OIL_SEED` to a record-capable native compiler's absolute path to
compare the compiled images and run the bundled program on each target.
