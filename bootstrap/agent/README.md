# Linux builtin lookup

[builtins.json](builtins.json) lists the builtins of the self-hosted
[Linux compiler](../oil.oil) for `linux-x64` and `linux-arm64`. Read the
file with any JSON parser. For example, from the repository root run

```sh
jq -ce --arg name packed_read '.builtins[] | select(.name == $name)' bootstrap/agent/builtins.json
```

```json
{"name":"packed_read","args":["u64","u64"],"returns":"result","needs":["native","stdin"]}
```

In `oil.builtins.v1`, `args` lists positional types and `needs` lists
capabilities the caller must declare. Include effects from argument
expressions and other callees too. Here `packed_read(0, 4096)` reads up to
4096 bytes into the [packed workspace](../README.md#packed-workspace-bytes).
Plain `result` means `result<u64, u64>`. Handle both `ok` and `err`, or
propagate the error with `try` in a result-valued block.

* Keep all rows matching a name. `print` and `write` each accept one
  `u64` or `bytes` argument. Neither accepts `bool`. `aliasOf` identifies
  the registered implementation. Only `print` appends a newline.
* [Borrowed slices](../README.md#checked-slices) work with `slice_len`,
  `slice_valid`, `slice_get` and `subslice`. A subslice preserves the
  borrow. `slice_put` requires a writable slice.
* The compiler parses `ok`, `err`, `range` and the
  [deferred effect forms](../README.md#deferred-effects) as syntax.
  Functions from [libraries](../lib/) require their source files.
  Neither group appears in this inventory.

## Refresh and verify

`sourceSha256` hashes the exact bytes of `source`. Regenerate after
changing `bootstrap/oil.oil`. These developer commands use the Python 3
standard library and the existing [olint parser](../tools/olint/tests/catalogue.py).

```sh
python3 bootstrap/agent/generate.py
python3 bootstrap/agent/generate.py --check
python3 bootstrap/agent/verify.py bootstrap/seeds/oil-linux-x64
```

Use `bootstrap/seeds/oil-linux-arm64` on Linux ARM64. `--check` compares
the checked-in file byte for byte without writing. The verifier asks the
seed to check every signature and reject calls missing each required
effect. It never executes the generated Oil programs.
