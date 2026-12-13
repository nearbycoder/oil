# HTTP routing, a bounded cache and local SQL clients

These experimental libraries ship as source on `main` after
[Oil v0.3.0](../../../docs/releases/v0.3.0.md). Use the checkout with the
matching Linux x64 or ARM64 seed. The [nonblocking SQL pool](async/)
requires the development compiler. The tagged tree and the compiler
downloads do not include these sources.

To call a local service from Oil, use the [HTTP client](client/). It sends
GET and POST requests over nonblocking TCP to 127.0.0.1 with one deadline
per exchange and a 65536-byte limit in each direction. For pushed
updates, add the [WebSocket client](client/#subscribe-to-a-live-service).

For a complete service, try the [typed notebook](../../examples/notebook/).
It combines [generated contracts](../../tools/oapi/) with a
[single-writer store](../store/). The [live transport example](live/)
serves WebSocket, server-sent event and health endpoints together.

Use the [router](router.oil) with the HTTP parser, or embed the [cache](cache.oil)
without a server. The [loopback example](#serve-eight-loopback-clients)
shares routes with the Unix HTTP server. A separate [RESP2 mode](#connect-a-redis-client)
serves the same cache API. Each process has independent storage. The
[SQL clients](#query-local-postgresql-and-mysql) talk directly to separate
database servers over local sockets. All application code is Oil.

## Run the example

From the repository root in Bash, select the matching seed and a private
directory. Each build needs a fresh output path.

```bash
case "$(uname -m)" in
  x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
  aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
esac
work=$(mktemp -d /tmp/oil-web.XXXXXXXX)
http=(bootstrap/lib/http/{core,request,headers,trailers,framing,chunks,parser,query}.oil)
shared=("${http[@]}" bootstrap/lib/web/{router,cache}.oil bootstrap/lib/http/{response,emit}.oil)
src=("${shared[@]}" bootstrap/lib/http/local.oil
     bootstrap/lib/web/{resp,examples/server}.oil)
"$oil" check --json --checked "${src[@]}"
"$oil" build --checked "${src[@]}" -o "$work/web"
"$work/web" http "$work/http.sock" 3 &
server=$!
while [ ! -S "$work/http.sock" ] && kill -0 "$server" 2>/dev/null; do sleep 0.01; done
curl --noproxy '*' -fsS --unix-socket "$work/http.sock" -X PUT --data-binary 'hello' http://local/cache/k
curl --noproxy '*' -fsS --unix-socket "$work/http.sock" http://local/cache/k
curl --noproxy '*' -fsS --unix-socket "$work/http.sock" -X DELETE http://local/cache/k
wait "$server"
```

The calls store a value, print `hello` and delete it. The third argument
counts connections. Use zero for an unlimited loop. The HTTP example handles
one request per connection. It accepts 32 fields, 4096 metadata bytes and
4096 body bytes. Each process starts with an empty cache. Use a new socket
path on each run. The Unix HTTP and RESP2 examples serve
one connection at a time in a private directory. Both HTTP examples import
[handlers.oil](examples/handlers.oil) from beside the main file.

## Serve eight loopback clients

Keep the shell variables from above. The server prints its assigned TCP
port. This example exits after two connections.

```bash
tcp=("${shared[@]}" bootstrap/lib/web/{pool,examples/loopback}.oil)
"$oil" check --json --checked "${tcp[@]}"
"$oil" build --checked "${tcp[@]}" -o "$work/loopback"
"$work/loopback" 0 2 5000 > "$work/port" &
server=$!
while [ ! -s "$work/port" ] && kill -0 "$server" 2>/dev/null; do sleep 0.01; done
base="http://127.0.0.1:$(cat "$work/port")"
curl --noproxy '*' -fsS -X PUT --data-binary 'hello' "$base/cache/k"
curl --noproxy '*' -fsS "$base/cache/k"
wait "$server"
```

Arguments are port (0 selects a free one), total accepted connections
(0 for unlimited) and timeout in milliseconds (1–60000). Other local
processes can connect. The example has no authentication or TLS. Each
connection has one deadline from acceptance through response delivery,
including time spent waiting for an incomplete upload.

To use [pool.oil](pool.oil), reserve cells `[130000, 152184)` and pass
a fresh listener to `web_pool(listener, limit, timeout)`. The pool takes
ownership on success. Call `web_poll()` repeatedly until it returns zero.
For each positive count, call `web_event(i)` once for every index in order,
starting at zero. Skip events with `slot == 0`. Handle the parsed `request`
or its nonzero parser `error` and call `web_respond(event, span)` immediately.
It copies up to 8192 formatted response bytes before the next handler runs.
For larger replies use `web_pool_sized(listener, limit, timeout, capacity)`.
Pass a multiple of eight from 8 to 262144 bytes per peer and reserve
cells `[130000, 143992 + capacity)` for the eight slots. This only
changes output buffering. For multipart request bodies, see the
[upload decoder and file writer](uploads/).
Always finish with `web_stop()`, including on error.

Each poll gives a ready peer at most one 4096-byte read or write. Handlers
run on the event loop. Blocking work, including SQL calls, can delay all
other peers. The [SQL lookup](examples/lookup.oil) runs separately.
To overlap database and HTTP I/O, use [the async notes example](async/).
It polls up to eight SQL sessions alongside eight HTTP connections.
Reserve a [pooled transaction](async/#run-a-transaction) to keep multiple
statements on the same session through commit or rollback.

## Local account keys

The [Relay service](../../examples/relay/) uses [identity.oil](identity.oil)
after routing. Begin with `WebKeys(base, 0)` in 2048 reserved packed bytes.
Pass the table, a key file path and a disjoint scratch area of 33 cells to
`web_key_add` and keep the returned table. It accepts up to 64 distinct
keys, each 32 lowercase hex digits followed by LF. Load once at startup.
Call `web_identity(keys, request)` to require a single bearer header and
obtain the one-based account ID in load order. For a WebSocket,
`web_bearer(keys, span)` checks the same bearer value in the first
message. Apply team and object
permissions in the handler. Keep keys private and use only on trusted
local hosts. This helper provides no encryption or session expiry.

## Route a parsed request

After [HTTP parsing](../http/), include [router.oil](router.oil).
[The shared handler](examples/handlers.oil) demonstrates a method table in ordinary Oil.
Start with `try web_router(req)`. Pass each returned route to
`try web_route(previous, "GET", "/cache/:key", 1)`. Positive IDs select
handlers. Keep request storage live until the handler returns.

- Register GET, HEAD, POST, PUT, PATCH, DELETE or OPTIONS. GET supplies
  implicit HEAD. An explicit HEAD wins a tie. Suppress the response body
  on HEAD using the HTTP writer's head flag.
- A template starts with a slash and has at most 1024 printable ASCII bytes.
  Use one unique identifier per parameter. Each consumes one nonempty
  segment. Match the raw path before decoding with
  `http_decode(try web_param(r, "key"), dest, capacity, false)`. A query string
  is outside the path. Encoded slashes stay in the captured segment.
- The path with the most literal bytes excluding separators wins before
  method selection. Tied paths combine allowed methods. The first handler
  for a matching method wins. Invalid registrations give error 22.
- Use `web_status(r)` for 200, 404 or 405. For 405, write the result of
  `web_allow(r, dest, capacity)` with `http_header_span`. Keep the output
  separate from request storage. Missing parameters give error 2.

## Embed a cache

Include [HTTP core](../http/core.oil) for packed spans and [cache.oil](cache.oil).
Reserve `try cache_space(slots)` cells and use `try cache_init(base, slots)`.
There are 1–1024 slots of 523 cells each. The example reserves 128.
Keys and values can contain any bytes, including zero. Keep input spans
outside the table. Limit keys to 64 bytes and values to 4096.

- `cache_set(m, key, data, now, ttl, mode)` copies both spans. Use milliseconds
  from the same monotonic clock. Zero TTL keeps the key until removal. Mode
  0 replaces or inserts, 1 requires absence and 2 requires presence. Success
  returns 1 for a change and 0 for an unmet condition.
- `cache_get(m, key, now)` gives a packed span valid until the next mutation.
  Error 2 means absent or expired. `cache_delete(m, key, now)` gives 1 or 0.
- `cache_ttl(m, key, now)` returns `some(remaining_ms)` for a live deadline,
  `none` for a persistent key, and error 2 for absence. Set a new deadline
  with `cache_expire(m, key, now, ttl)`. A zero duration here deletes the key.
  `cache_persist(m, key, now)` removes a live deadline. Both operations
  return 1 for a change and 0 otherwise.
- Lookups scan the bounded table. Expired slots are reused on insertion.
  A full table returns 28 and preserves live entries. Invalid storage,
  oversized input, or overflow in the expiration time gives 22.

## Connect a Redis client

Start `"$work/web" resp "$work/cache.sock" 3` and use a RESP2 client in another
terminal. With redis-cli installed, run each command once against that path.

```bash
redis-cli -2 -s "$work/cache.sock" SET greeting hello NX EX 60
redis-cli -2 -s "$work/cache.sock" GET greeting
redis-cli -2 -s "$work/cache.sock" DEL greeting
```

[resp.oil](resp.oil) accepts pipelined [RESP2 bulk-string arrays](https://redis.io/docs/latest/develop/reference/protocol-spec/)
for the following commands.

- `PING` with an optional payload, `GET`, [`GETDEL`](https://redis.io/docs/latest/commands/getdel/)
  and `SET` with optional NX or XX and EX seconds or PX milliseconds.
- [`MGET`](https://redis.io/docs/latest/commands/mget/), [`EXISTS`](https://redis.io/docs/latest/commands/exists/)
  and `DEL` accept one to five keys. Duplicate live keys count repeatedly
  for EXISTS and once for DEL. All key lengths are checked before deletion.
- [`TTL`](https://redis.io/docs/latest/commands/ttl/) and `PTTL` give seconds
  rounded to the nearest second or milliseconds, respectively. Both give
  −2 for a missing key and −1 for no deadline. [`EXPIRE`](https://redis.io/docs/latest/commands/expire/)
  and `PEXPIRE` set a timeout or delete on nonpositive input. Use `PERSIST`
  to remove it. Expiry option flags are unsupported.

A connection can send many commands. Allow 8192 bytes per frame, up to
six arguments and 4096 bytes
per argument. Invalid framing closes the client. Invalid commands return an
error and preserve framing. The read wait is five seconds. Reserve workspace
bytes [262144, 327680) for `resp_session` and keep the cache elsewhere.

This is a volatile cache. Restart loses data. No eviction, persistence,
replication, authentication, transactions, RESP3 or general Redis parity is
provided. Clients that auto-negotiate those features may fail to connect.

Run `bootstrap/lib/web/verify.sh` for checked builds, routing and cache tests,
real HTTP requests, fragmented and pipelined binary commands, capacity and
expiry. Set `QEMU_AARCH64` or `QEMU_X86_64` to also run the other seed and
compare generated executables.

## Query local PostgreSQL and MySQL

Use PostgreSQL peer authentication or MySQL socket authentication. The
applications use the Oil runtime's single blocking Unix stream slot.
These synchronous sessions have no password exchange, TLS or remote
TCP. For pooled connections, use the [async library](async/). The
scalar helpers open one connection per statement and close it afterward.
[Sessions](#reuse-a-session) support several statements on one connection.

Build from the repository root using the seed and temporary directory above.

```bash
sql=(bootstrap/lib/web/{sql,postgres,mysql}.oil)
query=(bootstrap/lib/http/core.oil "${sql[@]}" bootstrap/lib/web/examples/query.oil)
"$oil" check --json --checked "${query[@]}"
"$oil" build --checked "${query[@]}" -o "$work/query"
"$work/query" pg "$PG_SOCKET" "$USER" postgres 'SELECT $1::text' hello
"$work/query" mysql "$MYSQL_SOCKET" "$USER" oil_test 'SELECT CAST(? AS CHAR)' hello
```

Supply the actual socket file and an existing database accessible to your
OS user. [pg_query](postgres.oil) and [mysql_query](mysql.oil) take the socket
path, user, database, static SQL as `bytes`, and `none` or `some(span)` for one
bound text parameter. Keep user data in the parameter. The library limits
SQL to 4096 bytes, parameters to 32768 bytes and packets to 65536 bytes.
The command-line demo takes at most 4096 parameter bytes.

Both return `result<SqlReply, u64>` and require `native` and `local`.
The reply's `kind` is 0 for command, 1 for no row, 2 for SQL NULL and 3
for a value, including the empty string. Only kind 3 has a `data` span.
Copy it before the next call. Reserve packed bytes [7920000, 8700000) for
the client. MySQL supports string-like values and integer columns. Cast
other types to CHAR. Errors include 7 for unsupported result shape, 71 for
framing, 74 for PostgreSQL server errors, 90 for large packets, 95 for
unsupported features, 110 for read timeout and 100000 plus the MySQL error
number. A failed response does not establish whether a write committed.

[lookup.oil](examples/lookup.oil) accepts one GET or HEAD on
`/notes/:title` for a table `oil_notes(title varchar(256) primary key, body text)`.
Compile the HTTP request and response sources from the server example with
`router.oil`, the three SQL files and `examples/lookup.oil`. Run with
`LISTENER_PATH pg|mysql DATABASE_SOCKET USER DATABASE`. It uses
`local_try_accept` to leave the blocking stream available for the database.

## Reuse a session

1. Call `pg_open(path, user, database)` or `mysql_open(path, user, database)`.
   Keep the returned `SqlSession` until `sql_close(session)`. Only one
   database session can be active in a process.
2. Start with `sql_params()`. Each `try sql_bind(params, some(span))` gives
   the updated list. A binding of `none` adds a SQL NULL. Keep the input
   spans outside the client's workspace and live through execution. Bind
   at most seven values totaling at most 32768 bytes.
3. Use `pg_execute(session, query, params)` with `$1`, `$2`, … or
   `mysql_execute(session, query, params)` with `?` placeholders. Every
   bound query is prepared separately. To control transactions, pass
   `"START TRANSACTION"`, `"COMMIT"` or `"ROLLBACK"` exactly, with
   `sql_params()`. MySQL uses [COM_QUERY](https://dev.mysql.com/doc/dev/mysql-server/latest/page_protocol_com_query.html)
   for these three controls and [closes each prepared statement](https://dev.mysql.com/doc/dev/mysql-server/latest/page_protocol_com_stmt_close.html)
   after reading its response.
4. Read `SqlRows.rows` and `SqlRows.columns`. A command has zero columns.
   Use `try sql_field(rows, row, column)` with zero-based indices. Kind 2
   means SQL NULL and kind 3 gives a packed span, possibly empty. Results
   are bounded to 128 rows, eight columns and 65536 bytes of field data
   per execution. Copy needed spans before the next execution. Old row
   handles give error 9 after replacement, invalid indices give 22.
5. Close on success and on local failures. Use `sql_active(session)` to
   check ownership. A failed wire exchange, server error or oversized
   response closes the stream and discards partial output. Never retry
   an uncertain write automatically.

[session.oil](examples/session.oil) uses an existing `oil_notes` table
with a fresh title. It lists the titles seen inside the transaction.
This invocation rolls back the insert. Substitute `mysql`, its socket and
database to try the same operation there.

```bash
session=(bootstrap/lib/http/core.oil "${sql[@]}" bootstrap/lib/web/examples/session.oil)
"$oil" build --checked "${session[@]}" -o "$work/session"
"$work/session" pg "$PG_SOCKET" "$USER" postgres rollback demo 'two fields'
```

## Verification and targets

The verifier always runs protocol fixtures. Set `OIL_TEST_POSTGRES` to the
PostgreSQL bin directory and `OIL_TEST_MYSQL` to the Oracle MySQL 8.4 Linux
installation prefix containing `sbin/mysqld` and the socket plugin to test
real servers. Run as a regular user. The tests create temporary private
clusters with TCP disabled and run the HTTP lookup against both.

Run `bootstrap/lib/web/verify.sh --portable` from Linux x64 with
`QEMU_AARCH64`, `WINE` and Node available. The additional checks run
the router and cache with the signed macOS ARM64 seed via the Linux
adapter and QEMU, the Windows x64 compiler under Wine, and runtime
Wasm in Node. Windows inputs omit the HTTP modules' `export` prefixes
in a temporary directory. Each file retains its private scope.
Standalone Wasm cannot compile the dynamic parser. Only Linux x64
and QEMU ARM64 ran the socket services and database clients.

Protocol references include [PostgreSQL messages](https://www.postgresql.org/docs/current/protocol-message-formats.html),
[MySQL execution](https://dev.mysql.com/doc/dev/mysql-server/latest/page_protocol_com_stmt_execute.html)
and [binary results](https://dev.mysql.com/doc/dev/mysql-server/latest/page_protocol_binary_resultset.html).

## Local measurements

From the repository root, run
`python3 -IB bootstrap/lib/web/tests/benchmark.py NEW.json`. The same
database environment variables enable the optional live portions.
The [Linux x64 sample](tests/linux-x64.json) used the v0.3.0 x64 seed,
`--checked`, CPUs 12 and 14 on a shared host, PostgreSQL 18.6 and
MySQL 8.4.13. Each figure divides the median of ten batches by the
operations per batch. One warmup batch per path is excluded.

| Operation | Batch | Microseconds per operation |
| --- | ---: | ---: |
| Loopback HTTP GET on a new connection | 128 | 55.277 |
| Unix RESP2 GET, pipelined in groups of 16 | 1024 | 2.522 |
| PostgreSQL, fresh connection per query | 64 | 722.342 |
| PostgreSQL, one connection per batch | 64 | 23.269 |
| MySQL, fresh connection per query | 64 | 75.066 |
| MySQL, one connection per batch | 64 | 24.327 |

HTTP and RESP2 return 256 bytes and include Python client checks.
SQL timing runs inside Oil, alternates connection order by batch, and
includes connection setup, a newly prepared one-parameter text echo per
operation, result checks and close. These are local observations.
Different workloads and clients make comparisons across protocols
misleading. No concurrent throughput or production latency claim is implied.

## Separate pure-Oil storage engine plan

The [standalone store preview](../store/) uses a versioned binary
format, bounded pages, checksums, transactions and indexed lookup.
[The notebook](../../examples/notebook/) checks revision conflicts and
restart behavior. The library has no SQLite dependency or compatibility.
The remaining storage work is separate from the HTTP stack.

1. Add the filesystem synchronization and locking operations needed for a
   durable commit. Test interrupted writes and recovery at every commit
   boundary. Require recovery to produce the previous or new complete state.
2. Extend the [typed counter example](../store/examples/counters.oil)
   into a reusable typed table API. Measure the same workload on disk
   with synchronization enabled.
3. Track [SQLite file compatibility](https://www.sqlite.org/fileformat.html)
   separately. Start with read-only fixtures. Verify SQL semantics and
   [transaction recovery](https://www.sqlite.org/atomiccommit.html) independently
   before advertising compatibility. Use SQLite only as a test oracle.
