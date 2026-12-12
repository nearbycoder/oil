# Locked projects on Apple silicon

This standalone suite runs the [oproject](../../../../tools/oproject/) and
[oagent](../../../../tools/oagent/) Bash drivers unchanged. It builds
[osession](../../../../tools/osession/) with its own build script. Each
host gets a private copy of the tools, compiler and locked examples.

## Stage on Linux

From the repository root on Linux x64, run the following commands.
Use `oil-linux-arm64` as the Linux seed on ARM64.

```sh
set -eu
dir=$(mktemp -d)
bootstrap/targets/macos/rebuild.sh "$dir/compiler"
python3 -IB bootstrap/targets/macos/tests/projects/verify.py --stage \
  "$dir/projects" bootstrap/seeds/oil-linux-x64 "$dir/compiler/oil-cross"
```

Staging runs the Linux workflows and saves their test reports, session
replies, diagnostic and proposed patch. It also uses the cross-compiler
to produce the expected macOS check reports and twelve Mach-O images.
The [image verifier](../../verify.py) checks their layouts and page hashes.

## Run on the Mac

Copy `projects` and `compiler/oil-macos` from the same trusted build,
preserving executable permissions. From their parent directory, run

```sh
python3 -IB projects/verify.py --native ./compiler/oil-macos
```

For example, to transfer and run directly from the Linux shell above,
set `host` to your SSH alias for the Mac and run

```bash
set -o pipefail
tar -C "$dir" -czf - projects compiler/oil-macos | ssh -T -o BatchMode=yes "$host" '
    set -eu
    work=$(mktemp -d)
    cleanup() { rm -rf "$work"; }
    trap cleanup EXIT
    tar -C "$work" -xzf -
    cd "$work"
    python3 -IB projects/verify.py --native ./compiler/oil-macos
'
```

The Mac needs native ARM64 Python 3, the system Bash and file utilities,
`codesign` and an executable temporary filesystem that supports hard links.
The suite executes trusted code and needs no checkout on the Mac.
The native run verifies the compiler signature, then checks signatures
and byte equality against the Linux cross-builds for six helpers, five
applications and one focused test runner.

## Coverage

Each example must reproduce its checked-in lock, pass a locked check and
full test run, publish an executable with the reported size and digest,
and run successfully. The suite checks all 19 pure tests plus the
following application behavior.

| Example | Executable checks | Impact query |
| --- | --- | --- |
| [Counter](../../../../examples/project/) | Remaining stock after the order | `order` by name and by call site |
| [Inventory](../../../../examples/inventory/) | Three locker states | `reserve` |
| [Events](../../../../examples/events/) | 125 mixer replays | `on_click` |
| [Frames](../../../../examples/frames/) | 10 binary inputs including malformed frames | `validate` |
| [Tiles](../../../../examples/tiles/) | Two file-local edge functions and a focused test with both strict flags | `visible_tiles` |

For each project, the suite computes the different agent and session
digests independently. It compares agent impact and dependency results
with a single session that also handles test discovery, effects, a stale
digest, malformed JSON and a final query without a newline.

The counter workflow verifies a `Receipt` label patch and its guarded
before and after test runs. It checks that the original sources and lock
stay unchanged. It then edits a disposable copy to test stale locks and
snapshots, lost baseline tests, and a compiler error outside the selected
test. A focused `test_remaining` run must reuse its runner after an edit to
`main`, report the shifted source position, recover a truncated cache entry
and invalidate both entries when the test changes. The failing test must
still report `E081` on a cache hit.
