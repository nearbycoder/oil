# Compact Oil as agent input

Across 15 programs (34 files), compact source took **117,629 o200k_base
tokens**, 25.77% fewer than the checked-in files. That comparison removes
comments as well as whitespace. To isolate layout, we ran the compact files
through the current [ofmt](../../../bootstrap/tools/ofmt/). Against this
comment-free, formatted text the reduction was **19.33%**. The second
encoding gave 25.52% and 18.90% respectively.

| Representation | Bytes | o200k_base | cl100k_base |
|---|---:|---:|---:|
| Original, as checked in | 514,245 | 158,460 | 158,702 |
| Formatted, ofmt on original | 566,406 | 163,897 | 164,130 |
| Compact, no line comments | 318,031 | 117,629 | 118,208 |
| Expanded, ofmt on compact | 482,761 | 145,809 | 145,749 |

The compiler and disk walker account for 85.64% of the original
`o200k_base` total. Giving each program equal weight, the median reduction
from original was 25.63%, ranging from 15.28% for the imported generic
records to 33.59% for the formatter. The [full tables](results.md) show
both encodings, bytes and paired timings for each program.

We encoded each UTF-8 file separately with tiktoken 0.14.0
`encode_ordinary`, counting imported files once per program. These are
source token counts under two specific encodings. A 38.16% drop in bytes
does not imply an equal drop in tokens. No model ran in this study.
It cannot estimate conversation bills, reasoning or output tokens, edit
success, retries or the value of the lost comments.

## What a compiler invocation costs

For the compiler's own source, each row gives two wall-time medians and
the median change across 61 pairs, with its 95% interval.

| Operation | Original ms | Compact ms | Paired change µs | Paired change % |
|---|---:|---:|---:|---:|
| Check JSON | 6.0107 | 5.7608 | −238.95 [−283.93, −195.59] | −4.04 [−4.77, −3.28] |
| Build Linux x64 | 5.9718 | 5.7467 | −236.03 [−270.03, −195.58] | −3.87 [−4.27, −3.24] |
| Build Linux ARM64 | 5.9377 | 5.7230 | −237.32 [−257.19, −180.51] | −3.87 [−4.28, −3.11] |

**Expanding the compact compiler with ofmt took 11.0118 ms** at the
median. A tool that formats the full file on each edit pays more for
that operation alone than the observed time difference on a single
build. Even the smaller mixed option example took 0.2713 ms to expand.
Its x64 build changed by −2.07 µs [−7.75, +4.16]. We measured formatting
separately. Python compaction, mapping edits back, recovering comments
and model inference are outside the timing study.

Across 45 check and build jobs, 17 paired percentage intervals favored
compact over original and 28 included zero. Against expanded, 14 favored
compact and 31 included zero. Against formatted, 13 favored compact,
31 included zero and one favored formatted. That exception was the
small signed ARM64 build, +1.61% [+0.02, +3.48] for compact. Small
differences on this shared host are uncertain. No application runtime
speedup follows from these measurements.

## Source and fidelity controls

[study.py](study.py) reads the Linux seeds, manifest, formatter sources
and fixtures from local Git commit `3f0246f0223bcce8ee809bfb0126473e4d7097ea`.
The four programs from [source_cost.py](../source_cost.py) use that
revision too. We added the formatter itself, mixed and nested options,
generic functions and imported records, a diamond import with constants,
slice aliases, callbacks, signed division, signed field guards with a
wildcard and the eight-file signed decimal refund. The [report](raw.json)
gives each file's hash, the exact root arguments, Oil counts, image
hashes and failure locations.

* The compact projection uses the earlier study's rewrite with an empty
  name map. It removes line comments, retains a final LF and keeps names
  and literal spellings. It uses the formatter suite's independent
  [lexer](../../../bootstrap/tools/ofmt/tests/corpus.py) to keep operator
  boundaries. This corpus transform is local to the benchmark. The pinned
  formatter supplies the two formatted layouts at its default width of 96.
* **A successful build can hide token drift.** The old rewrite alone joins
  `> =` into `>=` in two typed bindings in
  [interleave.oil](../../../bootstrap/tests/option/pass/interleave.oil).
  The x64 seed accepted it and emitted identical images for both targets,
  yet Oil counted 515 tokens instead of 517. Replay checks this negative
  control separately. The timed compact file retains both spaces and all
  517 tokens.
