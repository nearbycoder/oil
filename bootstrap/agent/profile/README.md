# Oil language profiles and Linux builtin queries

Build [profile.oil](profile.oil) with the Linux seed. It imports the
checked-in [data.oil](data.oil) generated from [builtins.json](../builtins.json)
and [language.json](language.json). The executable runs on its own, with
no inventory file, interpreter or shared libraries.

From the repository root on Linux x64, run

```sh
profile="$(mktemp -d)/profile"
bootstrap/seeds/oil-linux-x64 build bootstrap/agent/profile/profile.oil -o "$profile"
"$profile" language
"$profile" lookup packed_read
```

On Linux ARM64 use `bootstrap/seeds/oil-linux-arm64`. Each command writes
one compact JSON object and a newline to stdout.

## Choose a driver and check a language feature

`profile language` returns [language.json](language.json) as
`oil.profile.language.v1`. This describes the compilers in this checkout.
It does not inspect an installed compiler. The other commands keep their
`oil.profile.v1` replies, including the Linux effect names in `capabilities`.

Select a key in `drivers`, then use its `dialect` to look up the language
rules in `dialects`. For example, to find the checked update limit on Windows
with jq, run

```sh
"$profile" language | jq '.dialects[.drivers["windows-x64"].dialect].fixedArrays.operations.array_set'
```

Use `checkArgs` and `buildArgs` as argument arrays after the driver executable.
Replace entire `{source}`, `{output}` and `{target}` arguments with a source
path, a **new** output path and a Linux target from `targets` respectively.
On a failed JSON check, expect `checkErrorExit` and stop before building.

| Driver | Invocation notes |
| --- | --- |
| `linux` | Either Linux seed builds both targets. Keep `--target` after the output path. |
| `macos-arm64` | The [Apple silicon driver](../../targets/macos/) selects its own target. |
| `windows-x64` | Use the [PE generator](../../targets/windows/) with `check --json FILE`. Extra Linux flags are interpreted as file names. |
| `wasm`, `wasm-runtime` | [Wasm](../../targets/wasm/) checks while building, so `checkArgs` is null. Validate the module with the selected mode's imports. |
| `rust` | The [reference CLI](../../../llms-reference.txt) takes `check FILE --json`. A failed check exits 1. Use `describe` for its own builtins. |

For Linux and Apple silicon, the argument arrays enable `--must-use` and
`--strict-borrows`. Insert at most one flag from `checkModes` after
`--json` for more diagnostics. Other drivers omit these safety flags.

* `constants` applies to every driver. Operator groups go from lowest to
  highest precedence. `maxDepth` counts pending operators and open parentheses
  together. See the [checked constant rules](../../tests/const/).
* The bootstrap dialect has [immutable fixed arrays](../../tests/native-arrays/).
  Lengths and constant indices accept module constant expressions. All
  operations use the array's length limits unless the operation specifies a
  smaller maximum. `array_get(a, i)` returns `ok(value)` or `err(i)`.
  `array_with(a, K, x)` returns a copy. `array_set(a, i, x)` evaluates
  `x` even on a miss and returns `ok(copy)` or `err(i)`. A visible
  function of the same name takes precedence. These forms have no builtin
  rows. A null `fixedArrays` means the dialect lacks this syntax.
* `result.bare` gives the success and error types of plain `result` in
  order. `typed` indicates whether explicit type arguments are accepted.
  The [payload limit](../../tests/typed/) applies to each arm separately.
  One word holds the tag, leaving seven words for a bootstrap array success.
* `drivers.linux.lowering` lists separate source transformations.
  [oarray](../../tools/oarray/) adds local constant indices and more element
  types within its word limits. [oprotocol](../../tools/oprotocol/) specializes
  static protocols. Pass the transformed source to the Linux compiler.

## Linux builtin queries

For example, the lookup above returns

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

After updating either JSON file, run `python3 bootstrap/agent/profile/generate.py`
and rebuild the executable. To check freshness and test the CLI without
changing the sources, use Python 3 and the host seed.

```sh
python3 bootstrap/agent/generate.py --check
python3 bootstrap/agent/profile/verify.py bootstrap/seeds/oil-linux-x64
```

The verifier checks generated data and exact CLI replies, then runs
[generated programs](probes.py) through the published argument arrays.
It tests constant and result limits, every array width, misses at the
maximum `u64`, rejected inputs, flag handling and Linux lowering. Set
`QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to an absolute emulator
path to run the other Linux profile, seed, lowerers and programs too.

Cross-compilers check sources and build PE and Mach-O images on Linux.
The verifier does not execute those images. Node, when available, runs
both Wasm modes. The Rust probes use `target/release/oil` when present
and require a native C toolchain. To require them explicitly, pass
`--rust PATH` after the seed argument.
