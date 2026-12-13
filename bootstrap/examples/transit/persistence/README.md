# Crossing maps and replays

The Crude browser and Linux X11 editors use the same [Oil history](history.oil)
and [migrated simulation](../migration/). They exchange ordinary
[OTRP files](../events/README.md#wire-format) with each other, the CLI and the
[shared room](../sync/). Both editors read versions 1 and 2 and write version 2.

## Build

Run from the Oil root on Linux x64 or ARM64 with the
[migration prerequisites](../migration/README.md#build-offline). The build
checks the compiler hashes and extracts the pinned Crude revision from local
Git history. It runs the migration and its locked tests in a new directory.
Use a trusted checkout and an executable temporary filesystem.

```bash
set -eu
export CRUDE_ROOT=/path/to/crude
t=bootstrap/examples/transit
work=$(mktemp -d)
out=$work/editor
python3 -IB "$t/persistence/build.py" "$out"
```

To reuse an existing migration run, append `--base /path/to/upgraded`.
The compiler, reviewed project, transaction and client artifacts must still
match. [build.py](build.py) adapts copies of the live input handlers in
`$out/src`. The migration project, frozen replay and original clients stay intact.
Add `--sync "$t/sync/browser.js"` for the optional loopback browser client.
Keep the two license files with any copy of `app/index.html`.

## Try both formats

Open **`$out/app/index.html`** directly. Press **L**, type **0** and press Enter
to close the first route. Press the period key, set another speed and compare
the two downloads.

| Browser | Desktop | Result |
| --- | --- | --- |
| Save map | M | `crossing-map.otrp` stores the network at tick zero. Vehicles start at their departure stops. |
| Save replay | E | `crossing-replay.otrp` stores the active edit history with its original ticks and seed. |
| Open file | O for map, I for replay | Validate the entire file, then pause at the last edit before stepping that tick. Either name can hold either format. |
| Undo, Redo | Z, Y | Undo or redo one accepted edit. A new accepted edit ends the redo branch. |
| Watch replay | R | Play at 20 ticks per second through the last recorded tick. Space pauses, period steps, Escape returns early. |

Use shortcuts outside the numeric field. The browser also accepts Z, Y, R,
Ctrl/Cmd+Z and Ctrl/Cmd+Shift+Z. See the original [controls](../editor/) for
stops, routes and dwell. Clearing a speed with Backspace selects Auto.
The [v2 encoding](../migration/README.md#contract) retains closed routes,
explicit 16 and Auto as distinct values.

Maps contain a stop event for every placed stop, followed by each active
route and its nonzero dwell setting. Replays preserve all edits up to the
undo cursor. The file format omits trailing idle time, draft values, cursor,
play state and redo history. A replay can have 65,535 edits and occupy at most
1 MiB. A failed load preserves the current network and history. The starting
demo protects its 14 setup edits until a file is loaded.

The offline browser saves the active replay in local storage after each edit
when available. Reloading the same page restores it. Use a download for a
portable copy. A [shared browser room](../sync/) keeps its edits separate from
that local save. Desktop exchanges files manually.

On a local 24-bit X11 display, launch the desktop editor from a private data
directory. Choose scale 1 or 2. For authenticated displays, follow the
[window instructions](../editor/README.md#build-offline) and append `--cookie`.
Use Q to quit. Each save replaces the corresponding file in this directory.
Use a single writer. Linux file replacement can leave `.oil.tmp` after an
interruption and does not guarantee durability after power loss.

```bash
number=${DISPLAY#:}
mkdir "$work/data"
(cd "$work/data" && "$out/app/crossing" 1 "/tmp/.X11-unix/X${number%%.*}")
# After exporting with E, replay the same file with the migrated CLI.
"$out/upgraded/transit" replay "$work/data/crossing-replay.otrp"
```

## Verify

Use Chromium and Xvfb, or set `XSERVER=Xwayland` on a Wayland desktop.
Set `CHROME` for a Chromium executable outside PATH. Run with a fresh output
path. This accepts the same `--base` and `--sync` options as the builder.

```bash
python3 -IB "$t/persistence/verify.py" "$work/proof" --base "$out/upgraded"
cat "$work/proof/report.json"
```

The [verifier](verify.py) sends keys to four launches of the packaged
desktop binary on a private X server. It compares exact files with the
independent [wire oracle](../migration/traces.py) and every replay hash with
the migrated CLI. [Chrome checks](browser-test.js) capture both download
blobs, open files through the input handler and restart a private browser
profile. They cover undo, redo, branching, invalid loads, playback, local
restoration, the frozen v1 replay, an empty map and the last slot of a full
1 MiB file. The build report includes ordered source hashes, compiler, target
and flags. Linux uses `check --json --all --must-use --strict-borrows` and
`build --must-use --strict-borrows`. Wasm uses `--runtime --locations`.

### Integration

`window.crossing.read()` returns a fresh Uint8Array. `apply(bytes)` validates
and installs a remote replay or throws. `subscribe(callback)` returns an
unsubscribe function. Only local accepted edits, undo, redo, opening a file
and resetting the demo trigger callbacks. Clock ticks and replay playback
leave the log unchanged. A remote update replaces it without echoing it.

The shared history uses cells 214–220 and the core's committed snapshot at
1,500,128. It stages incoming packed bytes at cell 1,700,000 and preserves
Crude's low cells at 1,850,000 while the codec validates at byte zero.
Desktop file I/O uses cells starting at 1,999,900. Rebuilding a prefix for
undo and redo costs one pass over the active events and elapsed ticks.
