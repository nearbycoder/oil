# Private Oil tools

From the repository root, install the host tools and print one JSON manifest.

```sh
bootstrap/tools/oilbox/oilbox install
```

Only `install` writes files. It uses the checked-in host seed and a private
prefix at `out/oilbox/HOST`. It leaves PATH, shell startup files and system
directories alone. No package manager, network, Git or preinstalled Oil
compiler is needed. The [driver](oilbox) uses Python 3.8+ and its standard
library for process and file management. The installed programs are
freestanding Oil executables.

| Program | Use | Machine interface |
| --- | --- | --- |
| [oindex](../oindex/) | Declarations, references, dependencies, impact and position-based rename plans | `oil.index.v1` |
| [ofmt](../ofmt/) | Format or compact stdin | `--edits` emits `oil.fmt.v1`, `--compact --json` emits `oil.compact.v1` |
| [olint](../olint/) | Diagnostics and suggested fixes | `oil.lint.v1` |
| [odoc](../odoc/) | Search and compare public APIs | `oil.doc.v1` |
| [opack](../opack/) | Inspect locked, vendored packages | `graph-locked` emits `oil.pack.graph.v1` |
| [oaddr](../oaddr/) | Look up addresses, stacks, neighboring instructions and breakpoints | `--json` emits `oil.addr.v1`, `oil.neighbors.v1` or `oil.breakpoints.v1` by mode |
| [olsp](../olsp/) | Document symbols, hover and definitions | LSP over stdio, Linux only |
| [ocycle](../ocycle/) | Locate recursive call edges in a matching source snapshot | `context` emits `oil.cycle.v1`, Linux only |

Linux x64 and ARM64 support all eight commands. Apple silicon supports
the first six. The `opack`, `oaddr`, `olsp` and `ocycle` build scripts use
system Bash and file utilities. Oilbox
installs host programs only.

## Select and discover

```sh
box=bootstrap/tools/oilbox/oilbox
"$box" list
"$box" install --prefix out/editor oindex ofmt olint
"$box" manifest --prefix out/editor
"$box" manifest --prefix out/editor ofmt
```

* `list [TOOL ...]` prints the host catalog (`oil.tools.catalog.v1`) without
  reading an installation or compiling anything.
* `install [TOOL ...]` builds the selected tools or all available tools.
  Its stdout and `PREFIX/manifest.json` contain the same `oil.tools.v1`
  object. A later selection replaces the manifest and preserves previously
  built commands.
* `manifest` verifies and prints the last installed selection.
  `manifest TOOL ...` checks just the named commands, including previous
  selections, against the current checkout. Both forms are read-only.
  A missing, stale or damaged installation fails with a diagnostic on
  stderr. Run `install` again with the desired selection to refresh it.

Pass `--prefix DIR` to use a dedicated directory relative to the caller or
an absolute path. Choose a trusted parent on an executable local filesystem.
Oilbox creates the prefix with mode 0700. An existing prefix must be a real
directory owned by the current user with that mode. Reserve `manifest.json`
and `oilbox-v1/` for this command.

## Use the manifest

Read `tools[NAME].command` as an argument vector. Append the program's own
options and operands directly. For example, after the editor install above,

```python
import json
import subprocess

manifest = json.loads(subprocess.check_output([
    "bootstrap/tools/oilbox/oilbox", "manifest", "--prefix", "out/editor"
]))
index = manifest["tools"]["oindex"]
result = subprocess.check_output([*index["command"], "--refs", "cost", "bootstrap/smoke.oil"])
print(json.loads(result)["declarations"][0]["name"])  # main
```

The manifest includes `host`, absolute `prefix` and the checked `seed` path
and SHA-256. Each tool has these fields.

| Field | Meaning |
| --- | --- |
| `command` | Exact launch arguments, beginning with an absolute executable path |
| `capabilities`, `protocol` | Selected supported flags, subcommands or LSP methods and the primary machine interface |
| `jsonProtocols` | Optional map from a mode flag to the schema it selects with `--json` |
| `needs` | Oil capabilities declared by the tool's `main` function |
| `build`, `inputs` | Exact build arguments and ordered files staged relative to a fresh copy of the bootstrap layout |
| `sourceSha256` | SHA-256 of the ordered list of input path and content hash pairs, including build scripts and generators |
| `version` | Content version derived from schema, host, seed identity, build arguments and source hash |
| `sha256` | SHA-256 of the installed executable |

The catalog and installed manifest both describe the available modes.
For example, `tools.ofmt.jsonProtocols["--compact"]` gives `oil.compact.v1`.
Run `--compact` for source and `--compact --json` for the token map on
the same input bytes. Keep the original because compacting removes comments.

For `oaddr`, use `--image EXE --json --neighbors MAP ADDRESS` for
`oil.neighbors.v1`. For `oil.breakpoints.v1`, pass `--image EXE --json`,
the [saved build digest and ordered sources](../oaddr/#exact-build-and-source-context)
with `--expect` and `--source`, then `--break PATH LINE[:COLUMN] MAP`.
The checked-in Apple silicon seed builds the reader. Generating maps on
Apple silicon requires the [map-enabled compiler](../../targets/macos/#optional-source-maps).

## Reuse and failure behavior

Oilbox verifies the host seed against [SHA256SUMS](../../SHA256SUMS)
before use. Each build gets only the seed and declared input bytes that
were hashed. Compiler and emulator overrides from the caller are ignored.
A change to a shared module invalidates every recipe that uses it. Even
a comment edit changes a version. A timestamp change alone does nothing.
The Bash version is outside the version key.

Each version has its own directory. A hit requires an executable regular
file and a matching SHA-256 receipt bound to the version and tool name.
An unchanged install runs no compiler and rewrites no files. If only
catalog metadata changes, run `install` again to refresh a stale manifest.
It reuses the verified executables. Concurrent
installs serialize on the prefix. Oilbox publishes completed files by
rename and replaces the manifest last. A failed build can leave reusable
versions in the prefix and keeps the previous manifest intact. Checksums
detect accidental damage. Trust both the checkout and the prefix because
a writer can replace code and checksums together.

Versions stay available for previous consumers and source reversions.
To reclaim space, remove the dedicated prefix between uses. Reinstall
after moving it because commands contain absolute paths.

## Verification

```sh
python3 -IB bootstrap/tools/oilbox/verify.py
```

The verifier builds into temporary directories, compares the installed
images with the repository's [independent source lists](../../targets/macos/tests/tools/verify.py)
and build scripts, then runs the reported commands. It covers read-only
lookup, concurrent installation, damage, compiler failure, input changes
and seed identity. Set `QEMU_AARCH64` on Linux x64 or `QEMU_X86_64` on
Linux ARM64 to run the probes on cross-built images as well.
