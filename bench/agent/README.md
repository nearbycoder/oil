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
early return and test rename examples with the Linux seed. The same run
compares positional and labeled construction, reports detailed call errors,
ends a loan after failure and tests a rename against the saved suite. It prints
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

The optional token analyses use tiktoken. To repeat, run from the root
with an available CPU number and the pinned commit in Git history.

```sh
uv run --no-project --with tiktoken==0.14.0 python bench/agent/source_cost.py --core 8 > /tmp/oil-source-cost.json
```

## Context size

[context_cost.py](context_cost.py) compares the raw JSON from
`oindex --calls --impact` with the [oagent](../../bootstrap/tools/oagent/)
context helper's `--impact` response. Both tools must select the same
declarations in the same order, with identical IDs, kinds, names, distances
and source spans. Each compact response here includes the entire root
declaration. It omits per-call detail. For a call-site repair the larger
response may still be useful.

| Project | Query | Declarations | Full index tokens | Context tokens |
|---|---|---:|---:|---:|
| Stock | receipt | 4 | 1,265 | 301 |
| Stock | order | 5 | 1,461 | 361 |
| Frames | decode | 2 | 943 | 231 |
| Frames | validate | 6 | 2,428 | 533 |
| Compiler | lex | 3 | 4,078 | 332 |
| Compiler | field_index | 22 | 32,521 | 1,250 |
| Compiler | emit | 67 | 80,349 | 3,657 |

The [measurements](context-cost.json) include both tokenizers, tool and
input hashes and exact output sizes. The table uses `o200k_base`. Estimates
fell 75.3–96.2% per query. This excludes the outer driver report, snapshot
hash, prompts, follow-up queries and model output. It measures neither
successful edits nor billed token use. The compiler input is a direct
helper test outside a locked project. Repeat from the repository root.

```sh
uv run --no-project --with tiktoken==0.14.0 python bench/agent/context_cost.py
```

## Compiler speed

We compared the self-hosted Linux x64 compilers from
[839622d](https://github.com/nearbycoder/oil/tree/839622da20ecd6f2ff19231fa87e743e90fe5c65)
and [95d7351](https://github.com/nearbycoder/oil/tree/95d73514a1252f0464d1b56a6b6bf77b866a6ec6).
Both built the same source for each row. This includes the new parser,
record checks and diagnostics in the Oil input. The newer compiler reads
parser frames and tokens with fewer helper calls, checks the first byte
before comparing prefix keywords, and writes function descriptors directly.
All output bytes had to match before a timing could count.

| Input | Output CPU | Before (ms) | After (ms) | Median build time saved |
|---|---|---:|---:|---:|
| Oil compiler | x64 | 8.198 | 7.180 | 12.42% |
| Oil compiler | ARM64 | 7.926 | 6.900 | 12.94% |
| ojq | x64 | 20.646 | 17.164 | 16.86% |
| ojq | ARM64 | 19.802 | 16.284 | 17.77% |
| Crude gallery | x64 | 127.465 | 106.728 | 16.27% |
| Crude gallery | ARM64 | 121.980 | 100.816 | 17.35% |

The [applications](applications.json) used the [application runner](../compile-apps/)
with its pinned 77-scene Crude checkout and 31 pairs per row. The newer
compiler finished sooner in 186 of 186 pairs. The [synthetic cases](compiler.json)
use 61 pairs for each of four input shapes, two source orders and two
output CPUs. Median build times fell 16.93–20.38% and all 976 pairs
favored the newer compiler. Each of the 22 paired 95% intervals excluded
zero. Percentages compare unrounded medians. The reports give separate
paired differences and include all timed samples.

Both studies used logical CPU 8 on one shared Linux x64 machine, two
warmups and shuffled pairs of fresh processes. Timing covers build,
including startup and file I/O. We checked each synthetic program's
output outside the timer using native x64 or QEMU ARM64. Application
checks cover image bytes and architecture. These figures measure compilation
only. They give no comparison with Blood or evidence of a runtime speedup.

Use a free CPU number, a Linux x64 checkout at this revision, an ARM64
runner for the synthetic cases and a local Crude repo containing
[8675dda](https://github.com/nearbycoder/crude/tree/8675dda365e4e938fcdbba0887f872546142d05a).
The application runner only reads Git objects from Crude.

```sh
d=$(mktemp -d)
git show 839622d:bootstrap/seeds/oil-linux-x64 > "$d/before"
git show 95d7351:bootstrap/seeds/oil-linux-x64 > "$d/after"
chmod +x "$d/before" "$d/after"
python3 -B -m bench.sprint01.run compiler "$d/before" "$d/after" --core 8 --runs 61
python3 -B -m bench.compile-apps.run ../crude --core 8 --agent
```
