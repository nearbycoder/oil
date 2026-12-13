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
launcher, adjacent `.native` and `.worker` executables together.
For repeated builds see [editing sessions](#editing-sessions).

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

## Editing sessions

Run `obuild serve [--must-use] [--strict-borrows] [--target linux-x64|linux-arm64]`
to amortize launcher startup across requests. This mode needs Linux with
executable, sealable memory files and Python with `os.memfd_create` (3.8+).
One Python process holds the compiler and one successful parent. Every
request runs a **fresh native Oil process**. There is no daemon, shared
writable cache, cached executable hit or persistent compiler workspace.
Closing stdin ends the session and releases the parent. Restart after a
tool upgrade or to change the target or checks.

For example, from the repository root, build a parent, change a helper
and run both outputs. The second request reuses the caller and patches
its call to the current helper.

```bash
set -eu
tmp=$(mktemp -d)
bootstrap/tools/obuild/build.sh "$tmp/obuild"
python3 - "$tmp" <<'PY'
import hashlib, json, subprocess, sys
from pathlib import Path
d = Path(sys.argv[1])
with subprocess.Popen([d / "obuild", "serve", "--must-use", "--strict-borrows"],
                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as worker:
    print(worker.stdout.readline().strip())
    for i, expr in enumerate(("x", "wrap_add(x, 1)")):
        text = (f"fn value(x:u64)->u64{{{expr}}}\n"
                "fn answer()->u64{value(42)}\n"
                "fn main()->unit needs{stdout}{print(answer())}\n").encode()
        (d / "main.oil").write_bytes(text)
        image = d / f"app{i}"
        request = dict(root=str(d), sources=[["main.oil", hashlib.sha256(text).hexdigest()]],
                       output=str(image), map=str(image) + ".map")
        print(json.dumps(request), file=worker.stdin, flush=True)
        reply = json.loads(worker.stdout.readline())
        assert reply["ok"] and reply["reused"] == i, reply
        subprocess.run([image], check=True)
    worker.stdin.close()
    assert worker.wait() == 0
PY
```

Wait for one `oil.obuild.ready.v1` JSON line before sending requests.
Each request and each `oil.obuild.session.v1` response occupies one JSON
line. Use a fresh `output` and an optional fresh `map`. Relative paths are
relative to the launch directory. Set `cold` to `true` to ignore the parent
for this request. Choose exactly one input form.

* **Ordered files.** Supply `root` and a nonempty `sources` array of
  `[relativePath, lowercaseSha256]` pairs. Compute each digest over the
  exact file bytes you intend to build. The worker checks every regular
  file against that digest. This form is for explicit inputs and does
  not check a package lock.
* **Locked project.** Run the successful `opack snapshot-locked` command
  above. Supply `snapshot` with that file's path and `sha256` with the
  lowercase SHA-256 of the **entire binary stream**, including its header
  and final two NULs. As with `build`, only opack verifies the lock.

Both forms require all imports in the ordered set of up to 2,048 unique
opack-style relative Oil paths. Missing imports cannot read the live tree.
For on-demand imports use `build` with explicit path arguments. The worker
uses only its verified read of each source. It reconstructs each individual
file boundary before lexing and retains the original labels in maps.
A source containing NUL or more than 524,288 combined bytes including
separators goes through the ordinary filesystem reader in a private
directory. Oversized or uncacheable builds retain the old parent.

Check `ok` and `status` for every reply. Compiler diagnostics are in
`stderr` with their original newline. Bad requests, failed publication
and compiler errors leave the previous parent intact. A compiler reply
names its `compiler` SHA-256, `target`, `flags`, request `key` and offered
`parent` key or `null`. The keys bind the tool bytes, target, flags,
mapping mode, input form, manifest when supplied, ordered paths and all
source digests. Changing the order, manifest, input form or map mode
forces a cold build. Success adds the counts from `build` and `published`,
which indicates replacement of the in-memory parent. `reusedBytes` counts
copied bytes after the fresh prologue, including relinked sites.

### What a session can reuse

[session.oil](session.oil) saves machine code for a single expression in
a pure, zero-argument function returning unrestricted `u64`. Decimal
literals, grouping, wrapping or saturating arithmetic calls and up to
four direct user calls qualify. The clean compiler supplies every
relocation site. Every identifier must be accounted for by a checked
call. A constant read, record constructor, forwarded primitive, arbitrary
operator or additional statement disqualifies the body.

The next build resolves imports, type and constant declarations, and
each function header again. It compares the complete declaration through
its closing brace, token extent, file ownership and code bounds. It
resolves each user call in the **current** scope and verifies its arity,
unrestricted unsigned types, absence of effects, range and loan facts,
and normal must-use summary. A changed callee implementation can qualify
because all user calls are linked again at their new addresses. The
statement position is computed from the current tokens. Any uncertainty
runs the full body checker. Failed forward attempts cannot contribute rows.
The 8,192-function and 1,900,000-byte image limits also apply here.

Linux seals the pinned compiler, compact source frame and successful
archive against writes and size changes. The launcher compares the
archived source and image to the verified bytes and staged executable
before publication. Sessions never accept caller-supplied machine code
or load the filesystem cache. Keep the launcher and its private engines
trusted. Use the [paired measurements](../../../bench/agent/build-native03/)
to weigh startup, source preparation and misses for your workload.

## Offline output and publication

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

## Offline reuse boundary

[build.sh](build.sh) uses the [ocheck composer](../ocheck/prepare.oil)
to rename six declarations for the offline build in a temporary copy of the Linux compiler.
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
applications and full [oproject](../oproject/) test runners. Both modes
compare against the same clean compiler. Sessions also test changed call
targets, malformed frames, wrong digests, lost private visibility,
failed-edit recovery and cross-target relocation. Set
`OBUILD_FIXTURES` to an alternate local `fixtures.py` for that corpus.
