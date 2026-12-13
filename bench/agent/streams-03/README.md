# PERF-3 · Stream and source-tree comparisons

All five programs per workload agreed on stdout and exit status for **14 timed
workloads and five error or no-result controls**. Two more AWK cases have
different contracts and stayed out of the timings. Both runs checked every
launch, including warmups.

On these ten full workloads, optimized Oil beat the native program on nine
and Blood on four in **both** runs. Repeated JSON shapes and a new unsigned
CSV column retained the wins against both peers. Changing JSON shapes and
numeric spellings exposed losses. The [full results](results.md) include
the four small startup controls, all order splits, uncertainty, build costs,
peak memory and artifact sizes.

Each cell gives the median paired wall difference in ms for run 1 / run 2.
Negative values favor optimized Oil. A dagger marks an individual 95% sign
interval that included zero.

| Task | vs scalar Oil | vs Blood | vs native |
|---|---:|---:|---:|
| latency | −13.477 / −18.128 | −3.014 / −3.829 | −9.517 / −12.307 |
| delay | −10.338 / −14.379 | −3.480 / −4.458 | −7.296 / −9.484 |
| platform | −0.038 / −0.058† | +4.897 / +6.370 | +1.158 / +1.586 |
| label | −2.371 / −2.704 | +3.662 / +4.768 | −1.596 / −1.926 |
| column4 | −13.638 / −18.215 | −0.378 / −0.506 | −3.514 / −4.458 |
| numeric | −8.338 / −10.131 | +1.707 / +2.124 | −0.502 / −0.602 |
| ragged | −10.756 / −13.051 | +1.959 / +2.381 | −0.305 / −0.331 |
| prefix | −13.779 / −17.558 | +0.159 / +0.146 | −1.686 / −2.127 |
| counts | −26.367 / −34.009 | +1.387 / +1.838 | −1.514 / −1.740 |
| extension | −0.111† / −0.147 | −0.183 / −0.341 | −2.825 / −3.558 |

**The release and current optimized images are byte-identical.** Their
separate launches provide a check on timing variation. Even identical
`ojq` images differed by 0.708 and 0.260 ms on `platform`, more than
either measured gap to scalar Oil. Treat that scalar comparison as
unresolved. On `extension`, optimized Oil lost to scalar when launched
earlier and won when launched later in both runs. The one-record
`start-jq` control lost to scalar by 3.9 and 4.8 µs. The large gains on
`latency`, `delay` and all four AWK streams held in both launch orders.

## Inputs and controls

The [generator](cases.py) uses deterministic data outside the
[release suite](../perf-baseline/). The [plan](plan.json) records each
argument array, input identity, output length, digest and expected exit.
The timed streams end without a final LF.

* **ojq** compares `.latency_us >= 417` on 16,384 objects and
  `.route.delay >= 2.5` on 12,288 nested records with fractions, signed
  zero and exponents. Two queries share 8,192 irregular objects.
  `.platform == 17` encounters missing, null, string and duplicate keys.
  `.stop.label` emits raw strings with escapes and UTF-8, or null.
  Records include reordered fields and tokens over 64 KiB. Python JSON
  decoding with decimal fractions supplies the answers.
* **oawk** uses `-F,` on unquoted fields. `column4` tests `$4 >= 80`
  on 32,768 rows. `numeric` tests `$2 >= 95` on 16,384 rows with signs,
  fractions, leading zeros, whitespace and exponents. `ragged` uses that
  filter on 16,384 rows with empty and missing fields, blank records,
  numeric prefixes, text and variable padding past 64 KiB. `prefix`
  changes the test to `$2+0 >= 95` on the very same bytes. The independent
  oracle uses decimal comparisons for numbers, C-locale string order for
  other plain fields and numeric prefixes or zero for explicit coercion.
  The two ragged outputs differ by 16,773 bytes.
* **ogrep and ofd** walk all 2,591 tracked `.oil`, `.py`, `.sh` and
  `.md` files under `bootstrap/` at the measured revision, 13,845,341
  source bytes. A single worker counts lines containing literal `needs {`
  per file (1,273 matching files) or lists all 1,665 Oil files by
  extension. Python counts each matching line once and checks names.
  Only tree output permits reordered lines. Sorting preserves duplicates,
  paths, counts and the final LF. The tree digest covers a compact JSON
  list of relative path, byte count and SHA-256 triples in path order.
* **Startup controls** use the same queries on a single JSON object,
  CSV row or one-file tree. They include minimal work and are reported
  separately. No startup estimate was subtracted from larger workloads.

Preflight and postflight also run these untimed cases. Each run stores
the exact stderr texts. A required diagnostic must be present, and all
ordinary successes, misses and false results require empty stderr.

