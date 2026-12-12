# Crude input and rendering checks

This optional test compares a running Crude Wasm scene with native Linux
replays after **each input**. It complements the [gallery replay test](../../targets/wasm/verify-gallery.mjs),
which covers the full scene manifest at setup and after replay.

From Oil on Linux x64 or ARM64, supply a trusted local Crude checkout.
The runner needs Bash, Git, tar, sha256sum, Node.js 18 or newer and a
writable, executable temporary directory outside Crude.

```sh
CRUDE_ROOT=/path/to/crude bootstrap/tests/gallery/verify.sh
CRUDE_ROOT=/path/to/crude QEMU_AARCH64=/path/to/qemu-aarch64 bootstrap/tests/gallery/verify.sh
```

On ARM64 set `QEMU_X86_64` for the reverse check. With an emulator, the
host compiler also builds the other Linux gallery and Wasm generator.
The runner executes both under QEMU for all five scenes and requires
byte-identical Wasm modules from the two generators. Node runs the Wasm
on the host. This is a headless software rendering test.

## Which Oil version runs

The runner copies the needed Crude sources, tools, web host and `oil.lock`
into a temporary directory. Crude's snapshot tool reads the locked Oil
commit from **this Oil repository's local Git history** and checks the
seed hashes. The commit must be available locally. The test disables Git
fetches, leaves the lock and both checkouts untouched, and removes the
temporary builds on exit.

The reference gallery uses the locked host seed and fixed-point library.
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

Crude's `site/host.oil` and `site/runtime.mjs` receive one event at a time
in a persistent Wasm instance. Each native CLI call replays the same input
prefix from setup. At 39 checkpoints the runner compares every RGB byte
and the complete parsed JSON tree with the locked native result. It also
checks event status and specific state changes. A rejected native command
must exit 2 at the expected argument with empty stdout. The live Wasm
scene must retain the previous tree and pixels after rejection.

| Scene | Inputs and expected transitions |
| --- | --- |
| Tooltip | Hover and leave, including unchanged ticks and the one-millisecond wake tolerance |
| Zoompan | Fractional wheel motion, magnification, modified wheel input, a miss and reset |
| Grapheme | UTF-8 paste, capacity rejection, selection and deletion by cluster |
| Transition | Reverse a crossfade halfway through and return to the original frame |
| Mixdesk | Capture, rejected key, cancellation, release, mute and playback time at 992 × 736 |
