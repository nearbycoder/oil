# Four checks in one process

Across three single-file programs, keeping [ocheck](../../../bootstrap/tools/ocheck/)
open reduced the median sum of four response times by **26–40%**.
The first response alone varied by program. For the smallest input
it took 6.7% longer. Every request rechecked the whole source. The checker
keeps a process alive and can reuse its initialized runtime and builtins.
Every successful response reported `reused: 0`.

The table gives median wall time in **microseconds** on one shared Linux
x64 host. Each cell lists fresh `oil check --json` / `ocheck`. The final
column sums each round's four latencies before taking the median.

| Program | First check | Valid edit | Invalid edit | Repair | Four responses |
|---|---:|---:|---:|---:|---:|
| Smoke | 238 / 254 | 229 / 62 | 239 / 189 | 215 / 42 | 938 / 572 |
| Packet decoder | 290 / 292 | 275 / 72 | 269 / 179 | 264 / 69 | 1,123 / 677 |
| opaste | 578 / 561 | 561 / 334 | 587 / 484 | 550 / 315 | 2,299 / 1,696 |

The persistent checker returned the four responses sooner in all 93
paired sessions. Its first response for the packet decoder was too close
to distinguish in this run. See [the raw report](linux-x64.json) for the
individual samples, matched JSON, source hashes, run order and paired
intervals. These results describe local response latency for three
specific inputs. They do not establish a speedup for builds, multiple
files, or declaration-level incremental checking.

## Reproduce

Use Linux x64, Python 3.11+, Bash, Git, an executable temporary directory
and a local copy of commit `048f3c538ccd790daed0a18ab886b20e1542025e`.
Run from the repository root. Choose an available logical CPU if 16 is
unavailable.

```sh
python3 -B -m bench.agent.changes.run --core 16 --runs 31 > /tmp/oil-changes.json
```

[The runner](run.py) reads the pinned compiler, Linux x64 seed, checker
and fixtures with `git archive`. It verifies the seed against its manifest
and rebuilds a byte-identical one-shot compiler. Both tools use this same
compiler revision. Before timing, the pinned [checker tests](../../../bootstrap/tools/ocheck/verify.py)
compare 725 consecutive responses with fresh checks. They exercise empty
and 65,536-byte requests, fragmented writes, source errors, and recovery.
Truncated headers, truncated bodies and lengths above 65,536 bytes must
exit with status 2 and no response for the broken frame.

Each session starts with the original file. The second request applies a
valid edit. The third introduces a diagnostic. The fourth undoes just that
mistake, restoring the exact second input.

| Pinned source under bootstrap | Valid change | Error |
|---|---|---|
| `smoke.oil` | Add one to the computed cost | Misspell `print` |
| `tests/portable/packet.oil` | Subtract one from a packet byte | Pass a slice where a result is expected |
| `tools/opaste/main.oil` | Halve both 65,536-byte read sizes | Omit a closing parenthesis |

For each version a fresh seed check supplies the exact expected stdout,
with `edit.oil` as the diagnostic path. Every timed response must match
those bytes, including diagnostic positions. A fresh check must exit
with 0 on success and 2 on a source error. The persistent checker must
exit with 0 after the client closes stdin. Extra output or any stderr
fails the run.

## Timing boundaries

The client and child processes shared logical CPU 16 on an AMD Ryzen AI
Max+ 395. Each round shuffled the three programs and then shuffled the
order of the two four-check sessions within each pair. Two warmup rounds
preceded 31 measured rounds. Cold means a new process with ordinary OS
file caching. The runner never flushes the page cache.

- Each one-shot timer starts before process launch with the input file
  already written and ends at receipt of the complete JSON line.
- The first persistent timer starts before launch. Each subsequent timer
  runs from the previous complete line to the next. The client writes a
  prepared four-byte little-endian length and source, flushes the pipe
  and reads one line before sending the next request.
- These times include process launch when applicable, file reads or
  frame transfer, checking and receiving the response. They exclude
  file preparation, frame construction, response validation and waiting
  for process shutdown. The checker resets after a response. Scheduling
  can charge that work to either adjacent request, especially after an
  error. Read diagnostic and repair timings together.

The first two entries in each nanosecond array and in `order` are the
warmups. The [paired comparison](../../gaps.py) reports the median of
within-round differences in milliseconds and a two-sided 95% sign-test
interval. Negative differences favor `ocheck`. Each interval treats rounds
as independent samples and applies only to that comparison.
