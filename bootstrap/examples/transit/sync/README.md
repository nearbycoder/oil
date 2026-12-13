# Share a Crossing map on loopback

Open two browser tabs on the same Linux machine. Close a route in one,
watch the other pick up the change, then undo it. Each tab has its own
playback clock. The room shares accepted edits and the active replay
history, including speed limits. A freestanding Oil executable serves the
editor, checks each replay and saves one room in its working directory.

## Run

Use the [persistent editor](../persistence/) build prerequisites, including
a local Crude Git checkout and the [speed-limit migration](../migration/).
From the Oil repository root on Linux x64 or ARM64, run the following
in Bash.

```bash
export CRUDE_ROOT=/path/to/crude
sync=bootstrap/examples/transit/sync
work=$(mktemp -d)
out=$work/build
data=$work/room
mkdir "$data"
python3 -IB "$sync/build.py" "$out"
(cd "$data" && exec "$out/serve" "$out/app/index.html" 3000)
```

Open [the room](http://127.0.0.1:3000/?sync) in two tabs. Use the numeric
address. Select a route, press **L**, type **0** and press **Enter**.
The revision below the file controls advances in both tabs. Try **Undo**
and **Redo**. Stop with Ctrl+C and restart the last command with the same
data directory and port to reconnect. The server prints the port on
startup. Pass 0 to have Linux choose one.

The first participant initializes an empty room with the starting network.
Use **Open file** to share an existing map or replay. Opening a file,
resetting the map or moving the history cursor changes the shared replay.
A remote update loads it at the last edit and pauses playback. Draft input,
selection, later clock ticks and the redo suffix stay local. Applying a
remote update can clear a draft.

Opening `app/index.html` directly, visiting the published static page or
omitting `?sync` keeps the editor offline. The room leaves browser autosaves
alone. **Save replay** downloads a portable copy of your current version.
The desktop editor can exchange these files. Live sharing requires the
browser and the local Oil service.

## Concurrent edits and disconnects

Tabs poll every 750 ms while idle. The client submits a complete replay
after a change and queues further edits while waiting. If the connection
breaks, it retries the same pending save. When another tab already saved
the same bytes, the client accepts that revision. If the maps differ, the
local changes stay visible and automatic writes stop.

* **Load shared map** discards the local edits. Save a replay first to
  keep a copy.
* **Replace shared map** submits your current edits against the displayed
  revision. A newer change prompts another decision.

There is no automatic merge. Unsaved room edits live in the tab until
acknowledged. Save a replay before leaving during a disconnect or conflict.

## Protocol and storage

The [HTTP handler](http.oil) serves `GET /` and `GET /index.html` from an
HTML file read once at startup. The [poll loop](main.oil) accepts six
nonblocking connections and handles one HTTP/1.1 request on each. Each
peer gets at most 4,096 socket bytes per turn and a ten-second budget.
Validation and storage run synchronously. Use a trusted local machine
and private data directory with a single server. Any local process can
read and replace the room. There is no authentication, TLS or file lock.

* `GET /session` returns the OTRP v2 replay and `X-Crossing-Version`.
  Pass the last version in the same request header to get 204 while
  unchanged. An empty room responds with 204 and version zero.
* `PUT /session` requires the last version in that header and a complete
  binary OTRP v2 body. The server checks it with the migrated Oil codec.
  A successful save returns 204 with the new version. A stale save returns
  409 with the current version and replay. An invalid submission returns
  400, an oversized body 413 and a failed replacement 500.
* The maximum replay is 1 MiB including its header, or 65,535 edits.
  The version stops at 4,294,967,295. Use a new private room and import
  a saved replay to start a fresh counter.

[Storage](storage.oil) writes `crossing.bin` with a little-endian u32
version, its bitwise complement and the replay. Version zero has no replay.
Replacement writes `.oil.tmp` then renames it before publishing the new
revision. Restart checks the header and validates the committed replay
before discarding an abandoned temporary file. A broken base, including
a partial first creation, or a temporary file without a base stops startup.
Preserve those files for inspection. The guarantee covers process
interruption on a functioning local filesystem. There is no power-loss
guarantee or protection from external writers.

## Verify

Set `CRUDE_ROOT` as above and run `bootstrap/examples/transit/sync/verify.sh`.
Set `CHROME` if Chromium is outside PATH. Both the verifier and the build
accept `--base PATH` to reuse a trusted migration output from this compiler.
The build records the host target, seed digest, flags and source digests in
`sync.json` and `app/build.json`. Native builds check with
`--json --all --must-use --strict-borrows` and build with both strict
flags. The Oil Wasm generator uses `--runtime --locations`.

The [loopback checks](verify.py) exercise malformed and stale submissions,
incomplete requests, failed replacements, a full-size replay and a process
killed after 27 bytes of a replacement. They verify the previous revision
after restart and refusal of damaged files. The [browser recording](browser-test.js)
uses two live editor frames and a separate offline editor in a temporary
Chromium profile. It drops a real acknowledgement at the browser, simulates
disconnects, checks both conflict decisions and compares the final replay
with the server after a restart.
