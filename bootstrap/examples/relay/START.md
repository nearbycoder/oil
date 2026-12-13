# Relay for Linux

Download the archive for your CPU from [the Relay section](https://nearbycoder.github.io/oil/#relay)
and its `SHA256SUMS` to a new directory. On a Linux x64 machine use

```sh
set -e
grep '  relay-linux-x64[.]tar[.]gz$' SHA256SUMS | sha256sum -c -
tar -xzf relay-linux-x64.tar.gz
cd relay-linux-x64
```

For ARM64 use `relay-linux-arm64` in all three commands. If you are reading this
from the extracted directory, start here. Check the files before launching
anything.

```sh
sha256sum -c SHA256SUMS
```

Create a private data directory once. The helper uses Bash, GNU coreutils
and /dev/urandom. Never share the whole directory.

```sh
./init.sh data
```

Start or resume the Oil service. Keep this terminal open.

```sh
(cd data && exec ../bin/relay ../index.html 8787)
```

Open <http://127.0.0.1:8787/> and sign in with the key from
`data/avery.key`. In another terminal, start Sam's desktop app.

```sh
./desktop 8787 data/sam.key
```

Move a card or post a comment. Both clients receive updates over
WebSockets. Ellis has a separate board. Stop the service with Ctrl+C.
Keep the data directory across runs. To use a fresh copy of the app
with an existing board, run the new server from the existing data
directory with absolute paths to the new executable and HTML file.

The desktop needs a 24-bit local X11 or Xwayland display and access
to /proc/sys/kernel/random/uuid. If the display needs authentication,
pass its cookie on standard input.

```sh
xauth list "$DISPLAY" | awk '$2 == "MIT-MAGIC-COOKIE-1" { print $3; exit }' |
  ./desktop 8787 data/sam.key --cookie
```

For an offline sample, run `./desktop --preview > preview.png`.
Use a second browser tab with the Sam key if X11 is unavailable.

## Deployment and storage

The default listener accepts plain HTTP only on loopback. Run on a
trusted machine. For HTTPS and WSS follow the deployment guide in
the linked source revision. Both Caddyfiles are included. Caddy is
a separate installation.

A stale edit needs review. A disk sync warning means the change is
already visible. Do not resubmit it. Check the filesystem and back up
the data with the writer stopped. This example has fixed accounts,
two teams, 32 cards and 64 comments per team.

## Build record

`release.json` identifies the exact source revisions and target.
`server.json`, `Oil.lock` and `tests.json` come from the server's
checked Oil package. See the licenses included in this directory.
