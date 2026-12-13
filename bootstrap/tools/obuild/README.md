# obuild

Build an ordered Linux Oil source snapshot using compiled function bodies
from the previous successful build. Each invocation starts a fresh native
compiler. It always lexes the current files, resolves imports, reads
declarations, emits a runtime, links and writes a new ELF. On a hit it
copies the function's machine instructions and replays its statement map
entry. It never runs a cached program or reuses test outcomes.

## Build and use

From the checkout root on Linux x64 or ARM64, choose fresh output names.
The build needs Bash, the matching seed and local compiler sources.
The launcher needs Python 3.8+ with its standard library, Linux
`/proc/self/fd` and a trusted private cache directory. Keep the installed
launcher and adjacent `.native` executable together.

```bash
set -eu
tmp=$(mktemp -d)
bootstrap/tools/obuild/build.sh "$tmp/obuild"
cat > "$tmp/main.oil" <<'OIL'
fn value() -> u64 { 40 }
fn offset() -> u64 { 2 }
fn total() -> u64 { wrap_add(value(), offset()) }
fn main() -> unit needs { stdout } { print(total()) }
OIL
for n in 40 41 41; do
    sed -i "s/{ 4[01] }/{ $n }/" "$tmp/main.oil"
    out=$(mktemp -d)
    "$tmp/obuild" build --cache-dir "$tmp/cache" --must-use --strict-borrows \
        --map "$out/app.map" "$tmp/main.oil" -o "$out/app"
    "$out/app"
done
```

The three programs print 42, 43 and 43. The first build reuses zero
bodies. The second reuses `offset`. The third reuses all three numeric
bodies. Use the same input labels, order, flags and target for each edit.
Pass either safety flag, both, or neither. Omit `--map NEW` for an
unmapped build. To cross-compile an application append
`--target linux-arm64` or `--target linux-x64` after `-o NEW`.
To build the compiler itself for the other CPU, pass the target as the
second argument to `build.sh`. Set `OBUILD_RUNNER` to one QEMU executable
path to run that compiler on the host. The Python launcher runs on the host.

## Locked projects

Use [opack](../opack/) to verify a lock and capture exactly one project
snapshot for each build. Check the packager's exit status first.
`--snapshot FILE` consumes its binary stream with the manifest digest.
The launcher unpacks the original bytes into a new private directory
and passes the ordered relative paths to the compiler. The map keeps
the same paths as a direct build in the project directory.

```bash
set -eu
tmp=$(mktemp -d)
case "$(uname -m)" in
    x86_64) host=linux-x64 ;;
    aarch64) host=linux-arm64 ;;
esac
bootstrap/tools/obuild/build.sh "$tmp/obuild"
bootstrap/tools/opack/build.sh "$tmp/opack" "$host"
"$tmp/opack" snapshot-locked bootstrap/examples/project --manifest-digest > "$tmp/input"
"$tmp/obuild" build --cache-dir "$tmp/cache" --snapshot "$tmp/input" \
    --must-use --strict-borrows --map "$tmp/app.map" -o "$tmp/app"
"$tmp/app"
```

The snapshot stream carries the manifest digest and original files.
Lock verification belongs to the packager. A saved stream builds the
captured revision even if the project has since changed. For ordinary
source arguments use a stable tree and list every dependency explicitly.
Choose separate cache directories for application builds and generated
test runners.

## Output and publication

On success, stdout contains one `oil.obuild.v1` JSON object. `count`
counts registered user functions. `eligible` counts row candidates and
`reused` counts bodies whose continuation loop was skipped.
`reusedBytes` counts the instructions copied, including prologues.
`imageBytes` is the final ELF length. `cache.published` indicates whether
this build saved a snapshot. `cache.key` is its SHA-256 identity, or
`null` if unpublished. It includes the launcher and native compiler
bytes, target, checks, map mode, manifest digest when supplied, ordered
paths and exact source bytes. Output names are excluded. Compiler
rejections keep the clean build's stderr and exit status. They leave
the previous archive untouched and publish no image or map.

Use a dedicated cache directory owned by the caller. The archive
`obuild.v1` holds source text and executable code. Its SHA-256 protects
against accidental corruption. Anyone able to replace the archive can
also replace the checksum, so trust it like the compiler. A damaged or
incompatible entry causes a fresh build. A successful build stages
complete files privately, links the optional map and executable to new
paths, then atomically replaces the archive. Each output directory must
support hard links. A killed process can leave temporary directories or
a completed map before the image appears. The cache rename exposes
either complete generation. No power-loss durability is promised.

## Reuse boundary

[build.sh](build.sh) uses the [ocheck composer](../ocheck/prepare.oil)
to rename six declarations in a temporary copy of the Linux compiler.
[reuse.oil](reuse.oil) wraps the normal driver and body loop. The
previous snapshot is read after loading imports. Code is saved after
linking and before the map writer reuses the ELF workspace.

* Current use edges, grouped constant and nominal prefix tokens, and
  their bytes must match. A different compiler, target, mode or ordered
  path list excludes the entire previous snapshot.
* A candidate is a pure, single-expression unsigned function with zero
  to two unrestricted `u64` parameters. Literals, parameters, constants,
  arithmetic and up to four direct numeric calls qualify. Each header
  runs again. The compiler compares the complete declaration through
  the closing brace, enclosing file, token extent, PC, descriptor,
  result bounds, summary bits and optional source point. Moving the
  declaration in the file can shift its map offset. A changed PC
  prevents replay.
* Every direct call is resolved again. A changed body invalidates its
  transitive callers even when its code length and signature stay fixed.
  A fresh scalar callee outside the expression subset can qualify as a
  dependency if all preceding rows, its descriptor and machine code
  match. Forwarding tags, indexed or constrained parameters, nonempty
  loan summaries and effects keep a function off the replay path.
  Speculative attempts that trigger dependency ordering publish no row.
* The archive fits at most 524,288 combined source bytes including file
  separators, 8,192 user functions, 8,192 grouped prefix tokens plus
  import edges, and 1,900,000 image bytes. Unlisted imports or oversized
  source and prefix tables disable reuse. If the function or image limit
  is reached during emission the compiler can finish using the regular
  Linux limits and leaves the last saved snapshot in place.

## Verification

Run `bootstrap/tools/obuild/verify.sh`. It compares the seed and
self-rebuilt compositions on both architectures, then runs native cases.
Set `QEMU_AARCH64` on Linux x64 or `QEMU_X86_64` on Linux ARM64 to
execute the other compiler and programs too. The suite compares clean
and incremental bytes, output and failures in ordinary and strict modes,
including interrupted replacement, stale descriptors and a same-width
leaf edit in the [protocol graph](../../../bench/agent/project-graph/projects.py).
When the BUILD-1 edit corpus is available, it also replays its locked
applications and full [oproject](../oproject/) test runners. Set
`OBUILD_FIXTURES` to an alternate local `fixtures.py` for that corpus.
