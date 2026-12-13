# One Oil command for Linux

From a Linux x64 or ARM64 checkout, [oil](oil) creates projects, runs
checked builds, resolves local dependency graphs and packages applications
for deployment and rollback. Use Python 3.8+, Bash, standard file utilities
and an executable temporary filesystem. The application itself is a
freestanding Oil ELF.

## Create and ship a CLI

Run in Bash from the repository root. Keep the Git revision with the
compiler hashes, target and flags from `info`.

```bash
set -eu
oil="$PWD/bootstrap/tools/oil/oil"
work=$(mktemp -d)
git rev-parse HEAD
"$oil" info
"$oil" new "$work/hello" --template cli
"$oil" check "$work/hello"
"$oil" test "$work/hello"
"$oil" run "$work/hello" -- Ada
"$oil" package "$work/hello" -o "$work/hello.tar.gz" --smoke -- Ada
mkdir "$work/unpacked"
tar -xzf "$work/hello.tar.gz" -C "$work/unpacked"
"$work/unpacked/bin/app" Ada
```

Expect two passing tests. Both runs print `Hello, Ada!`. The executable
is named for the root package in `Oil.pack`. All three templates use
`app`. Try `--template api` for a loopback HTTP health endpoint, or
`--template desktop` for a Crude X11 counter. Pass `-- --preview` to the
desktop app to write one binary PPM frame without a display.

## Develop

Each invocation verifies the host seed against
[SHA256SUMS](../../SHA256SUMS). Project commands build [odriver](../odriver/)
or [opack](../opack/) in a fresh temporary directory. No persistent tool
installation, package cache or network access is required. The Linux
compiler and project driver apply [`--checked`](../../tests/helper-lifetimes/)
to application code and tests. Explicit `--checked` is accepted too.

| Command | Result |
| --- | --- |
| `oil info` | JSON with host target, flags and SHA-256 of the seed and compiler source |
| `oil new DIR [--template cli\|api\|desktop]` | New locked project, defaulting to CLI |
| `oil check [DIR]` | Compiler JSON with `--json --all` |
| `oil build [DIR] -o NEW [--target TARGET]` | Native or cross-compiled ELF |
| `oil run [DIR] [-- ARGS...]` | Start the app and return its status |
| `oil test [DIR] [-o NEW]` | Run the suite or create a test executable |
| `oil dev [DIR] [-- ARGS...]` | Test changes to root sources and restart on success |
| `oil format [DIR [SOURCE]]` | Print formatted text for all files or one declared relative path |
| `oil doc [DIR]` | Print Markdown for the project |
| `oil graph [DIR]` | Verified dependency and import graph as JSON |
| `oil lock [DIR]` | Print a candidate lock to stdout |

Optional directories default to `.`. The project commands use the exact
manifest and source hashes in `Oil.lock`. After intentional edits, stop
`dev`, redirect `oil lock DIR` to a fresh file, review the difference,
replace the lock and run `oil test DIR`. For a standalone program, supply
one or more ordered source paths to `check`, `build` or `run` in place of
a directory. That form uses the seed directly and skips project locks.

## Distribute

`oil package DIR -o NEW.tar.gz [--target TARGET] [--smoke [-- ARGS...]]`
stages the declared files, rechecks their locked graph, builds and runs the
target's full test suite, then builds the app from the same snapshot. A
passing, nonempty suite is required. Add `--smoke` for a short-lived command
that must exit zero with the supplied arguments. It runs in an empty
directory with stdin and stdout connected to `/dev/null`. Omit this option
for servers and interactive apps. Package, publish, add, update and install
limit each test run and each smoke run to 30 seconds. Only use trusted inputs.

The default target is the host. `build` cross-compiles directly. To
`package` for the other Linux CPU, set `QEMU_AARCH64` for `linux-arm64` or
`QEMU_X86_64` for `linux-x64` to the user-mode emulator executable. This
runs the target driver and tests under emulation.

An `oil.package.receipt.v1` JSON line gives the archive hash, size, target,
entry point and passed count. Compare the SHA-256 with a trusted receipt
before extraction. The archive contains

- `bin/ROOT`, the executable, and `tests.json`, the target suite's report.
- `Oil.lock` for provenance and regular `LICENSE` files alongside declared
  sources or in their parent directories up through the project root.
- `manifest.json` (`oil.package.v1`) with the compiler, driver and seed
  hashes, target, flags, smoke status, and sizes and hashes of every
  other file.

The archive excludes source text and unrelated files. Supply any extra
app resources and required notices separately. Sorted entries and fixed
metadata make builds repeatable for identical inputs and tools. The
output parent must support hard links. Publication leaves existing paths
untouched.

## Install an exact local dependency

Use a trusted, local directory as an offline registry. This example adds
a small tested library to the CLI above.

