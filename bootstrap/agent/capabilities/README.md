# Oil target capabilities

[The HOST-1 matrix](matrix.json) records 200 probes per Oil 0.4.1 driver against the
[0.2 compatibility baseline](../../../docs/releases/v0.2.0.md). The verifier builds the Oil
[profile](../profile/), reads `language` and `list`, and checks their
contents against both inventories. It then probes the actual drivers.
The matrix uses schema `oil.capabilities.v1`. The `baseline` and
`baselineCommit` fields identify the comparison release. The checked-in
drivers now accept `lang.option-array-field` and `lang.record-result` across
all six shipping targets. They reject `reject.recursive-record` at the
recursive field. The [0.2 matrix](https://github.com/nearbycoder/oil/blob/1be87951/bootstrap/agent/capabilities/matrix.json)
records the earlier restriction.

The matrix also checks `lang.signed-cells`, `lang.generic-enum`, `lang.collection-loop`,
`lang.interpolation`, `lang.format` and `lang.cleanup` against the
[language profile](../profile/). All six shipping entries run
[`lang.stop-readings`](../../examples/readings/). The standalone Wasm
driver requires runtime mode for `format`. Linux and Darwin accept
`on_exit`, and Linux provides `builtin.file_replace_sync_at`. See
[durable commits](../../tests/durable/) for runtime tests of that operation.

## Find a compatible operation

Each key in `fixtures` occurs exactly once in each target's `supported`
list or `rejected` map. Support means the driver built that exact source
with the selected flags. Look up the target's `driver` in `drivers` for
its check and build arguments. The six `shipping` entries include both
Wasm modes. Rust has tier `reference`. Intel Mac has tier `experimental`
and runs separately.

From the repository root, find the language cases shared by every
shipping target and inspect one unavailable operation.

```sh
matrix=bootstrap/agent/capabilities/matrix.json
jq '[.targets[] | select(.tier == "shipping") | .supported] |
    reduce .[1:][] as $row (.[0]; . - (. - $row)) |
    map(select(startswith("lang.")))' "$matrix"
jq '.targets["macos-arm64"] | {operationEffects, clock: .rejected["builtin.monotonic_ms"]}' "$matrix"
```

| ID prefix | Contract |
| --- | --- |
| `lang.` | A complete program checking a language feature or combination, with exact stdout. |
| `declares.` | The parser accepts this effect name in a `needs` clause. Darwin accepts some names without providing the operation. |
| `builtin.` | A helper calls one signature from [the Linux inventory](../builtins.json) with its declared effects. Overloads use a type suffix. These are compile probes, including file mutation, exit and socket operations. |
| `os.` | A host interface. Separate fixtures cover byte input and line iteration, file reads and scoped reads, and the reference HTTP service. Only cases with a `stdout` field run. No listener is started. |
| `policy.` | Whether the selected flags accept a source pattern, such as an unused result. |
| `reject.` | Deliberately invalid input, including missing effects, bad layouts and a strict loan conflict. A driver lacking the syntax can fail before reaching the intended check. |

`operationEffects` collects the `needs` names of accepted `builtin.` and
`os.` cases. Use the exact operation ID to decide whether a program can
use a service. For instance, an `fs` entry does not guarantee that
`file_write_new` exists. Rust accepts `native` declarations, but this
corpus supplies no external host headers. The probes cover the bootstrap
inventory and selected reference interfaces. They do not enumerate every
reference language construct or prove OS behavior for compile-only calls.

## Reuse the fixtures

[corpus.py](corpus.py) draws examples from the profile, shares the
[portable suite](../../tests/portable/) and its output oracles, and adds
call, effect and host probes. HOST-2 can consume the JSON directly. A
fixture contains either an exact UTF-8 `source` string or a repository
`path` and SHA-256 of its bytes. Copy those bytes to `<ID>.oil` in a
fresh working directory without changing the final newline. This
example reproduces one negative case on Linux x64.

```sh
work=$(mktemp -d)
python3 -IB - "$work" <<'PY'
import json, pathlib, sys
directory = pathlib.Path("bootstrap/agent/capabilities")
sys.path.insert(0, str(directory))
from corpus import source
data = json.loads((directory / "matrix.json").read_bytes())
key = "reject.missing-stdout"
(pathlib.Path(sys.argv[1]) / (key + ".oil")).write_bytes(source(data["fixtures"][key]))
print(data["targets"]["linux-x64"]["rejected"][key])
PY
bootstrap/seeds/oil-linux-x64 check --json --must-use --strict-borrows "$work/reject.missing-stdout.oil"
```

Expect exit 2. Rejections record the first diagnostic's `code`, exact
`message`, zero-based `byte` and one-based `line` and `column`.
`columnUnit` distinguishes UTF-8 bytes from Rust's Unicode scalar values.
The example puts an accented character before the error. Its first byte
is 41 and its column is 22 on Linux and 21 on Rust. These drivers report
a point. The matrix does not invent an end offset. Native and Rust codes
come from `oil.check.v1`. Wasm has only text with `--locations`, so
`codeSource: "matrix"` identifies the explicit `wasm.*` IDs assigned by
[verify.py](verify.py). A new message must be reviewed before mapping it.

Substitute `{source}`, `{output}` and `{target}` as whole arguments.
Always use a new output path. A null `checkArgs` means build checks the
source. A negative test requires `errorExit` and no output file. The
verifier also tests the separate build refusal path on drivers with a
checker. For runnable positive cases, initialize `files` in the working
directory and apply `env` overrides. Pass `args` and `stdin`. Compare
exit 0, `stdout` and `stderr` byte for byte. Strings encode as UTF-8,
including escaped NUL bytes. Omitted input, arguments, overrides, files
and stderr are empty. Missing `stdout` means build only. The Wasm
[Node host](../../tests/portable/run.mjs) supplies `oil.emit_byte` and
calls the module's `main` export.

## Verify or update

Run on Linux x64 or ARM64 with Bash, Python 3.9+, Node and the Rust
reference toolchain. Without `--rust PATH` the verifier uses
`cargo build --locked --offline --release --bin oil` in a temporary
target directory, which requires cached dependencies. Rust builds also
need a native C toolchain. The default Linux seed matches the host.

```sh
work=$(mktemp -d)
check=bootstrap/agent/capabilities/verify.py
python3 -IB "$check" --report "$work/hosts.json"
python3 -IB "$check" --target macos-x64 --report "$work/experimental.json"
```

Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to run the guest
compiler and programs. Set `WINE` to the Wine executable to run the PE
compiler and programs in a private temporary prefix. Otherwise those
targets are cross-built. Set any library paths required by the runners.
For a candidate build with both tools configured, require execution
and select fresh compilers explicitly.

```sh
python3 -IB "$check" "$host_seed" --guest-seed "$guest_seed" \
    --rust "$reference_cli" --require-runs --report "$work/candidate.json"
```

The default run covers shipping targets and Rust. Repeat `--target` to
select specific rows. Apple silicon uses a cross-compiler on Linux. With
an ARM64 host or `QEMU_AARCH64`, the [ARM64 adapter](../../targets/macos/verify_shared.py)
checks the signed images and runs the entry code with translated I/O.
On Linux x64, the optional Intel run uses its own [Linux adapter](../../targets/macos-x64/linux_harness.py).
On Linux ARM64 Intel is cross-built only. These adapters cannot verify
macOS startup or real Darwin I/O. Node execution provides no browser coverage.

The optional `oil.capabilities.run.v1` report records checkout HEAD,
seed and matrix hashes, driver arguments, compiler hash, execution mode,
each built image's SHA-256, the IDs that actually ran and all observed
diagnostics. Use a clean checkout to associate the run with a revision.
For a reviewed change to the baseline, generate a separate candidate
with `--record`. This explicit mode includes the experimental target,
disallows partial selection and never overwrites a file. Review changes
to both support and diagnostics before replacing the matrix.

```sh
python3 -IB "$check" --record "$work/matrix.json"
diff -u bootstrap/agent/capabilities/matrix.json "$work/matrix.json"
```
