# Linux builtin queries

Build [profile.oil](profile.oil) with the Linux seed. It imports the
checked-in [data.oil](data.oil) generated from [builtins.json](../builtins.json).
The executable runs on its own, with no inventory file, interpreter or
shared libraries.

From the repository root on Linux x64, run

```sh
profile="$(mktemp -d)/profile"
bootstrap/seeds/oil-linux-x64 build bootstrap/agent/profile/profile.oil -o "$profile"
"$profile" lookup packed_read
```

On Linux ARM64 use `bootstrap/seeds/oil-linux-arm64`. Each command writes
one compact JSON object and a newline to stdout. For example, the lookup
above returns

```json
{"schema":"oil.profile.v1","ok":true,"targets":["linux-x64","linux-arm64"],"capabilities":["native","stdin","stdout","args","fs","local","clock","stderr","env","network"],"builtins":[{"name":"packed_read","args":["u64","u64"],"returns":"result","needs":["native","stdin"]}],"count":1}
```

| Command | Which signatures match |
| --- | --- |
| `list` | All signatures in inventory order |
| `lookup NAME` | Every overload of the exact, case-sensitive name |
| `returns TYPE` | Every signature with the exact return type |
| `requires EFFECT...` | The builtin needs every named effect and may need others |
| `allows [EFFECT...]` | All effects the builtin needs are in the supplied set |

Use the inventory spelling for return types. For example, `returns result`
finds builtins such as `packed_read` that return `result<u64, u64>`.
The other return types are `bool`, `bytes`, `slice`, `u64` and `unit`.

Pass effects as separate arguments. Order and duplicates have no effect.
For example, `requires native stdin` includes `stdin_seek`, which also
needs `fs`. The query `allows native stdin` excludes `stdin_seek` and
includes `packed_read`. With no arguments, `allows` selects only rows with
empty `needs`. Callers must also account for effects from argument
expressions and other callees.

`count` counts signatures. Both `lookup print` and `lookup write` return
two rows, each with an `aliasOf` implementation name. See the
[inventory guide](../README.md) for type and syntax details.

Valid queries exit 0, including effect filters with no matches.
An unrecognized builtin such as the syntax form `ok` exits 2 and returns

```json
{"schema":"oil.profile.v1","ok":false,"error":{"code":"unknown_name"}}
```

Unrecognized return types and effects return `unknown_type` and
`unknown_effect` respectively. Invalid commands or argument counts
return `usage`. All errors use the same format and exit 2.

## Developer checks

After updating the inventory, run `python3 bootstrap/agent/profile/generate.py`
and rebuild the executable. To check freshness and test the CLI without
changing the sources, use Python 3 and the host seed.

```sh
python3 bootstrap/agent/generate.py --check
python3 bootstrap/agent/profile/verify.py bootstrap/seeds/oil-linux-x64
```

The verifier runs `profile/generate.py --check`, builds a temporary
executable and compares its exact output to the inventory for every
name, all overloads, return types, effect filters and error cases.
To cross-compile and repeat the suite under QEMU, set `QEMU_AARCH64`
on x64 or `QEMU_X86_64` on ARM64 to the absolute path of the emulator
before running the verifier.
