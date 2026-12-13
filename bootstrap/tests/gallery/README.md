# Crude input and rendering checks

This optional test compares native Linux and Wasm output at setup and
after **each input** in Crude's scene replays and walkthroughs. It also
rebuilds four scenes with small source edits and checks their behavior.
The separate [gallery replay test](../../targets/wasm/verify-gallery.mjs)
uses a smaller driver to compare the start and end of each scene replay.

From Oil on Linux x64 or ARM64, supply a trusted local Crude checkout.
The runner needs Bash, Git, tar, sha256sum, Python 3, Node.js 18 or newer
and a writable, executable temporary directory outside Crude.

```sh
CRUDE_ROOT=/path/to/crude bootstrap/tests/gallery/verify.sh
CRUDE_ROOT=/path/to/crude QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/gallery/verify.sh
```

On ARM64 set `QEMU_X86_64` for the reverse check. With an emulator, the
host compiler also builds the other Linux gallery and Wasm generator.
The runner executes both under QEMU and requires byte-identical Wasm
modules from the two candidate generators. Node runs Wasm on the host.
Allow several minutes with an emulator. The test exercises headless
software rendering. It does not open a window or test a browser or GPU.

## Which Oil version runs

The runner copies Crude's working sources, replay data, build tools, site
files and `oil.lock` into a temporary directory. Crude's snapshot tool reads
the locked Oil commit from **this repository's local Git history** and checks the
seed hashes. The commit must be available locally. The test disables Git
fetches, leaves the lock and both checkouts untouched, and removes the
temporary builds on exit.

For both original and edited sources, Crude's `tools/build-gallery.sh`
builds a reference native CLI. Its `tools/pages.py` independently builds
and checks the reference Wasm modules and produces the replay catalog.
Both use the locked host seed and libraries. Pages builds its Wasm
generator from the same snapshot. All Pages output stays in the
temporary directory.

For the candidate, the checked-in host seed first compiles this worktree's
[`bootstrap/oil.oil`](../../oil.oil). That compiler builds the native gallery,
scene registry and Wasm generator using this worktree's sources. This
comparison can catch an error shared by the candidate backends.

The cases were verified with Crude `f006dbfc846469e72e34a35779f90e248fb783bd`
and its Oil pin `07b14d6ead15143dac2b9739de4f89408eaf2653`. The test uses
the supplied Crude working files and their lock. Scene coordinates,
tree fields, timing and web hooks depend on that checkout. Review the
expected transitions when those interfaces change.

## What gets compared

The runner reads every scene in `examples/scenes.txt`. Crude's catalog
supplies the tokens from `tests/*.replay` and `tests/interactions.txt`,
including quoted paste strings. The three standalone demos only run in
Crude's own Pages check.

The current catalog includes a `pixelRatio` for each scene. Use
`rgb2x` on the native driver and generate the web drawing code with
`tools/density.sh --web` for scenes with a doubled backing surface.
High-resolution scenes already draw at their output size. The temporary
copy also includes Daybook and the setup guide used by Crude Pages.
Catalogs from before this change keep the original single-scale build.

Each sequence starts two fresh Wasm instances, locked and candidate.
Crude's `site/runtime.mjs` sends the same events one at a time to both
and the runner compares their return codes. Each native CLI call replays
the accepted prefix from setup. At every checkpoint, all backends must
match every RGB byte and the complete parsed JSON tree of the locked
native result. A successful event can change the tree alone.

At the revisions above, 77 scene replays, 200 walkthroughs, five focused
cases and four edited replays cover 1,259 input events. Including setup,
that gives 1,545 trees and 463,256,064 pixels per backend. The counts
include extra timer and history events in the source edit checks.

## Source edits

[`edit.mjs`](edit.mjs) changes a second private copy before either build.
Each substitution must match exactly once. The runner compares each
edited replay with its rebuilt references and checks the specific
differences from the original.

| Scene | Expected effect |
| --- | --- |
| Forms | Delaying validation keeps Orbit pending at 400 and 449 ms. At 450 ms the error, tree and pixels match the original. |
| Precision | Halving the tuning step to 0.125 changes the result of the left arrow from 3 to 3.125. |
| Nodegraph | The arrow step shrinks from 16 to 12 pixels in all four directions. Undo and redo restore the tree and frame. |
| Planner | Changing the selected day's accent from purple to green affects both Wednesday and Thursday during a drag. Every tree stays identical across builds. |

## Focused cases

These cases add explicit expectations for state changes and rejection.
A rejected native command must exit 2 at the expected argument with
empty stdout. Both live Wasm scenes must retain the previous tree and
pixels after rejection.

| Scene | Inputs and expected transitions |
| --- | --- |
| Tooltip | Hover and leave, including unchanged ticks and the one-millisecond wake tolerance |
| Zoompan | Fractional wheel motion, magnification, modified wheel input, a miss and reset |
| Grapheme | UTF-8 paste, capacity rejection, selection and deletion by cluster |
| Transition | Reverse a crossfade halfway through and return to the original frame |
| Mixdesk | Capture, rejected key, cancellation, release, mute and playback time at 992 × 736 |
