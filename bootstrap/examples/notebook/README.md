# A typed notebook service in Oil

Post a note, read it back, edit it using its revision and remove it.
The server uses [generated codecs and routes](../../tools/oapi/), an
[eight-client poll loop](../../lib/web/#serve-eight-loopback-clients)
and an [embedded Oil store](../../lib/store/). The client uses the same
[records](models.oil) and [route table](routes.json). Both applications
run directly on Linux x64 or ARM64.

## Run both ends

Start at the repository root on Linux with Bash, Python 3 and the
checkout seed. Use a new private working directory for the server.

```bash
set -eu
work=$(mktemp -d /tmp/oil-notes.XXXXXXXX)
app=$work/build
bootstrap/examples/notebook/build.sh "$app"
mkdir "$work/data"
coproc BOOK { cd "$work/data" && exec "$app/notebook" unix "$work/book.sock" 5; }
pid=$BOOK_PID
read -r ready <&"${BOOK[0]}"
test "$ready" = ready
"$app/client" "$work/book.sock"
wait "$pid"
```

The [client](client.oil) checks health, creates a note, looks it up,
marks it done, deletes it and prints `Try Oil`. Look in `$app/api` for
the generated Oil and OpenAPI 3.1 document. [build.sh](build.sh) also
writes a locked, two-package project under `$app/project`. Use
[odriver](../../tools/odriver/) to run its tests independently with
`odriver test "$app/project" --checked`. The server stores data in
the current directory, regardless of where the executable lives.

## Send JSON over loopback

In the same shell, run this example with a fresh data directory. The
server prints its chosen port and exits after the third connection.

```bash
mkdir "$work/loopback"
coproc LOCAL { cd "$work/loopback" && exec "$app/notebook" tcp 0 3; }
pid=$LOCAL_PID
read -r port <&"${LOCAL[0]}"
base="http://127.0.0.1:$port"
curl --noproxy '*' -sS --json '{"id":1,"title":"Read Oil","done":false}' "$base/notes"
curl --noproxy '*' -sS --json '{"id":1,"title":"Read Oil","done":true,"revision":1}' "$base/notes"
curl --noproxy '*' -sS --json '{"id":1,"revision":1}' -w ' HTTP %{http_code}\n' "$base/remove"
wait "$pid"
```

The first two calls return revisions 1 and 2. The stale deletion gets
HTTP 409. Repeat the last command with the current revision on a new
server in the same directory to delete the note.

| Method and path | Request and result |
| --- | --- |
| GET /health | Returns `{"ok":true}`. HEAD sends only the headers. |
| POST /notes | Send a positive integer ID, a title of 1–512 UTF-8 bytes and a boolean `done`. Omit `revision` or use null only for creation. Supply the current revision for updates. |
| POST /lookup | Send an ID to get the saved note including its revision. |
| POST /remove | Send an ID and its current revision to get the deleted note. |

Use clients that preserve unsigned 64-bit numbers. Requests use JSON
bodies up to 4096 bytes. Incorrect fields return 400, missing notes 404,
unsupported methods 405 and stale updates 409. Each committed save
advances one counter shared by the whole book. The counter and note
commit together. An ID recreated after deletion gets a fresh revision.
The [handler](service.oil) checks the old version before changing storage.

## Boundaries and verification

The syntax is `notebook tcp PORT CONNECTIONS` or
`notebook unix PATH CONNECTIONS`. A zero count runs indefinitely. Use
a fresh private socket path. Only run with trusted local clients. Loopback
is visible to other local processes and there is no authentication or TLS.
Each connection has five seconds for one request and reply. The server
handles commits synchronously. A slow disk can stall all eight peers.

The [store](../../lib/store/#writer-exclusion) holds an advisory lock on
the working directory. Reserve `notes.oilkv`, `.oil.init` and `.oil.tmp`
for it. Of 128 rows, one holds the sequence. A full store returns 503
on insertion. There is no power-loss guarantee. Decoded text uses an
8 MiB process-lifetime arena.
Restart the service if that space runs out. Keep backups.

Run `python3 -IB bootstrap/examples/notebook/verify.py`. It checks the
generated client and independently sends HTTP requests including two
competing writers, an incomplete connection and a corrupt file on restart.
Both Linux targets build with `--checked`. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to execute the cross-built server.
