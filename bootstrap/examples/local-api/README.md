# Loopback scoreboard in freestanding Oil

A single Linux process keeps a [typed score](score.oil) in memory across
TCP connections. The [server](main.oil) uses the checked [HTTP](../../lib/http/)
and [JSON](../../lib/json/) libraries. The executable needs no runtime files,
interpreter or external libraries.

## Run a four-request game

Use Bash on Linux x64 or ARM64 from the repository root. The server asks
Linux for a free port on `127.0.0.1` and prints the port on stdout. The
example reads that line and uses curl as a client.

```bash
cd bootstrap/examples/local-api
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
build=$(mktemp -d)
http=(../../lib/http/{core,request,headers,trailers,framing,chunks,parser,response,emit,local}.oil)
json=(../../lib/json/{strings,parse,navigation,values,quote,builder}.oil)
"$oil" build ../../lib/{ascii,parse}.oil "${http[@]}" "${json[@]}" score.oil main.oil -o "$build/local-api"

coproc API { exec "$build/local-api" 4; }
pid=$API_PID
read -r port <&"${API[0]}"
url="http://127.0.0.1:$port/score"
client=(curl -q --noproxy '*' -sS -w '  HTTP %{http_code}\n')
"${client[@]}" "$url"
"${client[@]}" -H 'Content-Type: application/json' -d '{"home":1,"away":0,"revision":0}' "$url"
"${client[@]}" -H 'Content-Type: application/json' -d '{"home":0,"away":1,"revision":0}' "$url"
"${client[@]}" "$url"
wait "$pid"
```

The second writer still has revision zero. The server returns the current
score so that writer can review the change before retrying.

```text
{"home":0,"away":0,"revision":0}  HTTP 200
{"home":1,"away":0,"revision":1}  HTTP 200
{"home":1,"away":0,"revision":1}  HTTP 409
{"home":1,"away":0,"revision":1}  HTTP 200
```

## Request contract

* Use HTTP/1.1 with one Host field and the exact target `/score`.
  Other targets, including queries, return 404. Other methods return
  405 with `Allow: GET, HEAD, POST`.
* GET returns the current score. HEAD returns the same headers without
  a body. Both require an empty request and reject chunked framing.
* POST requires one `Content-Type: application/json` with that exact
  value and one decimal Content-Length. The HTTP parser checks the length
  and waits for the entire body. Missing, malformed, repeated or conflicting
  lengths, premature EOF and chunked POSTs return 400.
* Supply exactly `home`, `away` and `revision` in any order. Each value must
  be a JSON number representing an exact integer from 0 through 255.
  The JSON parser allows one container level and seven tokens. Invalid
  JSON, extra members and duplicate decoded names return 400.
* An accepted POST replaces both scores, increments the revision once
  and returns the new state. A mismatched revision returns 409 with the
  current state. Rejected requests leave the score unchanged. A client
  that loses the reply can GET the latest score on another connection.

## Limits and shutdown

The optional argument sets a budget of 1–255 connections (up to three
decimal digits, default 64). Each accepted connection counts, including
empty and malformed ones. The server handles clients sequentially, sends
at most one response per connection with `Connection: close`, and ignores
pipelined requests. After the last connection it closes the listener and
exits. Restarting resets all three fields to zero.

The parser caps metadata at 2,048 bytes and 16 fields (431), and the body
at 256 bytes (413). Unsupported HTTP features such as Expect return 501.
Responses fit in 512 bytes including headers. The server waits up to five
seconds for each input read. A timeout closes the stream without a reply.
Accept blocks until a client connects, and slow clients can delay others.
Use disposable state on a trusted machine. Any local process can connect,
and the example provides no authentication or encryption.

## Verify

Run `python3 -B bootstrap/examples/local-api/verify.py` from the repository
root. The verifier builds both targets and runs the native server. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the emulator path to
also run the other seed and server and compare executable bytes per target.
Tests use only IPv4 loopback. They check split reads, input timeouts,
malformed requests, size boundaries, unchanged state after rejection,
all 255 revisions, response lengths, EOF and normal process exit.
