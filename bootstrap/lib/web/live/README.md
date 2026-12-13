# WebSockets and server-sent events on loopback

[The example](examples/loopback.oil) serves three HTTP/1.1 routes in one
nonblocking Oil process on Linux x64 or ARM64. It uses the existing
[HTTP parser](../../http/), [WebSocket frames](../../websocket/),
[codecs](../../codec/) and [UTF-8 checks](../../utf8/). It needs no external
server, HTTP runtime or helper process.

| GET path | Response |
| --- | --- |
| `/ws` | Upgrade to WebSocket version 13 and echo text and binary messages |
| `/events` | Send numbered `tick` events with two lines of data |
| `/health` | Return `ok` and a newline, then close |

## Run the example

Use Bash from the repository root with the [matching Linux seed](../../../SHA256SUMS).

```bash
case "$(uname -m)" in
    x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
    aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
esac
work=$(mktemp -d)
sources=(
    bootstrap/lib/http/{core,request,headers,trailers,framing,chunks,parser,response,emit}.oil
    bootstrap/lib/codec/{common,wire,base64}.oil
    bootstrap/lib/utf8/{codec,validate,packed,packed_scan}.oil
    bootstrap/lib/websocket/frame.oil
    bootstrap/lib/web/live/{upgrade,events,server,examples/loopback}.oil
)
"$oil" check --json --checked "${sources[@]}" &&
    "$oil" build --checked "${sources[@]}" -o "$work/live" &&
    "$work/live" 0 0 10000 1000
```

The program prints the selected port. The arguments are port (0 chooses
a free one), total accepted connections (0 means unlimited), I/O timeout
and event interval. Both durations take 1–60000 milliseconds. Replace
`PORT` below with the printed number in another terminal. The first event
has ID 41 and arrives after one interval. Use Ctrl-C to disconnect.

```sh
curl --noproxy '*' -N -H 'Last-Event-ID: 40' http://127.0.0.1:PORT/events
```

For a client with a built-in WebSocket such as recent Node.js, run this
in its console while the event stream is open.

```js
const ws = new WebSocket("ws://127.0.0.1:PORT/ws")
ws.onopen = () => ws.send("hello")
ws.onmessage = event => { console.log(event.data); ws.close(1000) }
```

Stop an unlimited server with Ctrl-C. Any local process can connect.
The demo has no authentication, origin allowlist, TLS or CORS policy.
Use it with controlled peers.

## Run a handler

Reserve cells `[160000, 189000)` exclusively for one pool. Use fresh
application storage outside that range. The example's `handle` and
`turn` show the full dispatch loop.

1. Call `live_start(listener, limit, timeout, interval)` with a fresh
   loopback listener. On success the pool owns the listener. On failure
   close it yourself.
2. Call `live_poll()`. Zero means the connection limit was reached and all
   peers have left. For each positive count, call `live_next(i)` exactly
   once in order from zero through count minus one. Handle each
   `LiveEvent` immediately. Discard events with `kind == 0`.
3. For `LIVE_HTTP`, use the usual HTTP accessors on `e.request`. Select a
   route, check access and call `live_websocket(e)`, `live_events(e)` or
   `live_reply(e, span)`. The last call copies a complete HTTP reply of
   1–8192 bytes and closes after writing. If a switch fails, send an HTTP
   error reply. The example returns 400.
4. For `LIVE_WS`, read `e.data` as a packed HTTP span. The opcode is 1
   for text and 2 for binary. `live_send(e, opcode, span)` queues one
   message with either opcode. For `LIVE_SSE`, `e.id` is the next decimal
   sequence number. `live_push(e, name, span)` queues one event. Either
   handler can skip its reply.
5. On normal completion or error call `live_stop()` to close every
   remaining stream and the listener.

Queued replies are copied or encoded before the call returns. Keep
the event and its spans only for the current handler. The poll loop
uses `local`, `native` and `clock`. Creating the loopback listener and
reading its port also require `network`.

## Push a snapshot after a save

The [Relay server](../../../examples/relay/main.oil) accepts ordinary
HTTP edits and pushes updated boards on the same listener. Use
`live_start_sized(listener, limit, timeout, interval, body, capacity)`
to reserve room for request bodies and larger replies. Both byte counts
must be multiples of eight. Allow 0–65536 for the body and 8192–262144
for each output buffer. Reserve cells
`[160000, 189000 + body + capacity - 8192)` for the pool. The default
`live_start` uses 0 and 8192 respectively.

- Before upgrading, use `live_socket_count()` to limit subscriptions
  and leave slots available for HTTP requests. A queued 101 counts.
