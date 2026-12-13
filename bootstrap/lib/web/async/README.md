# Nonblocking PostgreSQL and MySQL for HTTP

[pool.oil](pool.oil) runs up to eight independent database sessions in
one Oil process. Reserve a session for a [transaction](#run-a-transaction)
or submit one autocommit statement. An optional [FIFO queue](#bound-the-waiting-queue)
can absorb a short burst without opening more connections.
[http.oil](http.oil) watches the database connections alongside the eight
HTTP peers in [the web pool](../pool.oil). A slow login, query or read
leaves other streams free to progress. Each ready stream gets at most
one 4096-byte read or write per poll. A read can contain several
protocol packets. Each connection keeps its own incomplete packet.
The SQL clients use Unix sockets and the Linux checkout's
`local_try_connect` builtin. The tagged v0.3.0 compiler predates it.

## Run the notes service

Use a database accessible via PostgreSQL peer or MySQL socket
authentication. Create this table in a disposable database first.

```sql
CREATE TABLE oil_notes(title varchar(256) PRIMARY KEY, body text);
```

Run the following from the repository root in Bash. Set `PG_SOCKET` to
the PostgreSQL socket **file** and select an accessible database.
The example assumes the login name matches the OS user.

```bash
set -eu
case "$(uname -m)" in
  x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
  aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
esac
work=$(mktemp -d)
src=(bootstrap/lib/http/{core,request,headers,trailers,framing,chunks,parser,query}.oil
     bootstrap/lib/web/router.oil bootstrap/lib/http/{response,emit}.oil
     bootstrap/lib/web/{pool,sql,postgres,mysql,async/pool,async/http,async/notes}.oil)
"$oil" check --json --checked "${src[@]}"
"$oil" build --checked "${src[@]}" -o "$work/notes"
db=(pg "$PG_SOCKET" "$USER" postgres)
"$work/notes" 0 4 5000 2 3000 "${db[@]}" 4 > "$work/port" &
server=$!
while [ ! -s "$work/port" ] && kill -0 "$server" 2>/dev/null; do sleep 0.01; done
base="http://127.0.0.1:$(cat "$work/port")"
curl --noproxy '*' -fsS --data-binary 'hello' "$base/notes/example"
curl --noproxy '*' -fsS -X PUT --data-binary 'hello again' "$base/notes/example"
curl --noproxy '*' -fsS "$base/notes/example"
curl --noproxy '*' -fsS "$base/health"
wait "$server"
```

For MySQL use `db=(mysql "$MYSQL_SOCKET" "$USER" oil_test)`.
The five numbers choose the loopback port (zero assigns one), total
accepted connections (zero for unlimited), HTTP timeout in milliseconds,
database slots and SQL timeout in milliseconds. Both timeouts accept
1–60000. The optional last argument is the number of waiting SQL jobs.
Here two sessions can run queries while four requests wait. Omit it
or pass zero to reject excess requests immediately. Each HTTP stream
carries one request. Other local users can connect. There is no HTTP
authentication or TLS.

[notes.oil](notes.oil) inserts a fresh title with POST (201), creates
or replaces it with PUT (204), reads it with GET or HEAD and answers
`/health` without SQL. Both writes bind the title and body as data.
Repeating a PUT sets the same value again. The last writer wins, so
a delayed retry can overwrite an intervening update. Use up to 256
decoded title bytes and 4096 bytes of text in a write. Reads return up to
8000 body bytes. Missing or NULL bodies return 404. Overload, failed
statements, SQL timeouts and excessive results return 503. An HTTP
deadline closes the stream. **A 503 or a disconnect after submission
can leave the write outcome unknown.** Check the database before
attempting another write.

## Use the pool directly

Compile HTTP core, [sql.oil](../sql.oil), [postgres.oil](../postgres.oil),
[mysql.oil](../mysql.oil) and [pool.oil](pool.oil). Reserve the synchronous
SQL scratch area at packed bytes `[7920000, 8700000)` and the pool at
cells `[1100000, 2080000)`. The async decoders reuse SQL scratch, so
finish consuming any synchronous results before driving the pool.
Initialize once with zeroed storage. Keep the pool's storage private
across restarts.

1. Call `db_pool(engine, path, user, database, slots, timeout_ms)` with
   engine 1 for PostgreSQL or 2 for MySQL and 1–8 slots. Keep the
   returned `DbPool` and socket path live until `db_stop()`.
   Sessions connect lazily and idle sessions stay open.
2. Build [SQL bindings](../README.md#reuse-a-session) with `sql_params`
   and `sql_bind`. Call `db_submit(pool, owner, query, params)` with a
   caller-chosen `u64` owner. A successful submission copies all query
   and parameter bytes and returns a unique positive ticket. A full
   pool returns 16 immediately by default.
3. Call `db_poll()` and process `db_event(i)` exactly once for each
   zero-based index in the returned count, in order. Zero count means
   no jobs are pending. An idle transaction can still hold a slot.
   A zero event ticket means partial progress or no completion.
   Otherwise `ticket` and `owner` identify the job.
   Check `error` before reading `rows` and `columns`. Error 110 means
   the deadline from submission expired, including any queue time.
   See the [SQL error codes](../README.md#query-local-postgresql-and-mysql).
4. Use `db_field(event, row, column)` for a zero-based field. Kind 2
   means SQL NULL. Kind 3 gives a packed span, possibly empty. Copy
   data before another submission or poll can reuse this slot, including
   promotion from the queue. Stale results return 9 and invalid indices
   return 22.
5. Use `db_cancel(ticket)` to remove a waiting job or close a pending
   session and discard its result. A canceled job produces no later
   completion. An absent ticket returns 116. Call `db_stop()` on all
   exits to close every stream and invalidate pool and result handles.

Use fixed SQL and bind untrusted values. For `db_submit`, use stateless
autocommit statements. The pool rejects a transaction left open by one
of these statements. Sessions retain other state, such as settings and
temporary tables. Avoid SQL that changes session state.

The pool prepares each statement separately and supports the existing
limits of seven parameters, 128 rows, eight columns and 65536 result
bytes. A job can consume up to 512 protocol packets.

A failed exchange or cancellation retires that connection. A later
submission can open a new one. The pool never automatically replays
a job. Cancellation releases the local socket and does not guarantee
that the database stopped executing the statement or rolled it back.

## Bound the waiting queue

Use `db_pool_queued(engine, path, user, database, slots, timeout_ms, depth)`.
Choose at least one connection and keep `slots + depth` at most eight.
The queue uses spare slot storage inside the original memory reservation.
A pool with two sessions and six waiting jobs can accept work from all
eight HTTP clients, but just two statements can run at once. Keep the
HTTP timeout longer than the SQL timeout if clients should see a 503.

With a nonzero depth, use **`db_poll_for(pool)`** for standalone SQL or
**`web_db_poll_for(pool)`** with HTTP. These calls need the socket path
to replace a retired session when starting a waiting job. The original
no-argument polling calls return error 9 for a pool configured with
waiting slots. Continue to use the same submission, cancellation and
event functions. An event count includes waiting tickets. Only a
nonzero event ticket signals a completion.

* `db_submit` copies the statement and bindings at submission. A free
  connection takes the oldest unexpired ticket first, even after a
  cancellation has left a hole. Completion order can differ.
* A full queue returns 16 immediately. A new `db_begin` always requires
  an available session and cannot jump ahead of queued statements.
  Work on an existing transaction keeps its reserved connection.
* Expired waiting jobs finish with 110 without sending a statement.
  Connection failures after admission arrive through `db_event` under
  the original owner and ticket. A new job can open a fresh session.
  No submitted statement is automatically retried.

## Run a transaction

Every step uses the same polling and event loop. Wait for a successful
completion before submitting the next step. Other slots
can make progress throughout.

1. Call `db_begin(pool, owner)`. Save the returned ticket as `tx`.
   It identifies the first job and also reserves one connection for
   this transaction. The server receives `START TRANSACTION`.
2. Call `db_execute(tx, query, params)` for each read or write. This
   returns a fresh job ticket with the same owner. Read results with
   `db_field` before submitting the next statement. Keep using the
   original `tx` as the transaction handle.
3. Call `db_commit(tx)` or `db_rollback(tx)` and await the new ticket.
   The pool verifies the server's transaction status before returning
   the session to the pool. PostgreSQL must also acknowledge the expected
   command. MySQL uses `COM_QUERY` for these three fixed controls and
   prepared statements for application SQL.

Use transactional tables and ordinary reads and writes. Keep transaction
controls and operations that can cause an implicit commit, such as MySQL
DDL, out of `db_execute`. The pool checks replies after execution and
cannot undo an implicit commit. See [transactions.oil](transactions.oil)
for two concurrent reservations, bound parameters and a separate reader.

The pool timeout covers the entire transaction from `db_begin`, including
time between statements. A pending job times out through `db_event`.
Between jobs, the next operation on an expired transaction closes it and
returns 110. Polling and new submissions also reclaim expired idle
reservations. A later call on a reclaimed handle returns 116. A wait for
HTTP, other SQL work or a queued ticket wakes at the earliest transaction
deadline. With only idle transactions, standalone polling returns zero
immediately. No background task closes idle streams while the application
is away from the loop. Finish each transaction promptly or call
`db_abort(tx)` to close it locally.

* Error 16 means the pool is full or a job is already pending on this
  transaction. Invalid bindings or an invalid query rejected locally
  with 22 leave the transaction available for rollback.
* A failed exchange, timeout, `db_cancel(current_ticket)` or
  `db_abort(tx)` closes the connection and invalidates the handle.
  A finished or unknown transaction returns 116. A lost connection
  never causes the pool to continue the transaction on another session.
* **Losing a commit reply leaves the outcome unknown.** Local cancellation
  and abort do not confirm rollback. Check durable state before retrying.

## Combine HTTP and SQL

Initialize both pools and use `web_db_poll_for(pool)` for one shared
readiness wait. With the default zero queue depth, `web_db_poll()`
also works. Process its `web` entries first using `web_db_event(i)`. Reply
immediately with `web_respond` or defer the response by calling
`web_db_submit(pool, event, query, params)`. If submission fails,
send an immediate error reply. A read-side close, including a client
half-close, additional input while deferred, or HTTP timeout cancels
the pending job. The server expects clients to keep the stream open
through the response.

Next process the `sql` entries with `db_event(i)`, starting at zero.
For each nonzero ticket, use `web_resume(done.owner, done.ticket)`
to recover the original request. Handle errors and successful results,
then call `web_respond` before advancing. End the loop when both counts
are zero. Close both pools with `db_stop()` and `web_stop()`.

## Verify

Run `bootstrap/lib/web/async/verify.sh` from the repository root. The
script checks seed hashes, builds with `--checked` and tests controlled
PostgreSQL and MySQL peers. It holds back login and query replies while
checking health, fills all 16 runtime streams, completes queries out of
order, loses a write reply and tests malformed packets, cancellation,
timeouts and session reuse. The queue checks cancel a waiting request,
fill the hole, verify submission order, stall the whole process past a
deadline and require an expired write to stay unsent. Packet tests split
binary rows across turns and check the 65536-byte limit, trailing input
and session retirement. Transaction peers simulate incorrect status,
an unexpected PostgreSQL rollback, a lost commit reply, a disconnect
between statements and expired deadlines. Set `QEMU_AARCH64` on Linux x64 or
`QEMU_X86_64` on ARM64 to compare both compilers' output and run both
targets.

Set [the live server variables](../README.md#verification-and-targets)
to run against disposable PostgreSQL and Oracle MySQL 8.4 clusters.
The live checks include a one-second database sleep alongside a fast
lookup, inserts and duplicate failures, and [standalone polling](rows.oil)
with two rows, seven bindings, SQL NULL, empty strings and stale tickets.
The [transaction checks](transactions.oil) compare server connection IDs
before and after commit and rollback, check isolation and pool capacity,
then force a duplicate key, an abort and a cancellation. A new connection
verifies that only the committed row remains. Eight clients share two
connections for writes and reads, with independent database verification.
Another check terminates a known disposable database session mid-query
and requires the waiting client to succeed on a fresh session.

The [Linux x64 benchmark](../../../../bench/agent/sql-04/) records
throughput, per-request latency, checked responses and regressions for
both servers. It includes health checks alongside deliberately slow SQL.
