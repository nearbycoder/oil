# Crossing

Build a transit network on a 32 × 24 map. Seven stops and six routes are
already in service. Press **Play** to run the simulation at 20 ticks per
second or use **Step** to pause and advance one tick. The map, controls,
editing rules and simulation are Oil code shared by the X11 and browser
hosts. Sessions live in memory. Reopen the app to start over.

## Build offline

Use the Oil repository root on Linux x64 or ARM64 with Bash, Git, tar,
sha256sum, Python 3.8+ and a local [Crude checkout](https://github.com/nearbycoder/crude).
The build extracts Crude commit `860a1c642f2572e2612486e943a921f7d059d0f7`
from local Git history into a fresh temporary directory. Crude pins Oil
v0.2.0 at `7f8c078f3cdfca4fc3184e1ba5fbecab2998840d`. Its density helper
prepares the two-scale painter without changing either checkout.

```bash
export CRUDE_ROOT=/path/to/crude
editor=bootstrap/examples/transit/editor
work=$(mktemp -d)
"$editor/build.sh" "$work/app"
"$work/app/replay" 2 png > "$work/map.png"
```

Open the generated **`app/index.html`** directly. It embeds the Wasm module
and needs no server or network connection. Use the scale links below the
map to reopen at 1× or 2×. Keep the two license files with distributed
copies. The source HTML is a build template.

On a local 24-bit X11 or Xwayland display that already accepts local
clients, run the following. Choose `2` for a 1568 × 1104 window or `1` for
784 × 552. Close the window or press Q to print the final state and Crude
tree as two JSON lines.

```bash
number=${DISPLAY#:}
"$work/app/crossing" 1 "/tmp/.X11-unix/X${number%%.*}"
```

For local displays requiring authentication, use Crude's
[window instructions](https://github.com/nearbycoder/crude/tree/860a1c642f2572e2612486e943a921f7d059d0f7#linux-window)
and append `--cookie`. The program reads the display cookie from stdin.

## Edit a route

| Goal | Keyboard | Pointer |
| --- | --- | --- |
| Place or move a stop | S, move with arrows, Enter to choose | Choose Stops, then an empty square. To move, first select an existing stop. |
| Create a route | 7 or 8, then Enter at two different stops | Select an empty route and tap two stops |
| Change endpoints | 1–8 or C for the selected route, then choose two stops | Choose the route or Connect and tap the new endpoints |
| Adjust dwell | D, enter 0–255 or use arrows, Enter to save | Select the dwell field, type the ticks and choose Apply |
| Cancel | Escape restores the saved dwell and clears any pending stop | Tap a tool to cancel an endpoint selection |
| Run or pause | Space on the map | Play or Pause |
| Pause and advance | Period outside the dwell field | Step |

Tab and Shift+Tab move between enabled controls. Enter activates the
focused control. Reconnecting a route restarts its vehicle and resets
dwell to zero. A dwell edit applies on the next arrival. Moving a stop
keeps its connections. The editor supports 16 stops and 8 routes. It
pauses at tick 65,535. Each host catches up at most 20 ticks per update.

## Verify desktop and browser

The verifier needs a Chromium-family browser with headless mode. Set
`CHROME` if it is outside the usual search path. With `Xvfb` installed,
the verifier also launches an authenticated, private X server. On a
Wayland desktop without Xvfb, set `XSERVER=Xwayland` for a temporary
nested window. Replay never sends input to an existing display or tab.

```bash
"$editor/verify.sh" > "$work/report.json"
python3 -c 'import json,sys; assert json.load(sys.stdin)["x11"]' < "$work/report.json"
```

A missing X server leaves `x11` false and prints a skip message. The
second command requires both hosts. A missing browser or a failed
comparison stops the verifier. The tests use a private profile and
temporary files. Allow space for one recording of raw RGB, about 174 MiB.

[The recording](session.json) covers keyboard-only construction, a
rejected same-stop connection, rejected dwell 256, recovery, pointer
rerouting, moving a connected stop, play, pause and single stepping.
Setup and every action produce a checkpoint at both scales.

* The native software renderer produces the reference RGB bytes and two
  JSON lines. State includes the complete network and the most recent
  post-step hash as decimal text. Pending edits appear immediately in
  the network. The hash changes on the next simulation step.
* Chromium dispatches DOM keyboard, text and pointer events and reads
  back the canvas. The verifier compares RGB SHA-256, full state and
  the Crude tree. It also checks DOM focus, labels, roles, values,
  selection and disabled states. A separate clock check advances across
  the first 50 ms boundary, catches up three ticks and checks pause.
* The X11 replay uses Crude's own test client to send window events and
  read the actual window pixels. It uses the interactive input handler
  with a manual clock. A second check starts the packaged executable,
  moves focus, places a stop and closes it from another private client.
  The accessibility comparison covers Crude's tree. Screen-reader
  output and an OS accessibility bridge are outside this test.
* The two scales must agree on state and semantics. Each raster is
  compared at its own resolution. Failures identify the first differing
  checkpoint. The JSON report includes input and artifact hashes, the
  compiler seed, flags, target, browser version and per-action evidence.

## Integration

The build checks the host seed against [Oil's hashes](../../../SHA256SUMS).
It runs `check --json --all --must-use --strict-borrows` and
`build --must-use --strict-borrows` for native clients. The same seed
builds the checkout's Wasm generator, which compiles with
`--runtime --locations`. The first two sources are
[`events/events.oil`](../events/events.oil) and
[`core/sim.oil`](../core/sim.oil), followed by Crude and the editor.
`TRANSIT_ROOT` can point at an alternate directory with those same two
relative paths. The build records their exact hashes in `build.json`.

Cells 200–210 hold editor state and the desktop clock. Crude's 16-node
semantics group starts at 1000. The logical frame occupies
65536–498303, with 2× samples in Oil's separate pixel arena. The live
simulation at 1500000–1500127 stays disjoint. The editor feeds accepted
changes directly to `transit_apply`. It does not load the binary replay
file into the workspace or connect to a service.
