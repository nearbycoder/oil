# Record checking and construction cost

The original records build took **9.30% less time for x64 and 9.33%
less for ARM64** than at `1e15b7d9` in the [201-pair run](results.md).
Compared directly with `1462112e`, the reductions were 9.27% and 9.10%.
Every comparison used the same source and emitted the same executable
bytes for each target.

| Input and target | Change vs `1e15b7d9`, % [95%] | Change vs `1462112e`, % [95%] |
|---|---:|---:|
| Records x64 | −9.30 [−9.51, −9.13] | −9.27 [−9.46, −9.04] |
| Records ARM64 | −9.33 [−9.56, −9.21] | −9.10 [−9.23, −8.97] |
| Checked fields x64 | −13.17 [−13.24, −13.08] | −13.24 [−13.41, −13.12] |
| Checked fields ARM64 | −13.89 [−14.05, −13.74] | −13.24 [−13.40, −13.13] |
| Updates x64 | −14.25 [−14.45, −14.06] | −14.85 [−15.13, −14.70] |
| Updates ARM64 | −15.01 [−15.15, −14.81] | −15.07 [−15.22, −14.96] |
| Guards x64 | −6.07 [−6.14, −5.89] | −5.81 [−5.95, −5.71] |
| Guards ARM64 | −6.60 [−6.84, −6.50] | −6.34 [−6.54, −6.19] |

All 40 build intervals ended below zero against each reference, including
the 32 other jobs. Those 32 improved by 1.20–4.56% against `1e15b7d9`
and 2.54–7.80% against `1462112e`. Both pair orders favored the candidate
in every comparison. It won 7,781 of 8,040 pairs against the current seed
and 7,960 against the older seed, with no ties.

## Sensitivity to executable copies

The [first trial](fixed.md) used an earlier version of the patch and one
fixed executable per compiler. Records improved on both targets, yet
**17 of 40 jobs slowed against the current seed and 10 against the older
seed**. X64 `ojq` rose 3.37% [3.25, 3.49] against the current seed.
Repeating short runs with different copies of identical bytes also gave
different results. The [initial samples](fixed.json) are reported separately.
The final compiler checks the last byte of short names first. The change
in procedure and the change in code prevent attributing the difference
between runs to either factor alone.

In the [main study](raw.json), each round writes the three x64 compilers
and an identical second copy of `1e15b7d9` to new, equal-length paths in
random order. Every copy is verified and primed with the pinned x64 Oil
build before any measured pair. Each round has 120 separately shuffled
comparisons including 40 between the two copies of the current seed.
The candidate and first copy of the current seed each take part in two
groups. The older seed and second copy each take part in one. All invocations
are distinct. Shuffle seeds were 73551 for the first trial, 73552 for the
main pairs and 73553 for copy order.

The identical-copy control showed six intervals above zero and 34 spanning
zero. The x64 records control changed by +0.23% [0.08, 0.47]. Pair order
could matter more than the combined median. For instance, ARM64 `ofmt`
changed by −3.37% with copy A first and +4.38% with copy B first. These
effects limit confidence in small changes on this machine.

The [61-pair repeat](repeat.md) kept one set of equal-length paths and
the same four final binaries throughout. Shuffle seed 73554 gave a fresh
schedule. All 40 build intervals again favored the candidate against both
references. Records changed by −9.35% and −9.26% against `1e15b7d9`
and −9.30% and −9.06% against `1462112e` (x64, ARM64). With the candidate
first, ARM64 `many_functions-forward` changed by +0.24% against the current
seed, despite a paired median of −0.45% overall. Fifteen identical-copy
control intervals were positive, including ARM64 `ofmt` at +3.27%
[0.19, 3.87]. The [raw repeat](repeat.json) retains all samples.

## What changed

- The call frame keeps the resolved field row across argument evaluation.
  Signed context and the later type and interval checks use the same row.
  An extra positional argument still gets checked before the field-count
  error. Labels consume the already checked identifier and colon. Count,
  bound, type and update errors compute source positions on failure.
- After each argument the parser checks the separator once. A trailing
  comma still closes the call. Completion reuses the constructor or
  function descriptor before considering callbacks and output overloads.
- A direct projection saves the address of its local field interval.
  Only the same local token, an exact three-token projection and a checked
  literal or constant on the other side of a comparison can use it.
  Scope restoration and the declaration bounds on other expressions stay
  unchanged. Binding copies declared field ranges starting at one computed
  row address. Extra stack slots lose old names without creating synthetic
  scalar bindings. The existing capacity checks cover the entire value.
- Nominal and type parameter names start with uppercase letters. The type
  parser uses that fact to bypass scalar keywords. Lookup skips further
  name comparisons after finding a unique binding or field. For equal
  lengths, short names compare the last byte first. Longer names use
  unaligned eight-byte comparisons within the token, overlapping the
  last word when needed. All bytes still participate in equality.

