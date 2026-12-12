# Signed streaming statistics

[statistics.oil](statistics.oil) keeps the count, exact sum, minimum and
maximum of equally weighted integer readings in four native `i64` fields.
Each update, merge and query takes constant time and space. The library
has no dependencies, effects or workspace requirements.

## Measure clock offsets

[clock.oil](clock.oil) takes one or more observed clock offsets from a
reference in whole microseconds. A negative offset means the clock is
behind. Run from the repository root on Linux x64, substituting
`oil-linux-arm64` on ARM64.

```sh
cd bootstrap/lib/statistics
d=$(mktemp -d)
../../seeds/oil-linux-x64 build --strict-borrows --must-use \
    statistics.oil clock.oil -o "$d/clock"
"$d/clock" -40 +15 12 9 2200
```

```text
samples 5
min us -40
max us 2200
mean ns 439200
trimmed mean ns 12000
```

The trimmed mean drops −40 and 2200, leaving 15, 12 and 9 µs. The
nanosecond output expresses fractional microseconds in the average.
The original readings still have microsecond resolution.

Each argument takes an optional sign and one to seven ASCII digits.
Missing, malformed or out-of-range input prints usage on stderr and
exits 2. With fewer than three samples the trimmed mean is unavailable.

## Accumulate and merge

Compile just `statistics.oil` alongside your caller. Pass signed samples
in one common unit, each between −1,000,000 and 1,000,000 inclusive.

```oil
fn combined(a: Stats, b: Stats, next: i64) -> result<StatsMean, u64> {
    let updated = try stats_push(a, next);
    let joined = try stats_merge(updated, b);
    stats_trimmed_mean(joined)
}
```

| Call | Return value |
| --- | --- |
| `stats_empty()` | `Stats(0, 0, 1000000, -1000000)`. Use `low` and `high` as measurements only when `count > 0`. |
| `stats_valid(s)` | Whether the fields describe a possible stream, including the canonical empty state |
| `stats_push(s, sample)` | `result<Stats, u64>` with one reading added |
| `stats_merge(a, b)` | `result<Stats, u64>` for both batches together. The empty state is an identity on either side. |
| `stats_mean(s)` | `result<StatsMean, u64>` for all readings |
| `stats_trimmed_mean(s)` | The same type after removing one occurrence of each extreme, even when they are equal |

Read `StatsMean.milli` in thousandths of the input unit. Both means round
once to nearest with ties to even. For example, a total of −1 over 16
samples gives −62 thousandths, and −3 over 16 gives −188. Merge the
original summaries before querying to give each reading equal weight
and trim once across the full stream.

| Error | Meaning |
| --- | --- |
| `err(34)` | Sample out of range. Checked first, including both `i64` endpoints. |
| `err(22)` | Inconsistent summary, including impossible extrema or total |
| `err(75)` | More than 9,000,000,000 readings or an arithmetic result outside its declared bounds |
| `err(61)` | Fewer than one reading for the mean or three for the trimmed mean |

Calls leave their inputs unchanged. After a full batch, the caller can
report its statistics and start a new batch with `stats_empty()`.

## Arithmetic bounds

* For a nonempty batch of size `n`, the total must lie between
  `(n - 1) * low + high` and `(n - 1) * high + low`. This accounts for
  both observed extremes. At `n = 1` it forces both to equal the sample.
* The largest absolute total is 9,000,000,000,000,000. Adding two
  summaries before checking the capacity can at most double it. Separate
  guards narrow the count and total back to the record's intervals.
* Even treating both removed extremes as independent, the trimmed
  total has magnitude at most 9,000,000,002,000,000. Scaling by 1000
  and allowing a one-unit rounding adjustment gives at most
  9,000,000,002,000,000,001, below the positive `i64` limit.
* The count guards prove a positive divisor. Signed division truncates
  toward zero. Twice the absolute remainder fits in `[0, 17999999998]`.
  When it exceeds the divisor, or equals it with an odd quotient,
  the quotient moves one unit away from zero.

## Verification

Run [verify.sh](verify.sh) with Bash and Python 3. It builds both Linux
targets and runs the host programs. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to a local emulator to run both and compare
executables and source maps produced by the two seeds.

The [probe](tests/probe.oil) merges uneven batches for all 15,625
six-reading sequences over five signed levels. It also pushes a million
readings at each endpoint and merges each batch 9,000 times to reach
capacity. The [oracle](tests/oracle.py) uses sorted samples, unbounded
integers and exact fractions. Checks cover cancellation, ties and their
neighbors, malformed summaries, overflow, signed argument parsing and
compiler rejection of unsafe arithmetic and discarded results.