```bash
mkdir "$work/math"
printf 'root math\npackage math\n  source double.oil\n' > "$work/math/Oil.pack"
cat > "$work/math/double.oil" <<'OIL'
fn double(n: u64) -> u64 { wrap_add(n, n) }
fn test_double() -> bool { double(21) == 42 }
OIL
"$oil" lock "$work/math" > "$work/math/Oil.lock"
"$oil" publish "$work/math" --registry "$work/store" --version 1.0.0 > "$work/release.json"
pin=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["sha256"])' < "$work/release.json")
"$oil" add "$work/hello" math@1.0.0 --registry "$work/store" --sha256 "$pin"
"$oil" graph "$work/hello"
"$oil" test "$work/hello"
```

A library needs a lock, at least one passing test of its own and no
`main`. It can depend on other registry libraries. Add them to the library
project first. All package names in the registry must start with a letter,
digit or underscore and follow the [package grammar](../opack/). Versions
have three decimal components of up to nine digits each, with no leading
zeros. A successful publication creates `STORE/NAME/X.Y.Z` once.

Save the `oil.publish.v1` receipt. Its SHA-256 binds the release name,
exact lock and licenses. For one exact add the receipt is sufficient if
resolution selects the same published dependency closure and leaves all
existing pins intact. Use a reviewed graph digest for any other change.

## Try a shared dependency and a patch update

Run the [checkout tutorial](tutorial.sh) from the repository root. The
script creates a fresh workspace and keeps all sources, plans, receipts
and releases there for inspection.

```bash
set -eu
oil="$PWD/bootstrap/tools/oil/oil"
work=$(mktemp -d)
bootstrap/tools/oil/tutorial.sh "$work/shop"
cd "$work/shop"
cat checkout/Oil.pack
"$oil" graph checkout
"$oil" registry --registry store
cat update.plan
```

The toy checkout sells a 505-cent item and applies a credit for a return.
`invoice` computes the amount due and `rebate` computes the credit after a
50-cent nonrefundable charge. Both depend on the same tax calculation.

```text
app
├── invoice ^1.0.0  ── rates ^1.2.0
└── rebate  1.*     ── rates ~1.2.0
```

The script publishes `rates@1.2.0`, then the two libraries. The first
deployment prints `445`. A patch release `rates@1.2.1` rounds half cents
up. A frozen reinstall still prints `445`. After a reviewed update both
consumers share the new patch and the app prints `446`. Rolling the local
launcher back restores `445`. The source project stays on the patch.

The example approves its own local plans automatically. To practice a
manual review with this registry, create another consumer in the same
workspace. Inspect the release hashes and direct constraints first.

```bash
"$oil" new consumer
"$oil" registry rates --registry store
"$oil" resolve consumer 'invoice@^1.0.0' 'rebate@1.*' --registry store > add.json
python3 -m json.tool add.json
```

After checking the proposed releases against trusted receipts, apply that
plan. The application and all three libraries contribute tests.

```bash
plan_sha() { python3 -c 'import json,sys; print(json.load(sys.stdin)["sha256"])' < "$1"; }
"$oil" add consumer 'invoice@^1.0.0' 'rebate@1.*' --registry store --sha256 "$(plan_sha add.json)"
"$oil" test consumer
"$oil" install consumer --frozen --registry store
```

To see a conflict, try `"$oil" resolve consumer 'rates@2.*' --registry store`.
No 2.x release satisfies both libraries. Resolution exits 2 and leaves
the project unchanged. To narrow a direct requirement, preview and inspect
the change, then apply its digest with `update`.

```bash
"$oil" resolve consumer 'invoice@1.0.0' --registry store > narrow.json
python3 -m json.tool narrow.json
"$oil" update consumer 'invoice@1.0.0' --registry store --sha256 "$(plan_sha narrow.json)"
```

### Registry commands

Supply `--registry STORE` on every command in this table. Quote expressions
containing an asterisk to keep the shell from expanding them.

| Command | Result |
| --- | --- |
| `oil publish DIR --version X.Y.Z` | Check the library and its pinned dependencies, run tests and save the release once |
| `oil registry [NAME]` | Read and verify release locks, then print local digests and direct requirements as `oil.registry.v1` |
| `oil resolve DIR [NAME@RANGE ...]` | Preview new requirements, changes to existing ones or a full update with no arguments |
| `oil add DIR NAME@RANGE ... --sha256 DIGEST` | Install new direct dependencies and the reviewed graph |
| `oil update DIR [NAME@RANGE ...] --sha256 DIGEST` | Apply the reviewed update, optionally changing existing direct requirements |
| `oil install DIR --frozen` | Restore missing managed files from exact releases and verify the complete project |

`resolve` accepts either new or existing direct names in one request.
Preview those two kinds of edit separately. Each resolution considers
the whole graph, so an add can propose upgrades too. Inspect version
changes in `changes`, direct constraints in `requirementChanges` and every
selected digest. The `oil.resolve.v1` report includes the
SHA-256 of the old and proposed `Oil.lock` as `before` and `after`. Its
`sha256` covers the report without that field, encoded as compact JSON
with sorted keys and a final LF. A stale digest stops the write. Resolving
checks the package graph without running the application or its tests.

