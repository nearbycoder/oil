# Relay

Relay is a shared project board for small teams. Move a card in
the [Crude desktop app](desktop/), then leave a comment in the
[browser](web/index.html). Both clients receive live board changes over
WebSockets and submit edits to the same Oil HTTP service.
The service owns the team assignments, board rules and persistent data.
The desktop client is Oil. The browser uses HTML, CSS and JavaScript with
an embedded font and no third-party requests.

[Run on one machine](#run-it-locally) or [connect two machines over
HTTPS and secure WebSockets](deploy/). The second setup puts Caddy
between the browser, desktop and the loopback Oil service.

## Download both clients and the server

Choose the [Linux x64](https://nearbycoder.github.io/oil/relay/relay-linux-x64.tar.gz)
or [Linux ARM64](https://nearbycoder.github.io/oil/relay/relay-linux-arm64.tar.gz)
archive. The [manifest](https://nearbycoder.github.io/oil/relay/manifest.json)
lists the Oil version, exact Oil and Crude revisions, flags, sizes and
hashes. These links follow the latest site build. Check the archive
against its [checksums](https://nearbycoder.github.io/oil/relay/SHA256SUMS)
in a fresh directory. For example, with the x64 archive and checksum file
in the same directory, run

```sh
set -e
grep '  relay-linux-x64[.]tar[.]gz$' SHA256SUMS | sha256sum -c -
tar -xzf relay-linux-x64.tar.gz
cd relay-linux-x64
```

Follow [the included quick start](START.md) in the extracted directory.
The desktop needs a local X11 or Xwayland display. The server and browser
also work with two browser tabs.

To reproduce both downloads on Linux, set `CRUDE_ROOT` as described below
and point `QEMU_AARCH64` or `QEMU_X86_64` at the other CPU's emulator.
From the root of a clean Oil checkout, run
`python3 -IB bootstrap/examples/relay/downloads.py NEW_DIRECTORY`.
The builder extracts and verifies each archive, compares desktop
previews, tests a live move and checks the saved revision after restart.
`OIL_RELAY_DOWNLOADS=1 scripts/pages.sh` runs this step for the website.
A site build without this option shows the source instructions alone.

## Run it locally

Use a Linux x64 or ARM64 development checkout, Bash, Python 3 and GNU
coreutils. The optional desktop build also needs Git, tar and a local
[Crude checkout](https://github.com/nearbycoder/crude) containing the
[pinned revision](desktop/crude.rev). Set `CRUDE_ROOT` to its
absolute path before building to include the desktop binary and licenses.

```bash
set -eu
work=$(mktemp -d)
bootstrap/examples/relay/build.sh "$work/app"
"$work/app/init.sh" "$work/data"
printf 'Relay files are in %s\n' "$work"
(cd "$work/data" && exec ../app/relay ../app/index.html 8787)
```

The build verifies the compiler hashes, copies the server sources and
their dependencies to a fresh locked project, then runs check, test and
build with `--checked`. The server prints its port once it is ready.
Omit `8787` to let Linux choose one. Use the printed directory as
`work` in a second terminal.

1. Open <http://127.0.0.1:8787/>. Paste the key from
   `$work/data/avery.key` into the sign-in form. Studio starts with six
   cards. Open a card to read its comments or change its assignee.
2. Start `"$work/app/desktop" 8787 "$work/data/sam.key"` or use the Sam
   key in another browser session. Move a card. Avery sees the change
   as soon as the server saves it. For displays requiring X authentication, see the
   [desktop instructions](desktop/#build-and-run).
3. Sign in with `ellis.key` to see the separate, initially empty
   Fieldwork board. Stop the server with Ctrl+C and repeat only the
   server command to resume both boards.

Use this demo with trusted local users. The three accounts are fixed.
The local launch command serves plain HTTP on loopback. Each key is a
random 128-bit bearer credential. Keep the data directory private.
The browser uses tab session storage when available. Sign out to clear
the key. To rotate one key, stop the server, generate a fresh directory
with `init.sh`, and replace just that account's key file.

## HTTP API

Send requests to the exact loopback address above. API calls require
one `Authorization: Bearer <key>` header. Writes require
`Content-Type: application/json` and the current team revision.

| Method and path | JSON request fields |
| --- | --- |
| `GET /api/board` | No body |
| `POST /api/cards` | `revision`, `title`, `lane`, `assignee` |
| `PUT /api/cards` | `revision`, `id`, `title`, `lane`, `assignee` |
| `POST /api/move` | `revision`, `id`, `lane` |
| `POST /api/comments` | `revision`, `card`, `text` |
| `DELETE /api/cards` | `revision`, `id` (also removes the card's comments) |

Success returns the complete board with `revision`, `team`, `me`,
`members`, `cards` and `comments`. The server derives membership and
comment authorship from the key. Lanes 0, 1 and 2 mean Backlog, In
progress and Done. Assignee 0 means unassigned. Titles and comments
allow up to 80 and 240 UTF-8 bytes. Both editors support Unicode input,
renaming, reassignment and deletion. The [desktop guide](desktop/#edit-utf-8-text)
also covers clipboard, undo and keyboard controls.

If two people edit the same revision, one write succeeds and the other
gets HTTP 409. Review the new board before resubmitting a draft. After
a lost reply, reload before retrying. A request may already have
committed. Other errors include invalid input (400), invalid key (401),
missing card (404), wrong method (405), capacity exceeded (413) and
failed storage commit (503).

## Live updates

Connect to `ws://127.0.0.1:8787/api/live` on the same port as the board.
Send one text message containing `Bearer ` followed by the account key.
Keep the key out of the URL. A browser must supply the page's exact
origin. Native clients can omit Origin. An invalid key or a second
application message closes the socket with code 1008.

The first text frame contains the same JSON as an authenticated
`GET /api/board`. Each successful save makes the new board available
to every subscriber on that team. A slow client can skip intermediate
revisions. Each snapshot is complete, so the client only needs to keep
the newest one. Rejected edits and failed saves produce no update.

The browser and desktop reconnect with delays from 0.5 to 8 seconds
and receive a fresh snapshot. Edits in progress stay local. Neither
client periodically fetches the board. HTTP still handles sign-in in
the browser, manual refresh in the desktop, edits and conflict recovery.
If the server rejects a key, automatic reconnect stops. Sign out in the
browser or restart the desktop with the correct key file.
To see recovery, stop the service with a draft open, then restart it
on the same port with the same data directory.

## Storage and checks

Each team has space for 32 cards and 64 comments. The [board](board.oil)
loads six pages and validates the row counts, IDs, references and text.
The [service](service.oil) prepares the complete reply before committing
all pages and the revision in one [Oil store](../../lib/store/)
transaction. The working directory holds `relay.oilkv`. Reserve
`.oil.init` and `.oil.tmp` for recovery. The advisory directory lock
excludes cooperating writers. Back up the directory with the server
stopped. The Linux [durable commit](../../tests/durable/) syncs the candidate
before replacing the file and then syncs its directory. A failure before
replacement returns HTTP 503 and leaves the old revision in place.

If the directory sync fails **after** replacement, the new revision is
already visible. The edit succeeds, the server pushes the new revision
and snapshots include `"syncPending":true`. Both clients show a warning.
Do not repeat that edit. Check the filesystem and back up the board
before restarting. The warning is in memory for that team until another
confirmed commit or a restart. A restart alone gives no proof that the
old directory sync succeeded. Tests cover process interruptions and
reported I/O failures. Physical power loss remains untested.

The [server](main.oil) has eight slots. At most six may be WebSockets,
leaving two available for HTTP. Further upgrades get HTTP 503.
After ten idle seconds the server sends Ping. A silent client gets
another ten seconds to respond. Synchronous disk writes can delay all clients.
Run `bootstrap/examples/relay/verify.sh` from the repository root for
the HTTP, isolation, capacity, conflicting edit, failed save, corruption
and restart checks. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64
for the other CPU. Set `CRUDE_ROOT` for desktop checks and `XVFB` for
window readback. Set `PLAYWRIGHT_MODULE` to Playwright's module path
and `CHROMIUM` to a browser executable for two-client tests at desktop
and phone widths. Set `RELAY_TEST_HEARTBEAT=1` to wait for real idle
deadlines and verify that active clients stay connected while silent
ones are released. Set `CADDY` for the [HTTPS and WSS test](deploy/#verify-locally).