- On a `LIVE_WS` event, authenticate the application message before
  sending any private state. `live_tag(e, tag)` stores a number in
  the connection. Future events carry it in `e.id`. A new connection
  starts with tag zero. To refuse a message, use `live_close(e, 1008)`.
- After dispatching **all** events in one batch, call `live_writable(i)`
  for each slot in `range(LIVE_PEERS)`. It returns a `LIVE_WS` event
  for an available socket, otherwise kind zero. Check its tag before
  sending. Relay records the account and last queued revision there.
  Once a slow socket drains, it gets the newest committed snapshot.
- `live_send` accepts up to 65536 payload bytes with at least ten
  bytes left in the output capacity for framing. The queue holds one
  frame per connection.

## Protocols and limits

- [upgrade.oil](upgrade.oil) provides `live_feed(req, start, size)` for
  incremental header parsing after `http_request_init`. Advance by the
  returned byte count and retain the suffix for frame parsing. Use
  `http_ready(req)` to detect completion. This adapter shares the HTTP
  parser's metadata and framing helpers. Only the live parser accepts
  Upgrade. The pool allows 32 fields and 4096 header bytes, including
  the request line. Use `live_http_feed(req, start, size, true)` for a
  mixed listener with ordinary HTTP bodies. Upgrades remain bodyless.
- `live_upgrade(req, dst, cap)` returns the packed 101 response span.
  Use only a complete live request. The handshake requires GET, a
  valid Host, one Upgrade field containing `websocket`, one Connection
  field containing the Upgrade token, version 13 and one canonical
  Base64 key decoding to 16 bytes. The adapter accepts keep-alive with
  Upgrade and rejects a conflicting close token. It ignores offers of
  extensions and subprotocols. The fixed two-block SHA-1 computation
  only serves the opening handshake and uses cells `[160000, 160096)`
  inside the pool reservation.
- The server accepts masked frames and reassembles fragmented messages
  up to 4096 bytes in total. It checks UTF-8 across fragment boundaries,
  answers Ping with Pong, handles Pong and answers Close before dropping
  the peer. A protocol error, invalid text or excessive size requests a
  close with status 1002, 1007 or 1009 respectively.
- [events.oil](events.oil) provides `sse_begin(dst, cap)` and
  `sse_event(id, name, data, dst, cap)`. Each returns a packed span to
  send immediately. Use a nonnegative 63-bit ID, a 1–64 byte ASCII
  token as the event name and a separate UTF-8 data span. CR, LF and
  CRLF each start another data line. The pool permits 8192 encoded
  bytes per event. The HTTP response ends when the connection closes.
- `sse_last_id(req)` reads a unique decimal Last-Event-ID or returns
  zero if absent. The example continues numbering from the next ID,
  with no event history or delivery guarantee. It closes the stream
  after sending ID 9223372036854775807. A request specifying that ID
  has no successor and gets 400.

## Scheduling and disconnects

At most eight peers run concurrently. Further connections wait for a
free slot. Each turn services at most one read, write or buffered frame
per peer. I/O is capped at 4096 bytes per operation. Each peer holds
one pending reply and waits for it to drain before reading again.
Application handlers share the poll thread, so blocking calls delay
every peer.

The timeout covers the entire initial request, each WebSocket frame
and each queued write separately. Partial progress leaves the current
deadline unchanged. A nonzero tag enables idle Ping. The socket becomes
writable for pushes again after Pong. An untagged idle socket, an
incomplete frame or a silent peer awaiting Pong gets a best-effort
1001 Close on timeout.
A stalled header or write, EOF or socket failure releases only that
peer. A server-initiated Close drains before disconnecting, without
waiting for a reply. An SSE peer receives a tick one interval after
the previous write drains. It stays open until disconnect, unexpected
input, write timeout, ID exhaustion or server shutdown.

## Verification

Run `bootstrap/lib/web/live/verify.sh`. The [client suite](tests/clients.py)
uses Python's standard library only for verification. It checks real
loopback upgrades and frames, interleaved Ping and fragmented text,
binary echo, concurrent HTTP and SSE, invalid requests and timeouts.
It fills all eight slots and checks that a queued ninth client proceeds
after a disconnect. [Oil tests](tests/unit.oil) cover every
split of the sample handshake, output bounds, overlap and SSE line
handling. Both Linux targets build with `--checked`. Set `QEMU_AARCH64`
on x64 or `QEMU_X86_64` on ARM64 to an absolute emulator path to run
the other seed and target and compare both seeds' images byte for byte.
