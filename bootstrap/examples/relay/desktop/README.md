# Relay desktop

Open the same team board in a native Linux window and in the [web client](../web/index.html).
The desktop client uses Crude's HD painter and X11 driver, Oil's
[JSON library](../../../lib/json/README.md) and the [loopback WebSocket
and HTTP clients](../../../lib/web/client/README.md). The window receives
board changes as the server saves them. Drag a card to another column or change its status in
the inspector. The server checks the revision of every edit.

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
| Create | New card, a lane's +, or Add card | N, Tab for status, Up / Down for assignee |
| Read comments | Older / Newer or wheel in the inspector | Page Up / Page Down |
| Comment | Write a comment | C or Enter |
| Submit or discard | Create card, Post comment, Cancel | Enter or Escape |
| Refresh or exit | Close the window to exit | R to refresh, Q outside an editor, Ctrl+Q anywhere |

The text editor accepts printable ASCII with Backspace. Limits are 80 bytes
per title and 240 per comment. Crude's font displays a question mark for
each unsupported Unicode character. Moving a card preserves its original
UTF-8 text. Use the browser to rename, reassign or delete an existing card.

## Live connection

The window subscribes to [the board stream](../#live-updates) on startup.
Crude's `x_wait_input` waits for X11 and WebSocket input together. Each
turn reads at most 4096 bytes of a frame, so even a partial snapshot
leaves the window responsive. The client needs Linux's
`/proc/sys/kernel/random/uuid` for fresh handshake and frame randomness.
The opening handshake, control replies and user-requested HTTP calls
can each wait up to 750 ms. A silent connection is dropped after
25 seconds. Press R for a one-time HTTP refresh.

The last complete board stays visible during an outage. A conflicting edit
reloads the board and keeps the draft. If another user deletes the card,
the draft cannot be submitted to a different one. A failed write is never
retried automatically. Check the latest board before trying again after
a timeout. Drafts live in memory and close with the window.

## Verification

Run the following with the server built above. Set `XVFB` to the Xvfb executable
if it is outside PATH.

```bash
python3 -IB "$app/desktop/verify.py" "$work/bin/relay" --require-x11
```

The test starts a separate server with fresh data. It checks previews and
credential rejection. A second Crude client on a private authenticated Xvfb
reads the actual window pixels before and after a change by Sam, compares
them with live PNG output, then exercises dragging, creation, keyboard
movement, comments and draft handling during updates and deletion.
A controlled WebSocket peer also checks a bad opening response, Ping
and Pong, a 64 KiB frame, typing during an interrupted transfer and
draft preservation after reconnection.
Without `--require-x11`, missing Xvfb skips these window checks and the
report records `"x11": false`.

To run the desktop and test peer on the other CPU under emulation, set
`OIL_TARGET=linux-arm64` with `QEMU_AARCH64`, or `OIL_TARGET=linux-x64`
with `QEMU_X86_64`, on the Python verification command. Point the QEMU
variable at the user-mode emulator and keep the server native.

The renderer uses cells 65536–977535 for the frame and Crude's HD scratch
space starting at 983000. Desktop state and staging stay below cell 20000,
with 1536 JSON tokens at 2000 and alternating board snapshots at 12000
and 16000. The HTTP client owns packed bytes 9000000–9199999, the live
client owns 9200000–9399999 and Crude's wait table uses cells 63512–63517.
