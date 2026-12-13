# Loopback HTTP client

Use [client.oil](client.oil) from a development Linux x64 or ARM64
checkout. Each call opens one nonblocking TCP stream to 127.0.0.1,
sends an HTTP/1.1 request and closes the stream. The caller waits
synchronously. A single monotonic deadline covers the connection, writes
and reads. The v0.3.0 compilers lack `loopback_try_connect`.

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
All three functions return `result<WebReply, u64>` and need
`{ native, network, local, clock }`. A reply contains `status: u64` and
`body: u64`. Use `http_start(reply.body)` and `http_size(reply.body)`
to read the decoded body. HTTP errors such as 401 or 409 are successful
exchanges. Always inspect the status before decoding the body.

| Call | Request |
| --- | --- |
| `web_get(port, path, timeout_ms)` | GET |
| `web_post(port, path, span, timeout_ms)` | POST with `Content-Type: application/json` |
| `web_json(port, path, body, token, timeout_ms)` | GET for `none`, POST for `some(span)`, optional bearer header |

Use a port from 1 through 65535, a `bytes` origin-form path beginning
with a slash (including any query, up to 1024 bytes), and a timeout
from 1 through 60000 milliseconds. The other scalar arguments are `u64`.
For a POST supply an `http_span` containing the serialized request.
The client transmits the exact bytes without validating JSON. Use
`some(0)` for a POST with no body bytes. A zero token omits authorization.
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
or 110 for timeout. A failed POST may already have taken effect on the
server. The client never automatically resends the request.

## Verify

From the repository root run `python3 -IB bootstrap/lib/web/client/verify.py`.
The verifier checks the builtin effects and argument type, builds both
targets with `--checked`, and exercises actual socket pairs and HTTP
exchanges on the host. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on
ARM64 to run the other compiler and program and compare both compilers'
output images. Set `OIL_SEED_DIR` to test a pair of staged seeds.