| Requirement | Versions admitted |
| --- | --- |
| `1.2.3` | Only 1.2.3 |
| `^1.2.3` | At least 1.2.3 and below 2.0.0 |
| `^0.2.3`, `^0.0.3` | At least 0.2.3 and below 0.3.0, or exactly 0.0.3, respectively |
| `~1.2.3` | At least 1.2.3 and below 1.3.0 |
| `1.2.*`, `1.*`, `*` | Match the specified numeric prefix, or any release |

The solver visits direct names first, then pending transitive names,
in ASCII order within each group. It tries versions in descending numeric
order and backtracks on incompatible requirements, cycles and local
package collisions. The first complete solution wins. A shared package
appears once. The search stops after 4,096 candidate selections. The
[opack bounds](../opack/#bounds-and-verification) apply to the merged
graph. Only version and graph constraints take part in the search.
Corrupt releases, compiler errors, duplicate public functions or failed
tests stop the operation. Oil uses a shared public namespace.

### Review and restore

Review and commit `Oil.pack`, `Oil.lock` and `vendor/NAME/` together.
The ordinary lock hashes the exact manifest and ordered sources. Generated
root `dep` comments preserve requested ranges. The suffix beginning with
`# oil:registry v1` holds exact versions, digests and vendored package
declarations. Keep manual packages and comments before it. Existing
unmanaged vendor packages, including old single-library installs without
these markers, stay local. Builds and tests need only the vendored tree
and lock. The registry is unnecessary for packaging a complete project.

`install` always uses frozen pins. It checks the original manifest and
lock, restores missing managed files, and refuses changed files, symlinks
and untracked contents under managed package directories. Keep local
sources and unmanaged dependencies available. The registry must retain
the pinned releases for restoration, publication and dependency edits.
License files are checked against release digests during installation
and hashed again from the project when making an application archive.

`add`, `update` and `install` build and run the staged `odriver test
--checked` suite before changing the project. This checks every declaration
and accepts a library without `main`. When replacing installed packages,
the previous suite must also pass and every previously discovered test
name must still be present. Success prints the full `oil.driver.tests.v1`
report. A failing test exits 1. Usage and verification errors exit 2.

Use trusted local trees with a single writer. A digest proves agreement
with the bytes you reviewed. Obtain receipts through a trusted channel.
Registry inspection alone cannot establish authorship. There are no
network downloads or signatures. Installation uses several renames and
replaces `Oil.lock` last. It reverses ordinary failed moves. After an
interruption, compare against version control and restore the manifest,
lock and vendor tree together.

## Deploy and roll back locally

Use the archive hash from a trusted `oil.package.receipt.v1`. The example
below continues in the tutorial workspace, using a separate prefix.

```bash
"$oil" deploy first.tar.gz --prefix preview --sha256 "$(plan_sha first.json)"
preview/bin/app
"$oil" deploy second.tar.gz --prefix preview --sha256 "$(plan_sha second.json)"
preview/bin/app
"$oil" rollback app --prefix preview
preview/bin/app
```

The outputs are `445`, `446` and `445`. Deployment verifies the archive
digest, regular entries, canonical manifest, host target, ELF header,
compiler identity fields, checked flags, file sizes and hashes, lock
syntax and passing test report. It accepts the local Linux CPU only.
A smoke run is optional at package time. Deployment reports its status
and never starts the app. The application sources are absent from the
archive, so deployment cannot rebuild the app or rerun the original tests.
Use archives up to 128 MiB compressed and expanded, with at most 4,096
entries. Use the same name grammar as for registry packages.

Choose a fresh prefix under a trusted existing parent or a real directory
you own with mode 0700. Reserve `bin/` and `releases/` for this tool.
Deployment retains the archive and verified files under
`releases/NAME/SHA256/`. A single rename switches the `bin/NAME` symlink
and its rollback target. Deploying the active digest again verifies the
files and reports `changed: false` without moving the rollback target.
Rollback rechecks the current and previous releases and swaps them.
Older releases remain on disk. Running processes and application data
are unaffected. This is a local launcher, with no service supervision,
data migration or remote transport.

## Verify

Run `bootstrap/tools/oil/verify.sh` from the checkout root. Set the other
CPU's QEMU variable to exercise both targets. The verifier runs the
tutorial, compares the shared-dependency executable with checked builds
from each target's seed, and exercises reproducible CLI archives, the
loopback HTTP server and headless desktop preview. Registry resolution,
frozen restoration, updates, local deployment, rollback, dev shutdown
and failure cases run on the host. Emulated execution covers the other
CPU's compiler, driver, packaged tests and applications.
