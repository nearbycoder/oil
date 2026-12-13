# APP-6 · Crude and transit replay

[The recorded run](evidence.json) compares unchanged Crude
`860a1c642f2572e2612486e943a921f7d059d0f7` with its
[Oil v0.2.0](../../../docs/releases/v0.2.0.md) lock
`7f8c078f3cdfca4fc3184e1ba5fbecab2998840d` and Oil candidate
`1be879512d1b297eeaa6eddef2fc67757a295c35`. All 1,200 recorded gallery
inputs matched. All six transit runs matched the independent model at
10,000 edits and 9,977 completed ticks. This covers the shared v1
simulation. APP-5's speed-limit migration and service restart are separate.

The report combines the full gallery and browser run with a six-target
rerun after adjusting when the probe emits a saved-replay error. Both
runs used the same candidate and produced identical transit transcripts.

## Reproduce offline

Use a Linux x64 checkout with the release tag and a local Crude repository
containing the commit above. Install Bash, Git, tar, sed, sha256sum,
Python 3.9+, Node 18+, QEMU user mode for AArch64 and Wine with its matching
wineserver. Choose an executable temporary filesystem outside Crude with
room for a private Wine prefix. Run from the Oil root.

```sh
export CRUDE_ROOT=/path/to/crude
export QEMU_AARCH64=/path/to/qemu-aarch64
export WINE=/path/to/wine
work=$(mktemp -d)
testdir=bootstrap/tests/crude-03
python3 -IB "$testdir/test_transit.py"
python3 -IB "$testdir/verify.py" --jobs 8 "$work/comparison"
```

Set any library paths required by the emulators. Both runners are required.
The four-worker default trades wall time for lower CPU use. For an
independent browser pass, add `--browser` to the comparison command. The
recorded run included this pass. Use a fresh output directory every time.

```sh
export PLAYWRIGHT_MODULE=/path/to/playwright/index.mjs
export CHROMIUM=/path/to/chromium
python3 -IB "$testdir/verify.py" --browser --jobs 8 "$work/with-browser"
python3 -IB "$testdir/verify.py" --transit-only "$work/replay"
```

The [runner](verify.py) checks the candidate manifest, reproduces both
Linux seeds from the checkout's compiler source and checks the rebuilt
Darwin seed. Run again after a coordinated seed refresh. The candidate
hashes in the recorded evidence describe one run and are never used to
select a compiler. The Oil tag, Crude revision, release seed and expected
traces stay fixed. The runner extracts Crude from local Git history with
fetches disabled. It never checks out a branch or updates either lock.

## What matched

Crude's own Pages builder runs twice in the private archive with separate
toolchains and output paths. Each build uses the same Crude density helper
and dispatch sources with its own Oil libraries and Wasm generator.
Crude's Pages tests verify initial and final frames and trees, including
the denial checks for the walkthroughs. The older Oil gallery runner
predates this checkout's high-resolution build inputs.

[The per-input check](gallery.mjs) uses the complete catalog in its original
order. It covers the 77 registered scene replays, the console, list and
slider demos, and all 200 walkthroughs. Each sequence starts from setup.
The two live Wasm instances consume the same token groups using Crude's
runtime. Each native invocation starts fresh and replays that prefix.

* At all 1,480 checkpoints, candidate Linux x64, QEMU Linux ARM64 and both
  Wasm builds in Node matched the locked Linux x64 driver on every RGB
  byte and the full parsed accessibility tree. Each path covered
  1,082,689,536 full-resolution pixels. Both Wasm status codes agreed.
* The three native builds also matched the original logical raster at
  1,146 compact-scene checkpoints. The ten full-size scenes already
  render at their logical size. The three standalone drivers use the
  Pages resolution.
* Crude's optional `tests/pages-browser.mjs` intercepts requests locally.
  On each build Chromium matched 309 canvas, WebGL 2 and WebGPU frame
  readbacks and checked live interaction, replay, filtering, mobile keys
  and all 80 deep links. These use software graphics drivers. Native
  gallery comparisons are headless. The [editor tests](../../examples/transit/editor/)
  cover a separate desktop window and browser session.

The output directory contains `report.json`, per-input `gallery.jsonl`
with event tokens and hashes, and one decimal transcript per transit
target plus `expected.txt`. The module digest covers the sorted mapping
from module filenames to SHA-256 values serialized by Python's
`json.dumps`. The gallery log digest covers every line in catalog order.
A mismatch fails the run. Gallery assertions include the scene, sequence,
input prefix and backend.

## Locate a transit difference

[The comparison](transit.py) uses the six shipping entries and driver
arguments from the [host matrix](../../agent/capabilities/). Linux x64
runs directly. Linux ARM64 runs under QEMU. The rebuilt Mach-O entry
runs under QEMU with the repository's Linux syscall adapter. Windows
x64 uses the PE compiler and application under Wine. Standalone and
runtime Wasm both run in Node. Native Apple and Windows operating
systems and physical ARM64 hardware remain untested here.

Every adapter receives the same [seed-42 file](../../examples/transit/events/v1.bin).
[The probe](trace.oil) first runs the unmodified saved replay, then
reapplies each event through the live simulation. It compares both
post-step hashes and also hashes the same 112 canonical state bytes
immediately after each edit, before movement. The Python oracle uses
[absolute departure times](../../examples/transit/core/oracle.py).
The trace interleaves edits in ID order with one step for every tick,
including empty ticks. All hashes are unsigned decimal with LF.

The first 24 edits share tick zero. A mismatch at edit 2 is distinct
from a mismatch at the end of that tick. On a different transcript,
`first-divergence.json` preserves the earliest checkpoint across targets,
the observed and expected lines, tick, phase and last applied ID. For
an edit it includes the decoded record, byte offset and exact hex bytes.
At a step it gives the last input of that tick as context. An empty tick
has a null event. The report also keeps each failing target's own first
difference. [Negative tests](test_transit.py) exercise event ordering,
empty ticks, truncated output and extra output.
