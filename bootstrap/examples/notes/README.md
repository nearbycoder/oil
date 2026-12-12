# Persistent Notes in freestanding Oil

This example serves binary notes over HTTP/1.1 at `127.0.0.1`. The
[listener](main.oil), [routes](server.oil), [storage](storage.oil) and
[HTTP library](../../lib/http/README.md) are Oil source. The generated
Linux executable needs no C host, interpreter or external libraries.

## Build and launch

Run these Bash commands from the repository root on Linux x64 or ARM64.
Use a private, writable data directory under the control of one server.
The example saves each note as a separate file in its working directory.

```bash
cd bootstrap/examples/notes
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
build=$(mktemp -d)
data=$(mktemp -d "$HOME/oil-notes.XXXXXX")
lib=(../../lib/http/{core,request,headers,trailers,framing,chunks,parser,response,emit,local}.oil)
"$oil" build "${lib[@]}" storage.oil server.oil main.oil -o "$build/notes"
printf 'Data directory %s\n' "$data"
(cd "$data" && exec "$build/notes")
```

The first line from the executable reports the bound port. The default
is 3000. Supply a decimal port argument to choose another port, or use
`0` for an available port chosen by Linux. Stop with Ctrl+C. Relaunch
from the same data directory to reopen existing notes.

```bash
(cd "$data" && exec "$build/notes" 0)
```

## Try the API

From a second terminal, use the port printed by the server. These
examples use curl as an optional client.

```bash
url=http://127.0.0.1:3000/notes/101
curl --noproxy '*' -i --data-binary 'first draft' "$url"
curl --noproxy '*' -i "$url"
curl --noproxy '*' -I "$url"
curl --noproxy '*' -i -X PUT --data-binary 'revised draft' "$url"
curl --noproxy '*' -i -X DELETE "$url"
```

Each URL is `/notes/<id>`. The ID must consist of decimal digits,
without a leading zero, in the range 1–18446744073709551615. The path
is matched literally. Query parameters are ignored. Bodies can contain
any bytes, including zeroes. Successful reads and writes return
`application/octet-stream`.

| Method | Success | Other outcomes |
| --- | --- | --- |
| POST | 201 and the new note | 409 if the ID exists, 400 for an empty new note |
| GET | 200 and the saved note | 404 if absent |
| HEAD | GET metadata with no response body | 404 if absent, also without a body |
| PUT | 200 and the replacement | 404 if absent, 400 for an empty replacement |
| DELETE | 204 with no body | 404 if absent |

Malformed IDs return 404. Other methods on existing notes return 405
and an `Allow` header. Filesystem failures can return 500. A reported
success means the operation completed. A lost connection after a write
can leave the client uncertain about the result.

## Limits

* One connection is served at a time, with one request per connection.
  The server closes the connection after the response. Each input wait
  has a five-second timeout. A slow client can delay other clients.
* Requests accept fixed-length and chunked bodies up to 65,536 decoded
  bytes. Excess content returns 413. Metadata including chunk framing
  is limited to 16 KiB and 64 total fields and trailers. Exceeding those
  limits returns 431. Invalid framing returns 400. Unsupported protocol
  features can return 501.
* There is no authentication, encryption or access control between
  local clients. Any process able to connect to this port can change
  notes. Use disposable data in a private local environment.
* Storage has no fixed record count. Capacity depends on the filesystem.
  Every file is named from its validated numeric ID. See the
  [storage contract](storage/README.md) for directory ownership,
  replacement and restart behavior. Power-loss recovery is outside
  the example's scope.

## Verify

Run `bootstrap/examples/notes/verify.sh` from the repository root. The
Python tests launch executables on loopback in private temporary
directories. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to
include both architectures. The verifier checks byte-identical cross
builds, CRUD and HEAD responses, binary and chunked bodies, rejected
framing, explicit ports, 110 numbered records plus the maximum ID, and
reopening data after restarts. With both targets available it also
reopens the same files across architectures in both directions.

Run `python3 -B bootstrap/examples/notes/storage/verify.py` separately for
lower-level filesystem tests.
