# Typed HTTP contracts for Linux Oil

[`oapi`](oapi) reads [Oil records](examples/models.oil) and a
[route manifest](examples/routes.json). It writes JSON codecs, a method
and path table, a typed HTTP client and an OpenAPI 3.1 document. The
generator uses Python 3.8+ and its standard library. The generated programs
run as freestanding Linux executables using Oil's [JSON](../../lib/json/),
[HTTP](../../lib/http/) and [routing](../../lib/web/) libraries.

## Send a reading

Run from the repository root in Bash with a Linux v0.3.0 seed. The sample
[server](examples/server.oil) handles two HTTP/1.1 connections over a private
Unix socket. The [client](examples/client.oil) posts a reading, fetches it
and prints `reading verified`. It checks that zero and false both survived.

```bash
set -euo pipefail
case "$(uname -m)" in
    x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
    aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
    *) exit 1 ;;
esac
work=$(mktemp -d /tmp/oil-readings.XXXXXXXX)
tool=bootstrap/tools/oapi
demo=$tool/examples
api=$work/api
"$tool/oapi" "$demo/models.oil" "$demo/routes.json" -o "$api"
common=(bootstrap/lib/http/{core,request,headers,trailers,framing,chunks,parser,local}.oil
        bootstrap/lib/json/{strings,parse,navigation,values,quote,builder}.oil
        "$demo/models.oil" "$api/codec.oil")
server=("${common[@]}" bootstrap/lib/http/{response,emit}.oil
        bootstrap/lib/web/router.oil "$api/server.oil" "$demo/server.oil")
client=("${common[@]}" "$api/client.oil" "$demo/client.oil")
"$oil" check --json --all --checked "${server[@]}"
"$oil" build --checked "${server[@]}" -o "$work/server"
"$oil" check --json --all --checked "${client[@]}"
"$oil" build --checked "${client[@]}" -o "$work/client"
coproc READINGS { exec "$work/server" "$work/readings.sock" 2; }
pid=$READINGS_PID
read -r line <&"${READINGS[0]}"
test "$line" = ready
"$work/client" "$work/readings.sock"
wait "$pid"
cat "$api/openapi.json"
```

The output directory must be new. Generation is deterministic. Compile
the generated files with the same model file that produced them. Rebuild
both sides when a contract changes. The compiler checks the emitted Oil,
including names, effects, layouts and numeric bounds.

## Declare a model once

```oil
record Reading<T>(source: T, total: u64, valid: bool, retry: option<u64>, cached: option<bool>);
record Receipt(total: u64, message: option<bytes>);
```

Use a dedicated file with 1–32 declarations, optional `//` comments and
ASCII names of at most 48 characters. Each record has 1–7 words because
it must fit in a result arm. An option costs two words. A single type
parameter specializes to `bytes`. For required text, declare `source: T`
and use `Reading<bytes>` in Oil. The native seed rejects a bare `bytes`
field. Route names refer to the unspecialized declaration, e.g. `Reading`.

| Oil field | JSON |
| --- | --- |
| `bool` | Required boolean |
| `u8`, `u16`, `u32`, `u64` | Exact unsigned integer in the declared range, including the full 64-bit maximum |
| `u16[1..=100]` and other unsigned intervals with decimal endpoints | Required integer with inclusive bounds checked on input and published in OpenAPI |
| `T` | Required UTF-8 string without NUL, at most 4096 bytes after decoding |
| `option<u64>`, `option<bool>`, `option<bytes>`, `option<T>` | Missing or null becomes `none`. The encoder writes null for `none`. Zero, false and empty text remain present. |

Objects are closed. The decoder rejects duplicate names including escaped
equivalents, additional fields, wrong types, missing required fields, invalid
UTF-8, and trailing input. Decimal and exponent forms must represent an
exact in-range integer. Clients need a number representation that preserves
the values they exchange. The OpenAPI string schema includes
`x-max-utf8-bytes` because a character count alone cannot express the byte
limit. Arrays, nested records, enums, signed numbers and general Oil
expressions in field types are outside this generator.

## Map operations to HTTP

