# Relay desktop

Open the same team board in a native Linux window and in the [web client](../web/index.html).
The desktop client uses Crude's HD painter and X11 driver, Oil's
[JSON library](../../../lib/json/README.md) and the [loopback WebSocket
and HTTP clients](../../../lib/web/client/README.md). Drag a card to another
column, edit its title and assignee together, or paste a comment. The server
checks each edit's revision and pushes the resulting board to both clients.
The desktop connects to the local port on 127.0.0.1. It can also
reach a remote Relay server through the [local TLS proxy](../deploy/).

## Build and run

Start in the Oil repository root on Linux x64 or ARM64. Use Bash, Git, tar,
sha256sum, Python 3 and a local [Crude checkout](https://github.com/nearbycoder/crude)
containing the commit in [crude.rev](crude.rev).
The build extracts that commit into a temporary directory and verifies the
host seed before checking and building with `--checked`.

```bash
export CRUDE_ROOT=/path/to/crude
app=bootstrap/examples/relay
work=$(mktemp -d)
"$app/build.sh" "$work/bin"
"$work/bin/desktop" --preview > "$work/demo.png"
"$work/bin/init.sh" "$work/data"
(cd "$work/data" && exec "$work/bin/relay" "$work/bin/index.html") > "$work/port" &
server=$!
while [[ ! -s "$work/port" ]] && kill -0 "$server" 2>/dev/null; do sleep .05; done
port=$(cat "$work/port")
"$work/bin/desktop" "$port" "$work/data/avery.key" --preview > "$work/live.png"
"$work/bin/desktop" "$port" "$work/data/avery.key"
kill "$server"
```

The standalone preview renders a sample without a display, server or key.
The second preview fetches the authenticated board and exits nonzero on
failure. Both write a 1200 × 760 PNG to standard output. For a desktop-only
build run `"$app/desktop/build.sh" "$work/another-desktop"` with a fresh output
path. Set `OIL_COMPILER` to select a different executable or `OIL_TARGET` to
cross-build for the other Linux CPU. Keep the Crude and HD font licenses
from the full build with redistributed binaries.

The window needs a local 24-bit X11 or Xwayland display with `DISPLAY=:N`
or `:N.0`. When the display requires a cookie, replace the window command
above with the following pipeline on your trusted local display.

```bash
xauth list "$DISPLAY" | awk '$2 == "MIT-MAGIC-COOKIE-1" { print $3; exit }' |
  "$work/bin/desktop" "$port" "$work/data/avery.key" --cookie
```

Pass a file containing the account's 32 lowercase hexadecimal digits followed
by LF. Avery and Sam share Studio. Ellis has a separate Fieldwork board.
Use a separate data directory for each server instance.

## Controls

| Action | Pointer | Keyboard |
| --- | --- | --- |
| Select a card | Click a card, wheel to scroll a long lane | Tab / Shift+Tab or arrows |
| Move it | Drag across lanes or choose a status | 1 Backlog, 2 In progress, 3 Done |
| Create | New card, a lane's +, or Add card | N |
| Rename or reassign | Edit | E |
| Set status and assignee in the editor | Click a status and a member or Unassigned | Tab / Shift+Tab for status, Up / Down for assignee |
| Delete a card and its comments | Delete, then Delete card | Delete, then Enter to confirm or Escape to cancel |
| Read comments | Older / Newer or wheel in the inspector | Page Up / Page Down |
| Comment | Write a comment | C or Enter |
| Submit or discard | Create card, Save changes, Post comment, Cancel | Enter or Escape |
| Refresh or exit | Close the window to exit | R to refresh, Q outside an editor, Ctrl+Q anywhere |

The window starts at 1200 × 760. Resize it from 720 × 456 to 2400 × 1520.
Crude scales the board to fit and centers it. Pointer actions follow the
scaled controls. Clicks in the margins have no effect.

### Edit UTF-8 text

Try typing `Caf`, then press Ctrl+Shift+U, type `e9` and press Enter.
The field now reads `Café`. The first Enter inserts the character. A
second Enter submits the draft. Crude also accepts mapped X11 keys,
dead accents and common Compose sequences. Escape cancels a pending
composition before it can close the editor.

- Click to place the caret or drag to select. Use Left, Right, Home and
  End with Shift to extend the selection, or Ctrl+A to select everything.
  Cursor movement, Backspace and Delete operate on Unicode scalars.
- Ctrl+C and Ctrl+X copy or cut the selection, or the entire draft if
  nothing is selected. Outside an editor Ctrl+C copies the card title.
  Relay serves the X11 CLIPBOARD selection while the window owns it.
- Ctrl+V requests the clipboard asynchronously. A paste must fit on one
  line within the field's UTF-8 byte budget, 80 for a title and 240 for
  a comment. Invalid or oversized input leaves the draft and selection
  intact. Moving the caret or closing the editor cancels a pending paste.
- Ctrl+Z undoes up to twelve text edits in the current field. Ctrl+Y or
  Ctrl+Shift+Z redoes them. Loading the latest card clears this history.

Crude draws Fira Sans outlines for printable ASCII, Latin-1, Latin
Extended-A, common Greek and Cyrillic letters, and selected punctuation.
Unsupported scalars display as question marks. Their original UTF-8
bytes survive selection, copying and saving. The renderer uses
left-to-right glyphs without complex text shaping, and the editor has
no external input method integration.

### Inspect keyboard controls

The X11 window exposes Crude's `_CRUDE_SEMANTICS` JSON property with
control roles, names, state, shortcuts, focus and physical bounds. Use
`xprop _CRUDE_SEMANTICS` and click the window to inspect it. This is a
custom interface for tools that understand Crude's schema. Relay does
not register an AT-SPI service.

By default the property omits the contents of the board and drafts.
On a trusted display, set `RELAY_ACCESS_TEXT=1` when starting the
window to include visible titles, the current comment, member choices
and draft text. Other programs on the display can read these values.

## Live connection

The window subscribes to [the board stream](../#live-updates) on startup.
Crude's `x_wait_input` waits for X11 and WebSocket input together. Each
turn reads at most 4096 bytes of a frame, so even a partial snapshot
leaves the window responsive. The client needs Linux's
`/proc/sys/kernel/random/uuid` for fresh handshake and frame randomness.
The opening handshake, control replies and user-requested HTTP calls
can each wait up to 750 ms. A silent connection is dropped after
25 seconds. Press R for a one-time HTTP refresh.

The last complete board stays visible during an outage. A 409 response
reloads the board and keeps the draft. A pushed change to the card's title,
status or assignee blocks saving an open card edit until you choose **Load
latest** (Ctrl+L) or **Keep my edits** (Ctrl+K). Keeping your edits retains
all three local fields. Review them before pressing Enter to save.

If another user deletes the card, Ctrl+K copies an open title draft into
a new card form. A separate Enter creates it. A comment draft stays bound
to its original card. Copy the text before closing it. Any new revision
invalidates a pending delete confirmation.

Relay never retries a write automatically. Check the latest board before
trying again after a timeout. Drafts live in memory and close with the window.

## Verification

Run the following with the server built above. Set `XVFB` to the Xvfb executable
if it is outside PATH.

```bash
python3 -IB "$app/desktop/verify.py" "$work/bin/relay" --require-x11
```

The test starts a separate server with fresh data. It checks previews and
credential rejection. A second Crude client on a private authenticated Xvfb
reads the actual window pixels before and after a change by Sam, compares
them with live PNG output, then exercises dragging, creation, editing,
reassignment, comments, conflict resolution and confirmed deletion.
It verifies physical pixels and pointer input after resizing, reads the
semantics property with and without text, and exchanges UTF-8 selections
with a separate clipboard owner. Cases include exact byte limits,
overlong input and a delayed reply after switching editors.
A controlled peer checks a bad opening response, Ping and Pong, a 64 KiB
frame, typing during an interrupted transfer, draft preservation after
reconnection and HTTP 409 recovery with an older push still in flight.
Without `--require-x11`, missing Xvfb skips these window checks and the
report records `"x11": false`.

To run the desktop and test peer on the other CPU under emulation, set
`OIL_TARGET=linux-arm64` with `QEMU_AARCH64`, or `OIL_TARGET=linux-x64`
with `QEMU_X86_64`, on the Python verification command. Point the QEMU
variable at the user-mode emulator and keep the server native.

The renderer uses cells 65536–977535 for the frame and Crude's HD scratch
space starting at 983000. Desktop state and staging stay below cell 20000,
with 1536 JSON tokens at 2000 and alternating board snapshots at 12000
and 16000. The HTTP client owns packed bytes 9000000–9199999 and the live
client owns 9200000–9399999. Reserve cells 50000–65535 for Crude's
packets, keyboard map, wait table, clipboard and semantics builder.
