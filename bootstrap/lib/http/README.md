# HTTP/1.1 over packed bytes in freestanding Oil

See [HTTP routing and the embedded cache](../web/) for a service with path parameters and method dispatch.

The request and response parsers and response writer run on the
[Linux Oil seeds](../../README.md).
They use caller-owned workspace storage. Socket I/O is a separate adapter.
The [sample server](examples/server.oil) accepts one connection through a
private Unix-domain socket. The [Notes example](../../examples/notes/README.md)
uses the same library with a loopback listener and persistent files.

## Run the sample

Run this Bash script from the repository root on Linux. The input and output
on the socket are binary. The executable prints `ready` once on stdout.

```bash
cd bootstrap/lib/http
case "$(uname -m)" in
    x86_64) oil=../../seeds/oil-linux-x64 ;;
    aarch64) oil=../../seeds/oil-linux-arm64 ;;
esac
d=$(mktemp -d /tmp/oil-http.XXXXXXXX)
request=(core.oil request.oil headers.oil trailers.oil framing.oil chunks.oil parser.oil)
reply=(response.oil emit.oil chunk_writer.oil)
"$oil" build "${request[@]}" query.oil "${reply[@]}" local.oil examples/server.oil -o "$d/server"
"$d/server" "$d/socket" &
pid=$!
for i in {1..100}; do
    if test -S "$d/socket"; then break; fi
    sleep 0.01
done
curl --noproxy '*' --unix-socket "$d/socket" -H 'Connection: close' http://local/health
wait "$pid"
```

The optional curl client prints `ok`. Keep the socket in a private directory
owned exclusively by the application. The server waits up to ten seconds
for a client. It handles at most 16 requests, in order, and closes the
stream and listener. Start it again for a new client.

| Request | Reply |
| --- | --- |
| `GET /health` | Plain text `ok` and a newline |
| `GET /name?value=oil%20test` | Form-decoded bytes from the unique `value` argument |
| `POST /echo` | The original body bytes, up to 1 MiB |
| `GET /chunks` | Two chunks containing `hello` and a newline |

The GET routes also accept HEAD. The sample caps metadata at 16 KiB and
fields at 64. It serves one client at a time and has no authentication,
TLS, routing framework or global request deadline. A stalled writer can
block. Use it with a controlled local peer.

## API and workspace

Include modules in the order shown in the build command. All calls use
`u64` numbers unless specified. Conditions use `bool`, literal names and
text use `bytes`, and fallible operations return `result` with `ok(n)`
or `err(code)`. Reading or modifying the workspace needs `native`.
Socket calls additionally need `local`.

[core.oil](core.oil) provides checked binary spans. `http_span(start, n)`
returns a descriptor for a **packed byte offset** and length.
`http_start(span)` and `http_size(span)` recover the numbers.
`http_slice(span, offset, size)` returns a checked subspan and
`http_at(span, i)` returns one byte. `http_is(span, text)` compares
against a literal of at most 4096 bytes. `http_text(start, capacity, text)`
copies a literal of at most 4096 bytes and returns its span. Use packed
spans directly for large or binary values.

A request or response handle is the **cell index** of its first reserved
cell. One cell covers eight packed bytes. Allocate the entire region
returned by the space functions and keep it disjoint from input, output
and scratch buffers. Handles and spans are numbers. The caller owns their
lifetime and must keep live allocations intact and exclusive. Reinitializing
a handle invalidates prior spans into that storage. Treat helpers outside
the documented interface as internal.

### Parsing requests

1. `http_request_space(fields, metadata, body)` returns the required cells.
   Reserve 1–256 fields, a positive metadata byte budget and a decoded
   body byte budget. `http_request_init(req, fields, metadata, body)`
   initializes that region and returns its cell count. The layout uses
   32 header cells, two cells per field, then metadata and body storage.
