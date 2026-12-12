# Building Linux programs on Apple silicon

We ran three Oil compiler revisions directly on a shared Apple silicon
Mac running macOS 27.3. Each Mac seed built its own revision's Linux
compiler as a native Mach-O executable. Each resulting compiler reproduced
both checked-in Linux seeds byte for byte. The timed jobs then generated
Linux ELF images for x64 and ARM64 on the Mac. They measure compilation,
including process startup and file I/O. They do not measure how fast the
generated programs run.

[First run](raw.md) and [repeat](repeat.md) use the five named workloads
from the [Linux study](../recovery/), including the same 1,024 record
update functions. Every image matched its Linux-generated reference.
The two runs used the same shuffled order. Each has two warmup rounds and
61 measured rounds of ten jobs, with three builds per job.

* Against `1462112e`, the `90b6e9ec` records build targeting x64 took
  1.09% longer in the first run and 1.07% longer in the repeat. The
  first lower bound was barely above zero. The forward-call workload
  targeting x64 improved in both runs. For the remaining jobs, at least
  one interval included zero.
* Against `1e15b7d9`, no workload showed a statistically clear change
  in both runs. These are individual 95% sign intervals on within-round
  percentage changes. No correction for multiple comparisons was applied.
* Some build times fell into two distinct groups. For example, in run
  one, 31 of 61 compiler builds targeting ARM64 took over 10 ms with
  `90b6e9ec`, versus 26 with `1462112e`. This moved the separate medians
  far apart even though the median paired change was small. The study
  did not pin a core or control for other work on the machine. Both
  [raw](raw.json) and [repeat](repeat.json) observations include every
  sample in execution order. No cause is inferred from the timing alone.

## Reproduce

From a full local checkout on Linux with Git and Python 3.11 or later,
check the report hashes, input manifests, schedule, durations, output
tables and deliberate invalid reports. The test reads local Git objects.
It makes no connection to a Mac.

```sh
python3 -B -m unittest bench.agent.apple-build.test_run
python3 -B -m bench.agent.apple-build.run bench/agent/apple-build/raw.json
```

To collect fresh samples, choose a trusted Apple silicon host with
Python 3.9 or later, the system signing tools, tar and an existing SSH
connection. Inspect the pinned seeds and [runner](measure.py) before
execution. Use a new report path.

```sh
python3 -B -m bench.agent.apple-build.run --host "$MAC_HOST" fresh.json
```

The [local script](run.py) prepares the pinned seed binaries, compiler
sources, fixed inputs and plan in a temporary directory. The remote
script verifies the transfer hashes, checks code signatures and runs
the compilers with an empty environment. It validates each ELF digest
outside the timer, then removes the output. The SSH session removes its
temporary directory on exit. Only the timings, job and driver identities
and platform versions are returned. Hash checks can detect later drift
but cannot establish authenticity of a measurement on an untrusted host.
