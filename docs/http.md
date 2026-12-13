# Serve HTTP with Oil

## Freestanding compiler

On Linux, use the [web library guide](../bootstrap/lib/web/) to build the
router and cache with the [0.4 Linux compiler](releases/v0.4.0.md).
Start with the [loopback example](../bootstrap/lib/web/#serve-eight-loopback-clients)
for concurrent HTTP requests or the [notes lookup](../bootstrap/lib/web/examples/lookup.oil)
for a bound SQL query on a local PostgreSQL or MySQL socket.
[Relay](../bootstrap/examples/relay/) serves a browser app and a Crude
desktop client with push updates over WebSockets. The [deployment
guide](../bootstrap/examples/relay/deploy/) covers HTTPS and WSS.

## Reference compiler

From the Oil checkout, build the compiler and start the [example](../examples/http.oil). Linux and Clang are the tested native environment. The application is written in Oil. Its executable includes Oil’s [HTTP implementation](../runtime/http.h) and calls the operating system’s socket API through libc.

```sh
cargo build --release --locked
target/release/oil run examples/http.oil
```

From another terminal, try three requests.

```sh
curl -i http://127.0.0.1:3000/
curl -i http://127.0.0.1:3000/health
curl -i --data-binary 'hello' http://127.0.0.1:3000/echo
```

The root returns `{"message":"Hello from Oil!"}`. The health check returns `ok` and the echo route sends back the body. Unknown routes return 404. Press Ctrl+C to stop the server.

Pass a port with `oil run examples/http.oil -- 8080`. Port 0 asks the OS to choose a free port. The listener prints the URL to stderr once it is ready. To run without the compiler, build once with `oil build examples/http.oil -o server` and run `./server 8080`.

## A minimal application

```oil
fn handle(req: request) -> response {
    http_text(200, "Hello from Oil!")
}

fn main() -> u64[0..=1] needs { network } {
    match http_serve(3000, handle) {
        ok(count) { 0 }
        err(code) { 1 }
    }
}
```

The compiler checks the port, handler and effect declarations. The minimal handler above is pure, so tests can call it without starting a server. One handler runs at a time.

## Handlers with effects

Pass the name of a function taking one `request` and returning a `response`. The function calling `http_serve` must declare `network` and every effect in the handler's `needs` set. A handler may use `args`, `fs`, `stdin`, `stdout` or `native`. The listener owns `network`, so the handler cannot declare it or start another listener. A missing effect produces `E030` at the call. A handler that would consume stdin from inside an active stdin loop produces `E031`.

The [version example](../examples/http-effects.oil) reads a public version label from the command line. It keeps the response policy in a pure function for direct tests. Start it in one terminal.

```sh
target/release/oil run examples/http-effects.oil -- 3000 v2
```

In another terminal, request the current version and check two expected versions.

```sh
curl -i http://127.0.0.1:3000/version
curl -i 'http://127.0.0.1:3000/version?v2'
curl -i 'http://127.0.0.1:3000/version?v1'
```

The first two requests return `200 OK`. The last returns `409 Conflict`. All three return the current label, `v2`. The query is a literal expected label without a key or URL decoding. Use only a public label, since the endpoint returns it to any local client.

Native imports still require an explicit trusted `--host` header when building the executable. If a host returns a byte view, it must remain readable through the return from the callback and the immediate response copy. A pointer into an expired stack frame is invalid. The transport snapshots effectful responses before invoking another handler, so a host can reuse its backing buffer on the next request. Slow handler operations, including blocking reads, delay all clients.

## Request and response operations

| Operation | Behavior |
|---|---|
| `http_method(req)` | Original method bytes, including `HEAD` |
| `http_path(req)` | Path before the first question mark |
| `http_query(req)` | Remaining query bytes without the first question mark |
| `http_body(req)` | Body bytes, possibly empty |
| `http_text(status, body)` | Text response with UTF-8 content type |
| `http_json(status, body)` | JSON response with the exact bytes supplied. Supply valid, already encoded JSON. |
| `http_request(method, target, body)` | In-memory request for testing. No wire parsing or network access. |
| `response_status(reply)`, `response_body(reply)` | Inspect the response before transport framing |

Oil views are immutable. Path and query are raw bytes with no URL decoding. A handler can return a slice of its input. For numeric inputs, use `parse_u64` and handle its error before applying application logic. Status codes must fit `u64[200..=599]`.

```sh
target/release/oil test examples/http.oil --json
target/release/oil test examples/http-effects.oil --json
cargo test --locked --test http
```

The Oil suites test pure routing logic. The Rust suite checks compiler diagnostics, exercises the pure API in Wasm and opens loopback listeners on ephemeral ports. It also tests two clients sharing a native handler that reuses a response buffer.

## Transport limits

This is a development server. It binds only to IPv4 loopback. It accepts origin-form HTTP/1.0 and HTTP/1.1 requests, requires a Host field for HTTP/1.1, and closes each connection after one response. A body needs a single decimal Content-Length. Transfer encodings and Expect are rejected. HEAD responses omit the body. See [HTTP/1.1 message syntax](https://datatracker.ietf.org/doc/html/rfc9112) and [HTTP semantics](https://www.rfc-editor.org/rfc/rfc9110.html) for the broader protocol.

A nonblocking poll loop multiplexes up to 64 clients. Each has an 8 KiB header limit including the request line, a 64 KiB body limit and a roughly ten-second total connection deadline. Slow readers and writers do not block other sockets. There is no TLS, keep-alive, streaming, general asynchronous task scheduler or public network binding.

Pure handlers send borrowed bytes directly, including replies larger than 64 KiB. For an effectful handler, each connection reuses its own request storage for a response snapshot of up to 65,536 bytes. An oversized response body produces `500 Internal Server Error` for that request. The server skips the copy for `HEAD` and bodyless statuses. A `HEAD` response preserves the handler's advertised length even if it exceeds the snapshot limit.

SIGINT or SIGTERM stops the loop, closes outstanding connections and returns `ok(completed_responses)`. Host setup or loop failure returns `err(code)`. See [error codes 7–10](language.md#records-imports-and-results). Malformed requests receive a client error or a disconnect without stopping the listener.