```json
{
  "title": "Readings",
  "version": "1.0.0",
  "routes": [
    {"name": "submit", "method": "POST", "path": "/readings", "request": "Reading", "response": "Receipt", "status": 201},
    {"name": "latest", "method": "GET", "path": "/readings", "response": "Reading"}
  ]
}
```

Declare 1–32 unique method and path pairs. POST, PUT and PATCH require a
request model. GET and DELETE omit it. Every success has a JSON response
model and status 200 (default) or 201. Use a lowercase Oil operation name
and a literal path starting with `/` containing only letters, digits,
`/`, `_`, `.`, `~` or `-` (1024 bytes maximum). Parameterized routes,
query schemas and custom error schemas are outside this subset.

- **codec.oil** defines `api_decode_Reading(body)` returning
  `result<Reading<bytes>, u64>` and `api_encode_Reading(reading)` returning
  `result` with an HTTP packed span. Every model has both functions.
  Pass a span from `http_body`. Codecs need `native`. For codecs alone
  include HTTP core, the six JSON files above, the models and the codec.
- **server.oil** defines `api_routes(req)` returning `result<WebRoute, u64>`.
  IDs start at one in manifest order. Use `web_status` when the ID is zero.
  GET also matches HEAD. The application owns HTTP framing, media type
  policy, status selection, HEAD suppression, business logic and storage.
  The example expects well-framed local requests and validates the JSON
  body regardless of media type.
- **client.oil** defines `api_submit(path, reading)` returning
  `result<Receipt, u64>` and `api_latest(path)` returning
  `result<Reading<bytes>, u64>`. Each opens and closes a Unix stream.
  `api_stream_submit(stream, reading)` and `api_stream_latest(stream)`
  use an already-open blocking stream, which the caller must close. All
  four need `native, local`. They send `Connection: close`, expect a single
  final reply, check the declared status, then decode the response body.
  An unexpected status returns `2000 + status`. Local I/O, framing and
  encoding errors propagate from the respective libraries. No automatic
  retries occur. A failed reply can follow a committed write.
- **openapi.json** contains the operation IDs, request bodies, success and
  validation responses, and shared component schemas. Serve or distribute
  this file separately as appropriate for the application.

## Return a validation error

On a failed decode call `api_problem(code)` immediately to obtain a JSON
body span. For example a missing `total` gives
`{"field":"total","error":"required"}`. Use status 400 for the following
input errors. The decoder reports one issue. A document-level error uses
`$` as the field. An unknown key over 4096 bytes also uses `$`.

| Code | Reason |
| --- | --- |
| 1000–1002 | Invalid JSON, document limit, or root other than an object |
| 1003–1005 | Required field missing, duplicate field, or unknown field |
| 1006–1008 | Expected a boolean, unsigned integer, or string |
| 1009–1011 | String too long, embedded NUL, or integer outside the declared range |

Code 1500 means the process cannot allocate the decoded strings. The
example sends 503. Code 22 indicates an invalid or overlapping input span,
a caller error. Only call `api_problem` for validation or arena errors.

Reserve packed workspace bytes `[2000000, 2200000)` exclusively for these
generated files. The codec accepts and emits at most 32768 JSON bytes per
document and parses up to 64 tokens with depth 8. A later encode or
`api_problem` replaces the output span. A later decode replaces the saved
error field. A record owns its decoded strings. Successful decoding spends
one byte plus the UTF-8 length per present string from the non-reclaimable
8 MiB Oil string arena. All fields are checked before allocating any text.
Budget the process lifetime accordingly. Run operations sequentially.

The client accepts up to 32 header fields, 4096 metadata bytes and 32768
body bytes. The v0.3.0 Linux runtime can initiate Unix connections and
listen on loopback TCP. It has no outbound TCP connector. Use controlled
local peers. The example has no authentication, TLS, concurrency or total
request deadline. Socket writes can block.

## Verify

Run `bootstrap/tools/oapi/verify.sh` at the repository root. It checks
determinism and schema references, rejects invalid contracts, and builds
both Linux targets with `--checked`. On the host it runs the generated
server and client, sends malformed and boundary requests independently,
and checks client cleanup and chunked replies against an independent
peer. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run both
architectures and compare executable bytes across compilers.