2. `http_feed(req, start, n, final)` accepts any packed input span outside
   the allocation, including an empty span. It returns the consumed count.
   It stops at the first complete message and leaves a pipelined suffix to
   the caller. A final incomplete message returns error 15.
3. If `http_ready(req)` is true, `http_method(req)`, `http_target(req)`,
   `http_path(req)`, `http_query(req)` and `http_body(req)` return packed
   spans. The query excludes the first question mark. The body contains
   decoded bytes. `http_chunked(req)` and `http_keep_alive(req)` report
   framing and connection policy. `http_is_head(req)` is also available
   after the request line has parsed, including on later failures.
4. `http_fields(req)` counts ordinary fields. `http_name_at(req, i)` and
   `http_value_at(req, i)` return spans in wire order, starting at zero.
   `http_header(req, name)` and `http_trailer(req, name)` look up a unique
   case-insensitive name in their respective sections. Values retain
   interior whitespace.
5. `http_offset(req)` counts accepted wire bytes. It identifies where
   the parser detected the error. Whole-line checks can fail at the
   terminating LF, and framing checks run at the end of the headers.
   Parse failures persist. Call `http_reset(req)` to reuse the same
   limits before the next message.

[query.oil](query.oil) adds `http_decode(span, dest, capacity, form)`
and `http_query_value(req, name, dest, capacity, form)`. Results are
spans in the supplied destination. Split parameters at raw ampersands
and the first equals sign, then decode percent escapes. With `form`
enabled, an unescaped plus becomes a space. Missing and duplicate names
return distinct errors. Lookup names use 1–256 bytes. Binary values may
contain NUL.

### Parsing responses

The same seven modules in the `request` array also read HTTP/1.1 responses.
Use a separate reader allocation if the original request or the response
writer is still live. [The round-trip test](tests/roundtrip.oil) reads a
partial GET, a HEAD reply and a chunked reply from the writer's wire spans.

1. Reserve `http_reply_space(fields, metadata, body)` cells. Initialize with
   `http_reply_init(reader, fields, metadata, body, head)`. Set `head` to
   true only for a reply to HEAD. The limits and layout match the request
   parser. No Host field is required.
2. Call `http_feed(reader, start, n, final)` for each packed input span.
   Advance by the returned count. Set `final` only at stream EOF. An empty
   final span works too. If `http_ready(reader)` is false, read more data.
3. On completion, `http_reply_status(reader)` returns the numeric status
   and `http_reply_reason(reader)` returns a packed span of the reason
   phrase, possibly empty. Use the status for decisions. The phrase is
   untrusted text. Use the same field, trailer, body, offset and
   connection accessors as for requests.
4. Each call stops at the first complete message, including an informational
   1xx. After an interim message, call `http_reset(reader)` and feed the
   unconsumed suffix to read the next message. Bound the number of interim
   messages in the caller and require a final status of 200 or above.
   Reset preserves the limits and HEAD setting. To switch that setting
   for a new request, call `http_reply_init` again.

The status line requires `HTTP/1.1`, a space, three digits in 100–599,
another space and an optional reason phrase. Protocol switches (101),
CONNECT tunnels and HTTP/1.0 are outside the subset. Only use the reader
for replies to non-CONNECT methods.

* Informational and 204 replies end at the header terminator and cannot
  specify Content-Length or Transfer-Encoding. HEAD and 304 also stop
  there, even with an advertised length larger than the body budget or
  an advertised chunked transfer coding. `http_chunked` reports the
  advertised coding. A 205 requires zero content.
* Other responses use Content-Length or chunked framing when present.
  Without either field, all bytes through EOF belong to the body.
  `http_keep_alive` is false for this case. A close-delimited body may
  fill the entire body budget and still requires an EOF signal. Treat
  a read error as a transport failure. EOF alone cannot distinguish
  a truncated close-delimited body from a complete one.

### Parsing choices