* Each file must preserve its sequence of non-comment tokens. Both formatter
  binaries must produce identical text, formatting must be idempotent,
  and compacting either formatted output must reproduce the compact bytes.
  Expanding cannot recover deleted comments or original source positions.
* Both Linux compilers, x64 native and ARM64 under QEMU, must agree on
  successful checks across all layouts apart from source and host image
  sizes, which are checked independently. Both build every layout for both
  targets. All 30 program/target images passed ELF checks and matched byte
  for byte across layouts and compiler hosts. The compiler reproduced the
  two manifest-checked seeds, and the formatter reproduced both binaries
  used in the test. For each other image we checked stdout on the target,
  including telemetry's request sample and a version-only smoke test for odu.
* Thirteen rejection cases cover options, generic calls and records,
  updates, guard proofs, an imported field, a callback effect, signed
  division and overflow, and the otherwise accepted alias program under
  `--strict-borrows`. Both compilers must exit 2 and agree on the diagnostic
  code, message, file and offending token including its ordinal. Every
  original byte offset moved under compaction. We recompute line, byte
  column and combined offset per layout. For instance the imported
  `missing` moves from byte 101 to 89 in `boxes.oil` and from 531 to 447
  in the combined source. On each target both plain and `--map` builds
  must fail at the reported offset and leave neither image nor map.
  These cases are syntactically formattable. The study makes no claim
  about malformed input that the formatter itself refuses.

## Timing design

Only the native Linux x64 seed was timed. It ran `check --json FILES...`
and `build FILES... -o image --target TARGET` in fresh processes with
empty environments. ARM64 times measure cross-compilation. Each build
started without an output file. Timings include startup, input and output
through process exit. Every check report, image and formatter output,
including warmups, had to match preflight bytes outside the timer.
For the separate expansion job we summed one fresh x64 ofmt process per
file, including stdin and stdout pipes, within each round.

We shuffled the 60 jobs and then the four layouts within each compiler
job with Python seed 7107. Each raw row lists the job, execution order
(`o`, `f`, `c`, `e` in the table's layout order) and nanoseconds in that
order. The first two rounds are warmups. All 61 subsequent rounds count.
Within each job and round we subtract the reference time from compact
and separately calculate 100 times that difference divided by the
reference. The tables give medians of these paired values. The sign-test
interval uses ranks 23 and 39 of 61, assuming independent rounds with
a common median. Coverage is per comparison, without a multiple-test
correction. The three comparisons share the same compact samples.

The shared AMD Ryzen AI Max+ 395 host used logical CPU 10 (sibling 26),
Btrfs and warm caches. One-minute load moved from 5.93 to 6.25. There
was no CPU isolation or frequency lock. QEMU AArch64 11.1.4 ran only
outside the timed rounds.

## Check or repeat offline

From the repository root with Python 3.11+, verify the fixed evidence
digest, job schedule, warmups, timings and regenerated tables. These
commands use the standard library and repository helpers.

```sh
python3 -B -m bench.agent.format-cost.check
python3 -B -m bench.agent.format-cost.check --json
```

The unit tests use tiktoken through the original rewrite module. For full
replay or collection use Linux x64, Git with the pin available locally,
an executable temporary directory, cached tiktoken 0.14.0 and both cached
vocabularies. The runner blocks vocabulary downloads. Use
`TIKTOKEN_CACHE_DIR` for a nondefault cache. Put `qemu-aarch64` on PATH or
set `QEMU_AARCH64` to its executable and `LD_LIBRARY_PATH` if needed.
Replay repeats tokenization and all correctness checks without retiming.
Collection requires logical CPU 10, GNU stat and a new output path.

```sh
format_cost_python() {
    uv run --offline --no-project --with tiktoken==0.14.0 python -B "$@"
}
format_cost_python -m unittest bench.agent.format-cost.test_study
format_cost_python -m bench.agent.format-cost.check --replay
d=$(mktemp -d)
format_cost_python -m bench.agent.format-cost.study "$d/raw.json"
python3 -B -m bench.agent.format-cost.check --markdown "$d/raw.json" > "$d/results.md"
```
