# Loopback HTTP and WebSocket clients

Use [client.oil](client.oil) from a development Linux x64 or ARM64
checkout. Each call opens one nonblocking TCP stream to 127.0.0.1,
sends an HTTP/1.1 request and closes the stream. The caller waits
synchronously. A single monotonic deadline covers the connection, writes
and reads. The v0.3.0 compilers lack `loopback_try_connect`.
For server push, add the [WebSocket subscription client](#subscribe-to-a-live-service).

## Try a GET

Run from the repository root in Bash with the matching verified seed.
The [loopback cache server](../examples/loopback.oil) selects a free
port and stops after the health request. Expect status 200 and a body
length of 3.

```bash
set -eu
case "$(uname -m)" in
  x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
  aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
esac
work=$(mktemp -d)
parser=(bootstrap/lib/http/{core,request,headers,trailers,framing,chunks,parser}.oil)
server=("${parser[@]}" bootstrap/lib/http/query.oil bootstrap/lib/web/{router,cache}.oil
        bootstrap/lib/http/{response,emit}.oil bootstrap/lib/web/{pool,examples/loopback}.oil)
client=("${parser[@]}" bootstrap/lib/web/client/client.oil "$work/health.oil")
cat > "$work/health.oil" <<'OIL'
fn health() -> result needs { args, native, network, local, clock, stdout } {
    let text = try http_text(0, 5, arg(0));
    let port = try http_number(text, false);
    let reply = try web_get(port, "/health", 2000);
    print(reply.status);
    print(http_size(reply.body));
    ok(0)
}

fn main() -> unit needs { args, native, network, local, clock, stdout } {
    match health() {
        ok(done) {}
        err(code) { let failed = fault("health check failed", code); }
    }
}
OIL
"$oil" check --json --checked "${server[@]}"
"$oil" build --checked "${server[@]}" -o "$work/server"
"$oil" check --json --checked "${client[@]}"
"$oil" build --checked "${client[@]}" -o "$work/client"
"$work/server" 0 1 5000 > "$work/port" &
pid=$!
while [ ! -s "$work/port" ] && kill -0 "$pid" 2>/dev/null; do sleep 0.01; done
"$work/client" "$(cat "$work/port")"
wait "$pid"
```

## Call a service

Include the seven HTTP parser sources above and [client.oil](client.oil).
All four functions return `result<WebReply, u64>` and need
`{ native, network, local, clock }`. A reply contains `status: u64` and
`body: u64`. Use `http_start(reply.body)` and `http_size(reply.body)`
to read the decoded body. HTTP errors such as 401 or 409 are successful
exchanges. Always inspect the status before decoding the body.

| Call | Request |
| --- | --- |
| `web_get(port, path, timeout_ms)` | GET |
| `web_post(port, path, span, timeout_ms)` | POST with `Content-Type: application/json` |
| `web_json(port, path, body, token, timeout_ms)` | GET for `none`, POST for `some(span)`, optional bearer header |
| `web_json_method(port, method, path, body, token, timeout_ms)` | Explicit GET, POST, PUT or DELETE, optional bearer header |

Use a port from 1 through 65535, a `bytes` origin-form path beginning
with a slash (including any query, up to 1024 bytes), and a timeout
from 1 through 60000 milliseconds. The other scalar arguments are `u64`.
The explicit method takes uppercase `bytes`. Pass `none` for GET and
`some(span)` for POST or PUT. DELETE accepts either form. A present
body sends JSON headers and the exact bytes of the supplied `http_span`
without validating JSON. Use `some(0)` for a zero-length JSON body.
A zero token omits authorization.
Otherwise supply an `http_span` containing exactly 32 lowercase hexadecimal
digits. The client writes `Authorization: Bearer` followed by a space
and those digits. Only send tokens to a trusted local service. There is
no TLS, redirect following, or remote hostname support.

Reserve packed bytes [9000000, 9200000) for one client. Keep body and
token inputs outside this range. The returned span is valid until the
next call. Copy any needed bytes before that call. Both request and
response bodies have a 65536-byte limit. The [HTTP parser](../../http/)
accepts a single final response framed by length, chunks or EOF. Allow
up to 32 fields and 8192 metadata bytes, including chunk framing.
Informational replies and protocol switches are unsupported.

An error may be a positive Linux errno, 22 for invalid input, 71 for
malformed or truncated replies, 90 for a response exceeding parser limits,
or 110 for timeout. A failed write may already have taken effect on the
server. The client never automatically resends the request.

## Subscribe to a live service

[socket.oil](socket.oil) supports one subscription to an Oil
[live server](../live/) on Linux loopback. The [Relay build](../../../examples/relay/desktop/build.sh)
shows the source order. The [window loop](../../../examples/relay/desktop/sync.oil)
waits for display and socket input together. An app without a display
can use `local_poll` with input mask 1.

1. Call `web_subscribe(port, path, token, timeout_ms)` with a packed
   span of 32 lowercase hex digits. This opens a fresh stream and checks
   the HTTP/1.1 101 status, Upgrade and Connection values and the
   exact accept digest for this request. It then sends a masked `Bearer <key>` text
   message. Success returns the stream handle. Wait for the first data
   frame to confirm application acceptance.
2. On each readable event, call `web_socket_read(stream)`. It reads up
   to 4096 bytes and stops at the next frame boundary. `ok(0)` means a
   partial frame or handled control message. Any other success is the
   packed span of one complete UTF-8 text frame, valid until the next
   read. Parse or copy it before reading again.
3. On error, call `local_close(stream)`. Close code 1008 maps to
   error 13. The caller owns the silence deadline and any retry policy.
   A failed opening closes its own stream.

Reserve packed bytes `[9200000, 9400000)` in addition to the HTTP
workspace. Keep the key outside both. HTTP requests can run between
reads without overwriting partial frames. The client answers Ping and
Close with a 750 ms write deadline. It uses Linux
`/proc/sys/kernel/random/uuid` for fresh nonce and mask bytes, so
subscription and read both require `fs`. Opening also requires
`network`. Both calls use `native`, `local` and `clock`.

The opening can contain up to 32 fields and 4096 bytes in total.
Field order, field name case and surrounding whitespace can vary.
The response must include a single `Connection: Upgrade`, a single
`Upgrade: websocket` and a single matching `Sec-WebSocket-Accept`.
The client refuses negotiated extensions, subprotocols and body framing.
It reads up to the empty line so a following frame stays in the stream.
Updates use one unfragmented text frame of at most 65536 bytes. Use
HTTP to submit edits. Both transports use loopback. The [Relay proxy
example](../../../examples/relay/deploy/) adds an external TLS hop.

## Verify

From the repository root run `python3 -IB bootstrap/lib/web/client/verify.py`.
The verifier checks the builtin effects and argument type, builds both
targets with `--checked`, and exercises actual socket pairs and HTTP
exchanges on the host. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on
ARM64 to run the other compiler and program and compare both compilers'
output images. Set `OIL_SEED_DIR` to test a pair of staged seeds.
For the native WebSocket client, run the [Relay desktop checks](../../../examples/relay/desktop/#verification).
