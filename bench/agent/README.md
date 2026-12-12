# Oil authoring experiments

The [agent review](../../docs/agent-review.md) covers task success,
silent failures and source cost. A shorter input can still lead an agent
to write a worse program.

## First attempts with only the guide

Eight fresh agent contexts each worked in their own directory. Four read
the [previous guide](https://github.com/nearbycoder/oil/blob/e3054759d8b0ba52b401adb38fde8b24b86e8359/llms.txt)
and four read the [split guide](https://github.com/nearbycoder/oil/blob/545b260/llms.txt).
Each saw one task, the repository location and instructions to use the
Linux seed. The first draft had to be saved before running the checker.
After that the agent could read other project documentation. The same
task instructions were used in the second pass with fresh contexts.

| Task | Previous first check | Revised first check | Behavior checked |
|---|---|---|---|
| Guarded mean | Passed | Passed | Integer quotient and zero divisor |
| Parse one digit | Unknown function | Passed | One digit and one invalid byte |
| Borrowed binary input | Invalid arguments | Passed | NUL, EOF and a read capped at eight bytes |
| Imported record variant | Wrong enum in match | Passed | Two coordinates and an end message |

All three initial failures were repaired on check two. The [saved drafts](drafts.json)
include the failures, their repairs, the revised-guide drafts and hashes of
the seed and guides. The [replay](replay.py) checks the recorded failures
and executes the accepted programs with fixed expected output. From the
repository root run

```sh
python3 -IB bench/agent/replay.py
python3 -IB bench/agent/replay.py --seed bootstrap/seeds/oil-linux-arm64 --emulator qemu-aarch64
```

Replay verifies the recorded artifacts. It cannot predict future agent success.
This was a small development exercise with one trial per task per guide.
The guide was edited after observing the first four attempts.
Use new, hidden tasks for any release decision.

## Diagnostic and behavioral probes

On Linux x64, run these commands from the repository root.

```sh
cargo build --locked --release
python3 -IB bench/agent/probes.py
```

The [probe runner](probes.py) compares calls from the reference vocabulary
that take only bool, u64 or bytes and return one of those types or result.
It also checks four malformed inputs on both compilers. It uses temporary
copies to run the telemetry field swap, alias mutation, ignored error,
early return and test rename examples with the Linux seed. It prints
observations as JSON. Future fixes should change these observations,
so they are separate from the regression suite.

## Source representation

[Raw samples](source-cost.json) come from [this runner](source_cost.py).
All four programs used the same Linux x64 compiler and sources from
`e305475`. Each edited form had to keep the Oil token count and generate a
byte-identical executable at every build. That also fixes the runtime
instructions. No application runtime improvement follows from this test.

| Program | Original tokens | Compact | Short names | Opaque IDs | Original build | Compact build |
|---|---:|---:|---:|---:|---:|---:|
| Reading loop | 359 | 267 | 268 | 303 | 0.493 ms | 0.491 ms |
| Telemetry | 1,628 | 1,256 | 1,259 | 1,463 | 0.840 ms | 0.811 ms |
| odu | 29,868 | 20,915 | 20,245 | 25,658 | 4.462 ms | 4.127 ms |
| Oil compiler | 77,848 | 62,343 | 63,790 | 84,991 | 7.620 ms | 7.021 ms |

Each file was encoded independently with tiktoken 0.14.0. The table uses
`o200k_base`. The raw report also includes `cl100k_base`. Both are proxies.
There is no assertion that a particular model uses either encoding or
that these counts represent complete billed conversations.

* Compact removes line comments and unneeded whitespace on these inputs.
  It retains all function names and string literals. This test rewrites a
  fixed corpus and does not implement a production source formatter.
* Short names additionally replace non-main function identifiers with a
  deterministic sequence of unused short names such as `za` and `zb`.
* Opaque IDs instead replace the same identifiers with `z` and twelve hex
  digits from a name hash. Neither naming scheme changes locals or fields.

The combined source totals for the four programs were 109,703, 84,781,
85,562 and 112,415 tokens. The two large programs dominate that sum. In
particular, the compiler contains long literal machine instruction
sequences. Short names improved its build time again to 6.835 ms but
increased the model input by 1,447 tokens relative to compact source.
The cost of producing a projection, mapping edits back and retaining
necessary documentation is excluded.

The runner pinned processes to logical CPU 8 on a shared Linux x64
host. It shuffled the four forms within each round, discarded two warmups
and recorded 31 complete builds per form. Durations include process
startup and file I/O. Hashing, tokenization and source rewriting were
outside the timer. Treat small differences cautiously.

Only this optional analysis uses tiktoken. To repeat, run from the root
with an available CPU number and the pinned commit in Git history.

```sh
uv run --no-project --with tiktoken==0.14.0 python bench/agent/source_cost.py --core 8 > /tmp/oil-source-cost.json
```