* The line and field grammar follows a subset of
  [RFC 9112 sections 2–5](https://www.rfc-editor.org/rfc/rfc9112.html#section-2).
  Require CRLF, single spaces in the request line, an HTTP/1.1 version,
  token methods of at most 32 bytes, and field names of at most 256 bytes.
  Accept origin-form targets and the OPTIONS asterisk. Raw paths retain
  percent escapes. Invalid escapes, fragments, folded fields and control
  bytes in values other than horizontal tab are rejected.
* Require one Host containing an ASCII hostname or dotted numeric name,
  with optional decimal port up to 65535. IPv6 literals and proxy forms
  are outside the subset. Connection accepts `close` and `keep-alive`
  tokens. Close takes precedence. Expect and Upgrade are unsupported.
* For [message framing](https://www.rfc-editor.org/rfc/rfc9112.html#section-6),
  accept one decimal Content-Length or a single chunked transfer coding,
  or neither for an empty request body. Reject duplicates even if equal,
  comma-joined lengths and combinations of length with transfer coding.
  Parsed numbers must fit an unsigned 63-bit result.
* For [chunked bodies](https://www.rfc-editor.org/rfc/rfc9112.html#section-7.1),
  validate hexadecimal sizes and token or quoted extensions. Ignore
  extension meanings. Charge every non-payload byte to metadata, including
  chunk sizes, delimiters and trailers. Trailers must be declared in a
  single Trailer field of at most 2048 bytes. Only `X-` extension names,
  Digest and Content-Digest are accepted. Digest values are opaque and
  unverified. Initial headers and trailers share the field budget.

### Writing responses

[response.oil](response.oil) and [emit.oil](emit.oil) require core only.
`http_response_space(capacity)` returns the cells for eight header cells
plus a packed buffer for the entire wire response.
`http_response_init(out, status, closing, head, capacity)` writes the
status line and optional close header. Supported statuses are 200, 201,
204, 206, 304, 400, 404, 405, 406, 409, 412, 413, 416, 431, 500, 501 and 503.

* `http_header_text(out, name, text)`, `http_header_span(out, name, span)`
  and `http_header_number(out, name, n)` append validated fields and
  return emitted sizes. Names are tokens up to 256 bytes. Text and span
  values are limited to 4096 bytes. The writer reserves framing and
  connection fields and rejects duplicate Content-Type.
* `http_finish(out, body)` derives Content-Length and returns the wire
  span. A HEAD reply uses the corresponding payload length without
  emitting the bytes. A 204 or 304 response requires an empty body and omits
  the length. Use `http_span(0, 0)` for an empty span.
* With [chunk_writer.oil](chunk_writer.oil), call `http_chunks_begin(out)`,
  then `http_chunk(out, data)` for each nonempty span, followed by
  `http_chunks_end(out)`. The writer reserves the terminator before
  accepting a chunk. This variant excludes HEAD, 204 and 304. It buffers
  the complete response.
* `http_response(out)` returns the completed wire span. Validation
  and capacity failures leave the attempted append uncommitted.

### HTTP dates

Add [date.oil](date.oil) after core. `http_format_date(seconds, dest, capacity)`
writes 29 packed bytes of IMF-fixdate in GMT and returns their span.
Pass the span to `http_header_span(out, "Last-Modified", span)` or use it
for Date. The caller supplies Unix seconds and owns the destination. A
failure leaves the destination unchanged. `http_parse_date(span)` returns
Unix seconds and checks the calendar, weekday and exact wire syntax.

Both operations cover 1970 through 9999 (0–253402300799 inclusive).
Obsolete date formats, leap seconds, local time and fractional seconds
are outside this subset. A server using these functions for conditional
requests should ignore unsupported date values.

### Entity tags

Add [etag.oil](etag.oil) after core, request and headers.
`http_valid_etag(span)` recognizes one wire entity tag, including its
quotes and optional uppercase `W/`. `http_match_etags(field, current, strong)`
takes two packed spans. Use a complete If-Match value and `true` for a
strong comparison, or If-None-Match and `false` for a weak comparison.
For example `W/"v1", "v2"` matches `"v1"` only in weak mode. A field of
`*` tests existence. An empty current span denotes an absent representation.
Use `""` (two quotes) for a present representation with an empty opaque tag.

The matcher returns 1 for a match or 0 otherwise. It validates the entire
list, even after a match, and skips empty comma-separated members. Commas
and backslashes inside quotes are literal. The matcher uses no scratch
storage. The request's metadata budget bounds header inputs.

### Conditional requests

Add [conditions.oil](conditions.oil) after the request parser, date and
etag modules. Call `http_preconditions(req, current, modified)` after
authorization and resource selection, before modifying state or applying
ranges. Supply the current entity tag span and last modification time in
Unix seconds. For an absent representation pass an empty span and zero.

* A result of 200 means continue with the method. The final status can
  still depend on the operation, such as a 201 when creating a resource.
* A result of 304 or 412 means stop and use that status. Include the
  applicable cache metadata on a 304. An error also stops the operation.
* If-Match takes precedence over If-Unmodified-Since. Next, If-None-Match
  takes precedence over If-Modified-Since. Only GET and HEAD consult
  If-Modified-Since or return 304. Malformed or repeated dates are ignored.
  Use a single field line per tag list. Duplicates return error 13.

### Single byte ranges

Add [ranges.oil](ranges.oil) after core, request and headers. For a GET
that would otherwise return 200, `http_byte_range(field, body)` returns a
subspan of the selected body. It takes a trimmed Range field span, accepts
one closed, open-ended or suffix range and clamps the last byte to the
available content. For example `bytes=2-4` selects three bytes. Large
decimal positions are validated without integer wraparound. A malformed
or unsupported field (including multiple ranges) returns 23. Ignore it
and send the full representation. A valid range without any selected bytes
returns 24. No scratch storage is needed.

Add [range_writer.oil](range_writer.oil) after response and emit.
`http_content_range(out, body, part)` appends a Content-Range field. Use
the returned subspan for `part` and for `http_finish` on a 206 response.
Use an empty span for both arguments on a 416 response while still
supplying the original body for the complete length. The caller checks
request preconditions and If-Range before choosing a status.

### Preparing a GET or HEAD response

[examples/partial_get.oil](examples/partial_get.oil) prepares a response
for a conditional range request without opening a socket. From this
directory, use the seed and temporary directory from the first example.

```bash
"$oil" build "${request[@]}" date.oil etag.oil conditions.oil ranges.oil \
    response.oil emit.oil range_writer.oil retrieval.oil \
    examples/partial_get.oil -o "$d/get"
"$d/get"
```

[retrieval.oil](retrieval.oil) combines the modules above. For an
authorized GET or HEAD of an existing representation, call
`http_retrieval_begin(req, out, capacity, closing, body, tag, modified, strong_date)`.
Supply a complete packed body, entity tag of up to 4096 bytes and modification
time in Unix seconds. Reserve a separate response allocation. No other
scratch space is required. A true `closing` forces connection close.
The helper also honors a close request from the client.

On success `http_response_status(out)` returns 200, 206, 304, 412 or 416.
ETag, Last-Modified, Accept-Ranges and applicable Content-Range fields are
already set. Add application fields such as Content-Type, Cache-Control
or `http_header_date(out, "Date", now)`, then pass the **unchanged**
span from `http_retrieval_begin` to `http_finish`. This includes HEAD,
where the writer will suppress the bytes. As usual, check the result of
every operation. Allow capacity for the complete response. Reinitialize
the output after a failed begin.

Preconditions run before ranges. HEAD, weak representation tags, repeated
Range fields and unsupported range syntax select a full response when
preconditions pass. If-Range requires a matching strong entity tag or an
exact matching date. Set `strong_date` only when the timestamp uniquely
identifies the representation at one-second resolution. Otherwise
date-based If-Range always selects the full representation.

### Choosing a content coding

Add [encoding.oil](encoding.oil) after the request parser. Pass a packed
span of comma-separated available codings, such as `br, gzip, identity`,
to `http_select_encoding(req, offers)`. The result is a subspan of
`offers` identifying the highest-weight acceptable coding. Server order
breaks ties. Include `identity` to offer an unencoded body. The caller
provides the corresponding bytes, an appropriate Content-Encoding field
for encoded responses and `Vary: Accept-Encoding` for negotiated responses.
Select the representation and its own ETag **before** evaluating
preconditions or ranges. This module performs no compression.

* `http_encoding_quality(req, coding)` takes a single packed token and
  returns an integer weight from 0 (unacceptable) to 1000. Field lines
  are combined. Repeated codings take their highest weight. Names are
  case-insensitive and x-gzip and x-compress match gzip and compress.
* A missing Accept-Encoding gives every coding weight 1000. An empty
  field allows only identity. An explicit coding overrides `*`. An
  unlisted identity defaults to 1000 unless a wildcard excludes it with
  weight zero. Other unlisted codings require a wildcard.
* Quality values permit zero to three fractional digits. Malformed
  fields return error 25. Error 26 means no offered coding is acceptable,
  for which the writer supports 406. The offer list allows 1–16 tokens
  in at most 4096 bytes, with no wildcard or empty entries. Selection
  scans the request fields once per offer and uses no scratch storage.

### Socket adapter

[local.oil](local.oil) takes stream handles from the bootstrap local I/O
primitives. Scratch start and size are **byte counts** divisible by eight.
Use at least 40 bytes. Four cells hold progress. Each remaining cell
holds one socket byte up to 4096 bytes per call.

* `http_receive(stream, req, start, n)` is for one message per connection.
  It returns 1 for a complete message or 0 on clean EOF. Extra bytes in
  the input page are discarded. Each read waits up to five seconds.
* For persistent connections or replies that may include interim 1xx
  messages, call `http_input_init(start, n)` once. Use
  `http_receive_more(stream, req, start, n)` for each message, then
  reset the reader after handling it. Keep the input page unchanged.
  Its unread suffix may contain the next message. Both receive calls
  use the parser selected by `http_request_init` or `http_reply_init`.
  A return of 0 while awaiting a final response means it never arrived.
* `http_send(stream, span, start, n)` retries partial sends and returns
  the total bytes sent. A failed send can have emitted a prefix. Use
  separate scratch for output on a persistent connection.

### Errors and verification

[errors.oil](errors.oil) provides the optional pure `http_error_text(code)`.

| Code | Meaning |
| --- | --- |
| 1–3 | Invalid storage or argument, wrong state or field index, invalid number |
| 4–7 | Bad request line, malformed field, field limit, Host error |
| 8–11 | Conflicting framing, body limit, unsupported feature, metadata limit |
| 12–15 | Missing name, duplicate name, expected CRLF, premature EOF |
| 16–18 | Bad chunk, disallowed trailer, invalid percent escape |
| 19–20 | Insufficient output space, invalid response field |
| 21 | Invalid or unsupported HTTP date |
| 22 | Malformed entity tag or tag list |
| 23–24 | Unsupported or malformed range, unsatisfiable range |
| 25–26 | Malformed Accept-Encoding, no acceptable content coding |
| 27 | Invalid HTTP/1.1 response status line |
| 256 + errno | Socket error, including 366 for an expired input wait |

Run `bootstrap/lib/http/verify.sh` with Python 3 on Linux. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to include both targets.
The verifier compares executable bytes from both compilers, checks
valid and invalid messages across input splits, and exercises real
Unix sockets in private temporary directories. It tests binary echo
through 1 MiB, pipelined and sequential keep-alive, HEAD, and connection
shutdown after 16 requests. It also compares HTTP dates with Python's
standard library and parses the partial GET example with its HTTP client.
