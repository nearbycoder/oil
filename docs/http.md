# Serve HTTP with Oil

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

The compiler checks the port, handler and effect declarations. The listener owns the network effect. The named handler is pure, so tests can call it without starting a server. Compute expensive work outside this handler where possible. One handler runs at a time.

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

All views are immutable. Path and query are raw bytes with no URL decoding. A handler can return a slice of its input. The runtime retains that input until the response has been written. For numeric inputs, use `parse_u64` and handle its error before applying application logic. Status codes must fit `u64[200..=599]`.

```sh
target/release/oil test examples/http.oil --json
cargo test --locked --test http
```

The first suite runs the routes directly. The second checks compiler errors, exercises the pure API in Wasm and opens a real loopback listener on an ephemeral port.

## Transport limits

This is a development server. It binds only to IPv4 loopback. It accepts origin-form HTTP/1.0 and HTTP/1.1 requests, requires a Host field for HTTP/1.1, and closes each connection after one response. A body needs a single decimal Content-Length. Transfer encodings and Expect are rejected. HEAD responses omit the body. See [HTTP/1.1 message syntax](https://datatracker.ietf.org/doc/html/rfc9112) and [HTTP semantics](https://www.rfc-editor.org/rfc/rfc9110.html) for the broader protocol.

A nonblocking poll loop multiplexes up to 64 clients. Each has an 8 KiB header limit including the request line, a 64 KiB body limit and a roughly ten-second total connection deadline. Slow readers and writers do not block other sockets. There is no TLS, keep-alive, streaming, general asynchronous task scheduler or public network binding.

SIGINT or SIGTERM stops the loop, closes outstanding connections and returns `ok(completed_responses)`. Host setup or loop failure returns `err(code)`. See [error codes 7–10](language.md#records-imports-and-results). Malformed requests receive a client error or a disconnect without stopping the listener.
