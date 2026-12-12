# When does reusing checked Oil bodies save time?

Changing one digit in a function reduced median paired response time by
**70.7% for Levenshtein** and **60.2% for `opaste`** compared with the
earlier persistent checker. Both edits preserved token positions and
skipped all but one body. On the two-function smoke program, skipping
one body gave no clear improvement. Adding a digit forced a full check
and took longer on all four inputs.

The [raw measurements](linux-x64.json) cover 61 rounds per program on
one Linux x64 host. Each row below shows median response time in
microseconds. **Fresh** launches `oil check --json` for each request.
**Earlier** and **Reuse** each start one `ocheck` process per six-request
session. Only Reuse runs with `--stats`. The percentage compares Reuse
with Earlier within each round. Negative values favor Reuse. Brackets
give the 95% interval for the median paired change.

## One literal edit with the same width

| Program | Bodies skipped | Fresh | Earlier | Reuse | Paired change in % |
|---|---:|---:|---:|---:|---:|
| Smoke | 1/2 | 180 | 38 | 39 | +1.2 [−0.8, +2.2] |
| Levenshtein | 11/12 | 482 | 312 | 91 | −70.7 [−71.0, −70.6] |
| `opaste` | 27/28 | 479 | 305 | 121 | −60.2 [−60.5, −60.0] |
| Packet decoder | 0/4 | 223 | 60 | 64 | +7.1 [+5.6, +8.6] |

For the two larger eligible programs, Reuse won all 61 rounds each.
The packet decoder uses a record, enum and borrowed slices, which make
the whole program ineligible. Every frame still sends and lexes the full
source, including when every body is skipped.

## All six requests

Each cell gives **Fresh / Earlier / Reuse** in microseconds.

| Request | Smoke | Levenshtein | `opaste` | Packet decoder |
|---|---:|---:|---:|---:|
| Cold | 214 / 224 / 234 | 534 / 545 / 569 | 531 / 526 / 561 | 260 / 269 / 275 |
| Repeat | 188 / 43 / 40 | 495 / 323 / 92 | 492 / 311 / 109 | 229 / 65 / 80 |
| Edit | 180 / 38 / 39 | 482 / 312 / 91 | 479 / 305 / 121 | 223 / 60 / 64 |
| Resize | 181 / 37 / 44 | 478 / 309 / 337 | 476 / 302 / 333 | 217 / 58 / 62 |
| Error | 193 / 140 / 160 | 474 / 406 / 560 | 521 / 429 / 429 | 223 / 159 / 171 |
| Repair | 179 / 38 / 46 | 475 / 413 / 452 | 475 / 408 / 458 | 215 / 64 / 67 |

Compute the six-response total within each round before taking its median.

| Program | Fresh µs | Earlier µs | Reuse µs | Change vs. Earlier in % | Change vs. Fresh in % |
|---|---:|---:|---:|---:|---:|
| Smoke | 1,150 | 569 | 595 | +6.4 [+2.0, +10.5] | −48.7 [−50.7, −46.9] |
| Levenshtein | 2,955 | 2,312 | 2,114 | −8.4 [−9.4, −7.0] | −28.6 [−29.2, −27.7] |
| `opaste` | 3,000 | 2,285 | 2,014 | −11.8 [−12.3, −11.2] | −33.0 [−33.8, −32.5] |
| Packet decoder | 1,391 | 759 | 770 | +5.0 [−0.2, +8.2] | −45.3 [−46.9, −43.7] |

Cold requests cost 2.2–7.0% more than Earlier. Resize cost 5.9–16.0%
more. The Levenshtein error was the most expensive regression at
**+38.4% [+37.1, +39.5]**. A zero divisor preserves the token layout,
so the new checker can attempt reuse and then retry the full check to
preserve diagnostic order. Error responses have no reuse counter. A
subsequent repair always rechecks every body. Work to reset the checker
can fall on either side of a response boundary.

## Inputs and correctness