The source grew by 2,689 bytes compared with `1e15b7d9`. The temporary
Linux compilers grew by 980 bytes on x64 and 1,028 bytes on ARM64. The
checked-in seeds and manifests are unchanged.

## Coverage and checks

The [runner](run.py) uses the [recovery](../recovery/) corpus, manifest
checks, pair scheduling and build timer. It stages source blob
`4a01789d73f4b55b798758a0beb52ad687b3308d` from local Git objects because
there are no new checked-in seeds. Both Linux hosts at each reference
revision reproduce both corresponding seeds. Both hosts at `1e15b7d9`
and both stages produce identical candidate compilers for each target.

All six compilers must agree byte for byte on 40 images. The original
34 use the pinned [compiler-cost](../compiler-cost/) digests, including
Oil and seven tool bundles from `1e0e261`. The other six come from
[three programs](cases.py) with 768 functions each. The runner checks ELF
layout, compares the Oil images with the pinned seeds and smoke-tests the
remaining executables natively or under QEMU AArch64. It checks every
subsequent image too.

| Input | Work exercised |
|---|---|
| `records` | Original 1,024 matches on an enum with a record payload, positional construction and a one-field update |
| `checked` | Positional and reordered fields with u8, u16, u32, explicit u64 bounds and bool |
| `updates` | Nested generic updates, type inference and field projection |
| `guards` | Direct and reversed comparisons, nested field proofs, checked division and u8 return bounds |

Replay additionally compares [32 focused inputs](edges.py) with the current
seed on each host. It checks complete `check --json --detail` and
`check --json --all` responses, including 29 rejections. The three
accepted programs must also produce identical images and maps on both
targets with `--map` alone and together with `--strict-borrows --must-use
--reachable`.

Separate validation of the final source passed the bootstrap suites for
records, generic records, labels, updates, narrow fields, field and match
guards, signed arithmetic, options, generics, callbacks, loop control,
call diagnostics, forward calls, lexing, constants, wildcards, must-use,
borrows, exclusive access and reachability. The records suite used its
saved expected outputs. Each Linux `ocheck` image passed 950 consecutive
seed comparisons and 477 edits in both modes. The x64 seed and x64 stage
also produced identical cross-compiler and macOS images from the new
source. No macOS execution was tested.

## Timing and limits

The [timer](../../language/run.py) covers fresh Linux x64 processes running
`build FILES... -o image --target TARGET` in an empty environment through
exit. ARM64 rows measure cross-compilation. The measurements exclude
emulation, image verification, cleanup and compiler preparation. They
do not measure application runtime. No instrumentation, filtering or
subtraction of control measurements is used.

Both baselines have independent adjacent pairs in each shuffled round.
Two warmup rounds precede each set of measured rounds. The [checker](check.py)
reports the median of `100 × (after − before) / before` and the paired
time difference separately. Individual 95% sign intervals use ranks
87 and 115 of 201, or 23 and 39 of 61. These intervals assume independent
rounds with a common median and have no adjustment for multiple comparisons.
The [tests](test_cost.py) verify the ranks and counts from raw durations.

All runs used logical CPU 11 (sibling 27) on a shared AMD Ryzen AI Max+
395, Btrfs, warm caches and the powersave governor. Frequency and competing
work were uncontrolled. The full binaries include code layout effects.
Short exploratory comparisons informed the choice of patch. Their samples
do not contribute to the reported estimates.

## Reproduce offline

Use Python 3.11+, local Git history as required by [recovery](../recovery/),
and the candidate source blob. To replay or collect, use Linux x64 with
CPU 11 available, GNU stat, an executable scratch directory and
`qemu-aarch64` on PATH or via `QEMU_AARCH64`. Set `TMPDIR` to the desired
filesystem. The default run keeps about 200 MB of compiler copies until
completion. The following checks replay the compilers and fixtures without
repeating timed rounds.

```sh
b=bench/agent/record-cost
python3 -B -m unittest bench.agent.record-cost.test_cost
python3 -B -m bench.agent.record-cost.check --replay --markdown | diff -u "$b/results.md" -
python3 -B -m bench.agent.record-cost.check --replay --markdown "$b/repeat.json" | diff -u "$b/repeat.md" -
python3 -B -m bench.agent.record-cost.check --replay --markdown "$b/fixed.json" | diff -u "$b/fixed.md" -
```

For new measurements use fresh output paths.

```sh
d=$(mktemp -d)
python3 -B -m bench.agent.record-cost.run "$d/raw.json"
python3 -B -m bench.agent.record-cost.run --repeat "$d/repeat.json"
python3 -B -m bench.agent.record-cost.run --fixed "$d/fixed.json"
python3 -B -m bench.agent.record-cost.check --markdown "$d/raw.json"
```