| Case | Required behavior |
|---|---|
| bad-tail | Exit 5 with a diagnostic. Emit the 32 valid results only, even though the malformed document's predicate is false. |
| false-last | With `-e`, emit 32 true results and a final false, exit 1. |
| empty | With `-e`, emit nothing and exit 4. |
| no-counts, no-files | No search hits and no matching paths in quiet mode respectively. Empty stdout and exit 1. |
| bad-script (unsupported) | Invalid AWK syntax. All diagnose and emit nothing. Oil and GNU awk exit 1, bawk exits 2. |
| oversized (unsupported) | The selected row exceeds Oil's 1 MiB record limit. All three Oil builds diagnose, emit nothing and exit 2. bawk and GNU awk print `row x` with LF and exit 0. |

## Builds and measurement

The [collector](run.py) takes local Git objects from tag `v0.2.0`
(`7f8c078f3cdfca4fc3184e1ba5fbecab2998840d`) and
`242765562d7962ede8e498309593a8407053fd73`. It checks the Linux x64
[release seed](../../../docs/releases/v0.2.0.md), manifest and ordered
sources against PERF-1. Each compiler builds `bootstrap/oil.oil` twice,
using the first stage for the second build and requiring identical images.
The current compiler SHA-256 is
`e595e0c9cd0ce5132713349e077a7470ae0c1c3165b08ab4a5da3bad16715ef0`.
Compiler builds use default flags. Every command passes
`check --json --all --must-use --strict-borrows` and
`build --must-use --strict-borrows` on the default `linux-x64` target.

| Side | Executables |
|---|---|
| R | Strict tagged release, rebuilt and checked against the release images |
| S | Current strict build with a single fast-path guard disabled per tool in temporary sources |
| O | Current unmodified strict build, also checked against the release images |
| B | bjq 0.1.1, bawk 0.1.1, bgrep 0.1.7, bfd 0.1.2 |
| N | jq 1.8.2, GNU Awk 5.4.1, ripgrep 16.0.0 revision 669cb4c755, fd 10.5.0 |

Scalar here means ordinary per-record JSON evaluation, interpreted AWK
filters, bytewise literal counting and per-entry directory filtering.
These are tool-level fallbacks. They retain shared runtime primitives and
the same compiler backend. The [four guard edits](run.py) require a
unique source match. The plan includes the modified source and image
hashes. The checkout stays unchanged.

For each fresh build, the [runner](inside.py) checks all R and S cases,
then B, N and O before timing. Each of [run 1](run-1.json) and
[run 2](run-2.json) uses two reverse-order warmups and 120 shuffled
rounds, with every five-way permutation once per task. The five launches
for a task are adjacent. Seeds are 73547 and 868660. The two runs retain
16,800 measured launches, 280 warmups and 420 direct parity checks.

The [release meter](../../meter.c) measures fork through wait, including
startup and I/O. The runner redirects stdout into a new memory-backed
file per launch and compares the bytes after timing. It accepts only the
meter's timing line on stderr and a normal zero exit. Each trial stores
the task, launch order and one array per side in that order, containing
wall ns, CPU ns, peak RSS KiB, exit and checked stdout SHA-256.
The paired intervals use sorted differences at ranks 49 and 72 of 120,
assuming independent pairs with a common median. There is no adjustment
for multiple comparisons. No losses or outliers were discarded.

Both runs used warm tmpfs inputs in a read-only Bubblewrap namespace on
a shared AMD Ryzen AI Max+ 395, Linux x64 CPU 14, sibling 30, powersave
governor. Other work could run on the host, including a brief first-run
audit on CPU 14 during run 2. Load and launch order can affect even
identical executables. These measurements cover this host and these
inputs only. The release campaign used a different output sink.

## Reproduce offline

Run from the repository root with Python 3.11+. The default audit needs
neither Git history nor local peer executables. It checks the pinned
plan, both schedules, all samples and exit/output evidence. A replay
can verify reproducibility of the builds and answers. Past durations
cannot be authenticated by replay.

```bash
set -euo pipefail
d=bench/agent/streams-03
m=bench.agent.streams-03
(cd "$d" && sha256sum -c SHA256SUMS)
python3 -B -m unittest "$m.test_verify"
python3 -B -m "$m.verify" | diff -u "$d/results.md" -
```

For execution, use a Linux x64 checkout with the local tag and commit,
CPU 14, executable tmpfs, Git, Clang 23.1.3, GNU stat, Bubblewrap with
user namespaces and the [PERF-1 peer builds](../perf-baseline/).
Set `BLOOD_DIR` to the extracted Blood binaries and put the matching
native tools first on `PATH`. The collector verifies executable bytes
before running peers. It creates new paths and does no downloads.

```bash
export TMPDIR=/tmp
python3 -B -m "$m.run" "$BLOOD_DIR" --replay "$d"
out=$(mktemp -d)
python3 -B -m "$m.run" "$BLOOD_DIR" --collect "$out/pair"
python3 -B -m "$m.verify" --directory "$out/pair" > "$out/results.md"
```
