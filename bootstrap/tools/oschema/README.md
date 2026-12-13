# Typed SQL records and reversible migrations

[`oschema`](oschema) turns [one table's version history](examples/tasks.json)
into an Oil record, bound inserts, primary-key lookups, row readers and a
migration plan for PostgreSQL and MySQL. The generator uses Python 3.8+
and the standard library. Both [the migration CLI](migrate.oil) and
[the tasks example](examples/tasks.oil) are native Linux Oil programs.
They use the [Oil SQL clients](../../lib/web/#reuse-a-session) directly
over a Unix socket.

## Try two revisions

Run from the checkout root in Bash. Use the development Linux seed for your
host and a fresh build directory. Read both directions in `plan.json`
before applying a change.

```bash
set -euo pipefail
case "$(uname -m)" in
    x86_64) oil=bootstrap/seeds/oil-linux-x64 ;;
    aarch64) oil=bootstrap/seeds/oil-linux-arm64 ;;
    *) exit 1 ;;
esac
(cd bootstrap && sha256sum -c SHA256SUMS)
work=$(mktemp -d)
tool=bootstrap/tools/oschema
"$tool/oschema" "$tool/examples/tasks.json" -o "$work/generated"
cat "$work/generated/plan.json"
common=(bootstrap/lib/http/core.oil bootstrap/lib/web/{sql,postgres,mysql}.oil
        "$tool/runtime.oil" "$work/generated/schema.oil")
"$oil" check --json --all --checked "${common[@]}" "$tool/migrate.oil"
"$oil" build --checked "${common[@]}" "$tool/migrate.oil" -o "$work/migrate"
"$oil" check --json --all --checked "${common[@]}" "$tool/examples/tasks.oil"
"$oil" build --checked "${common[@]}" "$tool/examples/tasks.oil" -o "$work/tasks"
```

Choose an **empty disposable database** with schema privileges. Set
`PG_SOCKET` to the PostgreSQL socket file and use peer authentication.
For MySQL 8.4 use `db=(mysql "$MYSQL_SOCKET" "$USER" oil_test)` and socket
authentication. The PostgreSQL target uses the `public` schema. Stop
application writes during migrations, especially on MySQL.

```bash
db=(pg "$PG_SOCKET" "$USER" oil_test)
"$work/migrate" "${db[@]}" status  # 0
"$work/migrate" "${db[@]}" up      # 1 creates tasks
"$work/migrate" "${db[@]}" up      # 2 adds nullable priority
"$work/tasks" "${db[@]}" add 42 "Oil's notes" 0 -
"$work/tasks" "${db[@]}" find 42
"$work/migrate" "${db[@]}" down    # 1 keeps the original row
"$work/migrate" "${db[@]}" up      # 2 restores priority as NULL
"$work/tasks" "${db[@]}" add 43 "Review" 1 0
"$work/tasks" "${db[@]}" list
```

The final list shows `42 open - Oil's notes` and `43 done 0 Review`.
Another `down` now fails with error 2003. The zero is a real priority.
Rollback only drops a column whose values are all NULL, and only drops
an empty table. There is no force switch. Back up data before migrating.

## Define a model

Each manifest defines one model. Start with version 1 and a nonempty
`create` list beginning with `{"name":"id","type":"u64"}`. Append consecutive
versions, each adding a single nullable field. For example, append
`{"version":3,"add":{"name":"archived","type":"option<bool>"}}` to
[tasks.json](examples/tasks.json). Regenerate into a new directory and
recompile the migration CLI and application. Keep previously applied
definitions unchanged.

| Manifest type | Oil field | SQL storage |
| --- | --- | --- |
| `u64` | `u64` | `NUMERIC(20,0)` with a check for the full unsigned 64-bit range |
| `bool` | `bool` | `SMALLINT` constrained to 0 and 1 |
| `text` | `T` specialized to `bytes` | `TEXT`, up to 4096 NUL-free bytes through the Oil API |
| `option<...>` around any type above | `option<u64>`, `option<bool>` or `option<bytes>` | Nullable column |

Use ASCII model names matching `[A-Z][A-Za-z0-9]{0,31}` and avoid the
`Sql` prefix. Table and field names match `[a-z][a-z0-9_]{0,31}`. Avoid
Oil keywords and the reserved table prefix `oil_history_`. Each model
must fit a seven-word result arm. Required fields cost one word and
options cost two. This subset has one generated schema per program.
It excludes joins, arbitrary SQL migrations, renames and backfills.

## Use the generated Oil API

The sample generates `record Task<T>(id: u64, title: T, done: bool, priority: option<u64>);`.
Include the five library files and generated file in `common` above.
Open a synchronous SQL session. Check `try schema_status(s)` against
`SCHEMA_LATEST` before using the latest model. The sample app does this
on startup.

- `schema_insert_Task(s, task)` binds all fields of a `Task<bytes>` and
  returns `result<SqlRows, u64>` for the command. A duplicate key is a
  server error.
- `schema_find_Task(s, id)` binds the key and returns
  `result<Task<bytes>, u64>`. Error 2 means no row.
- `schema_list_Task(s)` returns at most 128 rows ordered by ID.
  Call `try schema_read_Task(rows, i)` for each zero-based index before
  the next statement replaces the results. The record owns an immutable
  copy of each text value. Each copy spends length plus one bytes of
  Oil's string arena.

Reserve packed bytes `[7920000, 8700000)` for SQL and
`[8700000, 8768768)` for [the model runtime](runtime.oil). The SQL client
allows 65536 bytes of field data per result. Use UTF-8 databases and
NUL-free UTF-8 text. Close the session on success and on any failure
where `sql_active(s)` still holds.

## Migration guarantees and limits

`status` reads the version without creating tables. `up` and `down` take
one step and print the resulting version. At either boundary the matching
command succeeds without changes. The CLI checks the history and live
columns before a step and checks the result afterward. Keep using the
CLI for migrations so that locking, version checks and cleanup run
together.

- `oil_history_tasks` holds a row per applied version. Its SHA-256 digest
  covers the manifest through that version and both dialects' forward,
  reverse and rollback guard SQL for that step. The empty history table
  remains after rollback to zero.
- The catalog check compares column count and order, names, mapped types,
  numeric precision and scale, nullability and primary key membership.
  It does not audit defaults, check expressions, secondary indexes,
  triggers, permissions or the history table definition.
- PostgreSQL uses one transaction and a transaction advisory lock.
  Rollback takes an exclusive table lock before the data check.
- MySQL takes a session advisory lock. This serializes cooperating
  migrators. Other writers can race the rollback guard. **Pause all
  writers** until the migration finishes. DDL and history updates commit
  separately. If the history update fails, the next status check detects
  the changed layout. Inspect the data, history and plan with writers
  stopped. Restore a consistent backup or reconcile the partial step
  before resuming. A lost reply can mean a committed write on either
  database. Never retry automatically.

Errors 2001 and 2002 report a mismatched version history and a mismatched
table layout respectively. Error 2003 blocks a destructive rollback,
2004 rejects a malformed row or value, and 2005 indicates an unavailable
migration lock. Other errors include 22 for bad arguments and the
[SQL client errors](../../lib/web/#query-local-postgresql-and-mysql).

## Verification

Run `bootstrap/tools/oschema/verify.sh` from the checkout root. The
verifier checks the seed hashes, deterministic output, manifest rejections,
checked Linux x64 and ARM64 builds, and row conversions without a server.
Set `QEMU_AARCH64` or `QEMU_X86_64` to run the other seed and target too.

For live tests run as an ordinary user and set `OIL_TEST_POSTGRES` to the
PostgreSQL binary directory and `OIL_TEST_MYSQL` to the Oracle MySQL 8.4
prefix containing `sbin/mysqld` and the socket plugin. The verifier reuses
the [private socket-only fixtures](../../lib/web/tests/sql.py). It checks
competing migrators, a failed history write after DDL, old rows across
upgrades and rollbacks, missing keys, maximum integers, NULL and zero,
changed digests, extra columns, renamed fields, nullability changes and
a missing primary key.
