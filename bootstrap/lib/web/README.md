# HTTP routing, a bounded cache and local SQL clients

Experimental source libraries for the Oil 0.3.0 Linux x64 and ARM64 seeds.
The router and cache run without external libraries or daemons. The SQL clients talk directly to a separate database server. Include only the
sources the application uses. The combined example offers HTTP and RESP2
as alternative ways to access an in-process cache.

## Run the example

From the repository root in Bash, select the matching seed and a private
directory. Each build needs a fresh output path.

```bash
case "$(uname -m)" in
  x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
  aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
esac
work=$(mktemp -d /tmp/oil-web.XXXXXXXX)
src=(bootstrap/lib/http/{core,request,headers,trailers,framing,chunks,parser,query}.oil
     bootstrap/lib/web/{router,cache}.oil
     bootstrap/lib/http/{response,emit,local}.oil
     bootstrap/lib/web/{resp,examples/server}.oil)
"$oil" check --json --checked "${src[@]}"
"$oil" build --checked "${src[@]}" -o "$work/web"
"$work/web" http "$work/http.sock" 3 &
server=$!
# Wait for "ready" before sending requests.
curl --unix-socket "$work/http.sock" -X PUT --data-binary 'hello' http://local/cache/k
curl --unix-socket "$work/http.sock" http://local/cache/k
curl --unix-socket "$work/http.sock" -X DELETE http://local/cache/k
wait "$server"
```

The calls store a value, print `hello` and delete it. The third argument
counts connections. Use zero for an unlimited loop. The HTTP example handles
one request per connection. It accepts 32 fields, 4096 metadata bytes and
4096 body bytes. Each process starts with an empty cache. Use a new socket
path on each run. The examples are sequential, for private local use.

## Route a parsed request

After [HTTP parsing](../http/), include [router.oil](router.oil).
[The server](examples/server.oil) demonstrates a method table in ordinary Oil.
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
for PING with optional payload, single-key GET, EXISTS and DEL, and SET with
optional NX or XX and EX seconds or PX milliseconds. A connection can send
many commands. Allow 8192 bytes per frame, up to six arguments and 4096 bytes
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

These experimental clients use Oil and a local Unix socket. Each call opens
one connection, sends one prepared statement and closes it. Use PostgreSQL
peer authentication or MySQL socket authentication. No password, TLS, remote
TCP, pooling, transaction sessions or multi-row API is included.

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

The verifier always runs protocol fixtures. Set `OIL_TEST_POSTGRES` to the
PostgreSQL bin directory and `OIL_TEST_MYSQL` to the Oracle MySQL 8.4 Linux
installation prefix containing `sbin/mysqld` and the socket plugin to test
real servers. Run as a regular user. The tests create temporary private
clusters with TCP disabled and run the HTTP lookup against both.

Protocol references include [PostgreSQL messages](https://www.postgresql.org/docs/current/protocol-message-formats.html),
[MySQL execution](https://dev.mysql.com/doc/dev/mysql-server/latest/page_protocol_com_stmt_execute.html)
and [binary results](https://dev.mysql.com/doc/dev/mysql-server/latest/page_protocol_binary_resultset.html).

## Separate pure-Oil storage engine plan

SQLite support remains unimplemented. Keep embedded storage in a separate
Oil library. Applications must not require libsqlite, a shell command or
a helper process. The first engine should use its own versioned format.

1. Implement a single-writer binary key/value store with bounded pages,
   checksums and explicit absence, corruption and capacity results. Test
   reopening the same files on x64 and ARM64.
2. Add the filesystem synchronization and locking operations needed for a
   durable commit. Test interrupted writes and recovery at every commit
   boundary. Require recovery to produce the previous or new complete state.
3. Add transactions, indexed lookup and a typed table interface. Exercise
   the same notes workflow and measure read, write and restart costs.
4. Track [SQLite file compatibility](https://www.sqlite.org/fileformat.html)
   separately. Start with read-only fixtures. Verify SQL semantics and
   [transaction recovery](https://www.sqlite.org/atomiccommit.html) independently
   before advertising compatibility. Use SQLite only as a test oracle.
