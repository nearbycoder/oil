# Paired freestanding command study

[run.py](run.py) compares five Linux x64 Oil commands across two trusted local
commits. Each workload also runs through its native command. The runner
reads local Git objects, creates fixtures and executables under a temporary
directory and writes JSON to stdout. It never downloads tools or switches
the checkout.

## Reproduce

Use Python 3.11+, Git, GNU coreutils, fd, ripgrep, GNU awk and jq. Choose an
available logical CPU and an executable temporary filesystem with at least
128 MiB free. Run timing studies one at a time on a quiet host. From the
repository root, the following command compares the version before the
changes with the commit containing all five optimizations.

```sh
python3 -B -m bench.agent.commands.run --before 07b14d6 --after cfef96e \
  --core 9 --runs 31 > /tmp/oil-commands.json
```

The baseline defaults to `07b14d6`. Supply `--after` explicitly. Both revisions
must be trusted because their compilers and program outputs will execute
locally. Set `TMPDIR` before invoking the command to select a filesystem.
Disk usage and traversal timings can differ substantially between tmpfs
and disk. Use `--runs 1` for a smoke check. The unit tests below need
neither a benchmark run nor installed reference programs.

```sh
python3 -B -m unittest bench.agent.commands.test_run
```

Native commands come from the system search path, falling back to
`PATH` if absent. To include Blood tools, place local executables on
`PATH` or pass `--blood-dir DIR` to search only that directory for them.
The runner checks each executable's SHA-256 against the corresponding
[pinned binary](../../results/freestanding.json) before running it. A
candidate must also pass the exact workload once before admission. The
report records missing, unverified or incompatible candidates in
`blood_skip`. Every measured participant must pass every subsequent run.

## Matched workloads

| Oil | Native | Arguments | Expected result |
|---|---|---|---|
| ofd | fd | `-j 1 -H -I -t f -g '*.rs' .` | 4,096 paths, each exactly once |
| ogrep | rg | `-Eutf-8 -Fc needle` | 150 matching lines |
| oawk | awk | `'{s+=$3} END{print s}'` | 74,925,000 printed without commas |
| ojq | jq | `.ok` | 150,000 lines cycling through true, false and null |
| odu | du | `-skl --exclude='*.r?' .` | Allocated KiB excluding .rs and .rb files |

Both filesystem jobs use the same 128 directories of 128 regular files,
each 4,096 bytes. The tree digest covers each LF-terminated relative path
including its `./` prefix followed by the file contents, in creation order.
File contents are SHAKE-256 output seeded by that path. The runner syncs
the tree and independently sums retained `st_blocks`, counting the root and
all directories, and checks allocation again after timing. Blood's bdu
uses `-j 1 -skl --exclude '*.r?' .` for the same work.

The other jobs read separate regular files on stdin, each with 150,000
rows. The UTF-8 source includes occasional accented text. The table mixes
tabs and spaces with leading whitespace. JSON lines contain an integer ID
and a boolean or null. The generator computes each oracle independently.
The runner requires zero exit status, empty stderr and exact stdout on
every invocation. Only file discovery allows reordering. Sorting complete
LF-delimited records preserves duplicates and rejects a missing final LF.

## Reading a report

For each revision, the runner verifies the Linux x64 seed against that
commit's manifest, rebuilds the compiler byte-for-byte, builds the
[ordered sources](../../freestanding.py) and checks each freestanding ELF
image. The report includes full commit IDs, compiler and source hashes,
executable sizes and hashes, commands, versions, fixture identities,
output hashes, host information, load averages and the full run order.

Each round shuffles workloads, the two Oil revisions within a pair, and
the position of the pair relative to the reference commands. The two Oil
processes always run consecutively. The runner and child processes share
one logical CPU. Each fresh process runs in the fixture tree with only
`LC_ALL=C` and `TZ=UTC`. The wall clock covers launch, execution, pipe
collection and exit. Input opening, output verification and sorting are
outside the timer. This differs from the [general CLI series](../../README.md),
which redirects timed stdout to the null device. Compare values within
this study.

`results` is keyed by Oil tool. Each row's `tools` contains `before`,
`after`, the native command name and any qualifying Blood command name.
Each participant records two discarded `warmups_ns`, all `samples_ns` in
round order and `median_ms`. The `paired_after_minus_before` summary uses
the [two-sided 95% sign-test interval](../../gaps.py) for the median
within-round difference. Negative differences and wins favor the update.
Fewer than six pairs yield a null interval. Intervals assume independent
rounds with a common median and apply to each workload separately. Host
load, filesystem state and process scheduling can affect the results.