The [runner](run.py) reads two local Git revisions. Earlier uses
`6768d6b2906e310f4fa6a7988e3f15abaa4368bc`. Reuse uses
`8892c1904f8ae44b7badb52e7d174c4edc550561`. The Linux x64 compiler
source, seed, timing client and four inputs must be identical between
revisions. A fresh build must reproduce the manifest-checked seed.
The report includes source and binary SHA-256 hashes, each exact fresh
JSON line and the expected skipped count verified on every request.
The measurements apply to these pinned versions. Later compiler and
checker changes require a new run to measure their effect.

Cold checks the original file. Repeat resends it unchanged, skipping
2, 12, 28 and 0 bodies respectively. Edit changes one literal without
changing its width. Resize adds one digit. Error breaks the resized
source. Repair restores the resized source byte for byte.

| Input | Original → edit → resize | Error |
|---|---|---|
| [Smoke](../../../bootstrap/smoke.oil) | Cost multiplier 7 → 8 → 18 | Misspell `print` |
| [Levenshtein](../../levenshtein/oil/main.oil) | Algorithm threshold 8 → 9 → 10 | Divide the pair count by zero |
| [opaste](../../../bootstrap/tools/opaste/main.oil) | Delimiter limit 8192 → 4096 → 16384 | Misspell `op_parallel` |
| [Packet decoder](../../../bootstrap/tests/portable/packet.oil) | Packet byte 42 → 43 → 143 | Pass a slice to `report` |

Both pinned checker test suites ran before timing. The newer suite
checked 910 consecutive responses and 144 edits in both modes. The
runner also checked all four sequences with the new checker in default
mode. All 4,392 measured responses matched the seed byte for byte after
changing only the expected success counter for `--stats`. Error responses
had to match exactly, including filename, byte position and message.
The benchmark never executes the edited applications. The source changes
exercise type checking and make no claim about application behavior.

## Method and limits

The client and children ran on logical CPU 27 of a shared AMD Ryzen AI
Max+ 395 with tmpfs scratch files. The CPU was idle in the one-second
sample before measurement. CPU 11 shares its physical core. Neither was
reserved. The runner shuffled program order and all three sessions per
program within each round using seed 73547. Each session kept the
six requests in order. Two warmup rounds preceded 61 measured rounds.
All warmups and samples remain in `samples_ns`, one six-value array per
round in the order shown above.

The [timing client](../changes/run.py) measures launch through the first
complete response line, then line to line with no intentional delay.
Each fresh check gets a new launch. Timing includes file reads or framed
pipe transport and excludes preparing inputs, validation and shutdown.
Cold means a new process with ordinary OS file caching. These figures
include the new checker's statistics reporting. The three-way comparison
separates keeping a process alive from the added reuse machinery.

The [paired analysis](../regression/compare.py) takes the median of
`100 × (Reuse − baseline) / baseline`. The sign-test interval uses the
23rd and 39th ordered changes. Coverage assumes independent rounds with
a common median and applies separately to each comparison. Scheduling,
the chosen edits, session length and the fraction of eligible requests
can all change the result. This study covers only single-file checks.

## Reproduce

Run from the repository root with Python 3.11+, Git and both pinned
revisions available locally. The first two commands check the saved
samples and source identities without executing Oil. In the analysis
output, `fresh` and `before` name the baselines for each comparison.

```sh
python3 -B -m bench.agent.body-reuse.run
python3 -B -m unittest bench.agent.body-reuse.test_run
```

Replay and timing require Linux x64, Bash, GNU stat and an executable
temporary filesystem. Replay rebuilds both checkers, verifies the
source, binary and protocol records, and repeats the six requests on
each program. To measure again, use an available CPU and a new output
path. This example assumes `/tmp` is tmpfs.

```sh
export TMPDIR=/tmp
python3 -B -m bench.agent.body-reuse.run --replay
d=$(mktemp -d)
python3 -B -m bench.agent.body-reuse.run --measure --core 27 "$d/checks.json"
python3 -B -m bench.agent.body-reuse.run --replay "$d/checks.json"
```
