# Linux builtin lookup

Use the inventory and profile from the same checkout as the compiler.
The [0.4.1 Linux compiler](../../docs/releases/v0.4.1.md)
adds `cell_i64` and `put_cell_i64` for
[signed workspace values](../README.md#signed-workspace-cells).
The [0.4.0 compiler](../../docs/releases/v0.4.0.md)
registers `local_try_connect`, `loopback_try_connect`, `dir_lock`,
`dir_unlock` and [`file_replace_sync_at`](../tests/durable/). The [v0.3.0 seeds](../../docs/releases/v0.3.0.md) predate
those operations. The `v1` suffixes identify response schemas.

[builtins.json](builtins.json) lists the signatures and effects registered
by the [self-hosted compiler](../oil.oil) for `linux-x64` and `linux-arm64`.
Read it with any JSON parser or build the [profile CLI](profile/) to query
the same inventory. To inspect a specific Linux compiler binary and its
limits, use [odescribe](../tools/odescribe/).

Run the examples from the repository root. On Linux ARM64, substitute
`bootstrap/seeds/oil-linux-arm64` for the x64 seed.

## Find a signature

With `jq`, select every row matching the exact name.

```sh
jq -ce --arg name packed_read '.builtins[] | select(.name == $name)' bootstrap/agent/builtins.json
```

```json
{"name":"packed_read","args":["u64","u64"],"returns":"result","needs":["native","stdin"]}
```

In `oil.builtins.v1`, `args` gives positional types, `returns` gives the
result type and `needs` lists the builtin's required capabilities. Include
effects from argument expressions and other callees in the caller's
`needs` clause too.

For example, `packed_read(0, 4096)` reads up to 4096 bytes into the
[packed workspace](../README.md#packed-workspace-bytes). Its `result`
means `result<u64, u64>`. Match `ok(n)` for the byte count (zero at EOF)
and `err(code)` for failure, or propagate the error with [`try`](../tests/try/).

## Query by name or effect

The standalone `profile` executable embeds the inventory at build time.
Choose a fresh output path for each build.

```sh
oil=bootstrap/seeds/oil-linux-x64
dir=$(mktemp -d)
"$oil" build bootstrap/agent/profile/profile.oil -o "$dir/profile"
"$dir/profile" lookup print
"$dir/profile" allows native stdin
"$dir/profile" requires native stdin
```

Use `allows` to find builtins that fit the listed capabilities. Use
`requires` to find builtins needing all of them, possibly more. Both
queries include `packed_read`. Only `requires` includes `stdin_seek`,
which also needs `fs`.

Read the `oil.profile.v1` object on stdout. On success, `count` counts
matching signatures. An unknown name exits 2 with `error.code` set to
`unknown_name`. See [profile](profile/) for all queries and errors.

## Check the call

* Keep both rows for each of `print` and `write`. The rows list `u64` and
  `bytes`, with `aliasOf` naming the registered implementation. Both
  functions also accept [`i64`](../tests/signed-native/) with `stdout`.
  The compiler emits a minus sign for negative values and reuses the
  unsigned writer for the magnitude, so there is no third row.
  Neither accepts `bool`. Only `print` adds a newline.
* [Borrowed slices](../tests/borrows/) work with `slice_len`,
  `slice_valid`, `slice_get` and `subslice`. A subslice preserves the
  borrow. `slice_put` requires a writable slice.
* The compiler handles [`array_get`](../tests/array-get/),
  [`array_with`](../tests/array-with/) and [`array_set`](../tests/array-set/)
  directly for fixed arrays. These operations have no inventory rows.
  A visible function or callback with the same name takes precedence.
* The compiler parses `ok`, `err`, `range` and the
  [deferred effect forms](../README.md#deferred-effects) as syntax.
  Functions from [libraries](../lib/) require their source files.
  Neither group appears in this inventory.

Use [`check --json`](../README.md#diagnostics-for-agents) on the complete
program. For example, check the [signed temperature readings](../tests/signed-native/temperature.oil).

```sh
bootstrap/seeds/oil-linux-x64 check --json bootstrap/tests/signed-native/temperature.oil
```

## Refresh and verify

`sourceSha256` hashes the exact bytes of `source`. After changing
`bootstrap/oil.oil`, regenerate the JSON and then the embedded profile
data. Rebuild any existing profile executable at a new path.

```sh
python3 bootstrap/agent/generate.py
python3 bootstrap/agent/profile/generate.py
```

To check freshness and behavior without changing the sources, run

```sh
python3 bootstrap/agent/generate.py --check
python3 bootstrap/agent/verify.py bootstrap/seeds/oil-linux-x64
python3 bootstrap/agent/profile/verify.py bootstrap/seeds/oil-linux-x64
```

`--check` compares the inventory byte for byte using the
[olint parser](../tools/olint/tests/catalogue.py). The first verifier
asks the seed to check every signature and reject calls missing each
required effect. The second checks the embedded data, builds a temporary
profile executable and compares its replies with the inventory.
