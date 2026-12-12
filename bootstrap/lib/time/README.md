# Calendar and time

Use [calendar.oil](calendar.oil) before your application when building with
a freestanding Oil seed. All dates use the proleptic Gregorian calendar
from January 1 of year 1 through December 31 of year 9999. A day number is
zero-based. Day 0 is a Monday and `time_day_limit()` is exclusive.

## Normalize log timestamps

Build the [example](example.oil) from this directory with an x64 seed.
Use `oil-linux-arm64` instead on ARM64.

```sh
../../seeds/oil-linux-x64 build calendar.oil arithmetic.oil parse.oil format.oil example.oil -o ./timestamps
./timestamps 2024-03-01T00:15:00.1200+05:45
# 2024-02-29T18:30:00.12Z
./timestamps --keep-zone 2024-03-01T00:15:00.1200+05:45
# 2024-03-01T00:15:00.12+05:45
```

Pass multiple timestamps to process them in order. An invalid argument
stops the program with status 2 and its one-based index on stderr.
Earlier output is retained.

## Calendar API

| Function | Success |
| --- | --- |
| `time_date(year, month, day)` | Day number |
| `time_fields(day)` | Decimal YYYYMMDD, e.g. 20240229 |
| `time_weekday(day)` | Monday 1 through Sunday 7 |
| `time_ordinal(day)` | Day of year, starting at 1 |
| `time_from_ordinal(year, ordinal)` | Day number, checked against the length of that year |
| `time_hms(hour, minute, second)` | Whole seconds since midnight in 0–86399 |
| `time_clock(seconds)` | Decimal HHMMSS |
| `time_at(day, seconds)` | UTC stamp in whole seconds since day 0, below `time_stamp_limit()` |
| `time_from_unix(raw)` | UTC stamp from signed Unix seconds represented by their 64-bit pattern |
| `time_unix_magnitude(stamp)` | Distance in seconds from 1970-01-01 UTC |
| `time_iso_week(day)` | Decimal YYYYWWD, e.g. 2020535 for Friday, January 1, 2021 |
| `time_from_iso_week(year, week, weekday)` | Day number, rejecting absent week 53 and spillover past year 9999 |
| `time_month_days(year, month)` | Length of month 1–12 |
| `time_leap(year)` | Boolean, false for invalid years |

All numeric inputs use `u64`. Checked functions return `ok(value)` or
`err(code)`. Code 1 means an invalid civil date or day number. Code 2
means an invalid clock reading. The clock omits leap seconds. Code 3 means a
stamp outside the supported years. For signed Unix output, print a
minus sign when `stamp < time_epoch()`, then print the magnitude.
Use `time_fields(stamp / 86400)` and `time_clock(stamp % 86400)` to
recover the UTC date and clock.

## Arithmetic

Add [arithmetic.oil](arithmetic.oil) after the calendar. In
`time_shift_days(day, backward, count)` and
`time_shift_seconds(stamp, backward, count)`, pass `true` to subtract.
The origin and result must both fit the calendar, even for zero shifts.

Use `time_shift_months(day, backward, count, clamp)` and
`time_shift_years(day, backward, count, clamp)` for calendar intervals.
To move January 31 one month forward, pass `true` for `clamp` to select
the last day of February. Passing `false` returns `err(1)` when the
day does not exist. Shifting two months at once ends on March 31.

## Elapsed time

Add [duration.oil](duration.oil) after the calendar and arithmetic files.
Use `time_elapsed_seconds(first, first_ns, last, last_ns)` and
`time_elapsed_nanos(first, first_ns, last, last_ns)` to get the whole
and fractional parts of an interval. The latter gives the remainder,
in 0–999,999,999. For example, from 10.8 s to 12.2 s the pair is
1 second and 400,000,000 nanoseconds. A negative interval produces
`err(8)`. This representation handles the entire calendar range.

To add or subtract a `u64` count of nanoseconds, call
`time_shifted_stamp(stamp, nanos, backward, count)` and
`time_shifted_nanos(stamp, nanos, backward, count)` with the same original
values. Both validate the shifted instant before returning their part.
A one-nanosecond shift from the final instant in year 9999 returns
`err(3)` in both functions.

## Fixed offsets

`time_zone(west, hours, minutes)` returns the code for an explicit
offset of up to 23 hours 59 minutes. For example, `time_zone(false, 5, 45)`
represents +05:45. Valid codes are 1440 plus signed minutes east of UTC.
Use `time_utc()` for zero offset. `time_zone(true, 0, 0)` retains the
distinct `time_unknown_zone()` code for `-00:00` and leaves the instant
unchanged.

`time_local(stamp, zone)` shifts a UTC stamp to the given wall clock.
`time_to_utc(local, zone)` reverses that shift. Both reject invalid
offsets with `err(4)` and calendar overflow with `err(3)`.
The library has no timezone database or daylight-saving rules.

## One offset change

Build with `calendar.oil arithmetic.oil transition.oil`. Supply one
UTC stamp `change` and two known offset codes. The `before` offset
applies strictly before that instant, and `after` applies from that
instant onward. These pure functions need no workspace or zone files.

- `time_transition_local(stamp, change, before, after)` returns the
  corresponding wall-clock stamp.
- `time_transition_count(local, change, before, after)` returns the
  number of representable UTC instants for a wall reading. A gap
  gives 0, an ordinary reading 1 and a repeated reading 2.
- `time_transition_utc(local, change, before, after, later)` returns
  the only valid UTC stamp or chooses between two. Pass `true` to
  select the later occurrence. A gap gives `err(10)`.

For example, suppose the offset drops from +01:00 to UTC at
`time_epoch()`. Local 00:30 on January 1, 1970 occurs twice.
`time_transition_count(62135598600, time_epoch(), 1500, 1440)`
returns `ok(2)`. The UTC choices are December 31 at 23:30 and
January 1 at 00:30. Reversing the offsets skips that reading.

Invalid stamps or a result outside the calendar return `err(3)`.
Unknown and invalid offsets return `err(4)`. The caller chooses which
change applies and supplies any historical rules.

## Parsing

Add [parse.oil](parse.oil) after the calendar and arithmetic files.
The pure functions below require the exact widths and punctuation shown.
Code 5 means malformed text. Valid syntax with an out-of-range date or
clock retains the corresponding calendar error.

| Call | Input | Success |
| --- | --- | --- |
| `time_parse_date(text)` | `2021-01-01` | Day number |
| `time_parse_ordinal(text)` | `2021-001` | Day number |
| `time_parse_week(text)` | `2020-W53-5` | Day number |
| `time_parse_clock(text)` | `23:59:59` | Seconds since midnight |
| `time_parse_zone(text)` | `Z`, `+05:45` or `-00:00` | Fixed zone code |
| `time_parse_stamp(text)` | `2024-03-01T00:15:00+05:45` | UTC stamp |
| `time_parse_stamp_zone(text)` | Same timestamp | Original zone code |
| `time_parse_nanos(text)` | `1970-01-01T00:00:00.000000001Z` | Nanoseconds within that second |

The timestamp profile requires a zone. Uppercase and lowercase T and Z
are accepted. The optional decimal fraction has 1–9 digits and no rounding.
The stamp contains whole seconds. Use `time_parse_nanos` for the remainder
(zero when absent). The full string is limited to 35 bytes.
Code 6 means an overlong fraction within that limit.
All three projections check the entire input, including the
UTC year after applying the offset. The local example above maps to
February 29 at 18:30 UTC.

`time_read_stamp(text, start)` requires `native`. On success it returns
`ok(stamp)` and stores nanoseconds at `start` and the original zone at
`start + 1`. Invalid text leaves the cells untouched. Code 7 means the
two cells do not fit.

### Parse all fields in one pure call

Build with `calendar.oil arithmetic.oil parse.oil` and
[timestamp.oil](timestamp.oil). Both functions return
`result<Timestamp, u64>` without workspace cells or effects. On success
the record contains `stamp` (whole UTC seconds since day 0), `nanos`
(0–999,999,999) and `zone` (the input offset code).

| Function | Example input | Accepted profile |
| --- | --- | --- |
| `time_parse_rfc3339(text)` | `1970-01-01T05:45:00.1200+05:45` | The RFC 3339 subset used by `time_parse_stamp` above |
| `time_parse_iso_basic(text)` | `19700101T054500.1200+0545` | ISO 8601 basic calendar date, time and offset |

Both examples yield `stamp = time_epoch()`, `nanos = 120000000` and
`zone = 1785`. Use the fields directly in a pure function.

```oil
fn local_day(text: bytes) -> result {
    let t = try time_parse_iso_basic(text);
    let local = try time_local(t.stamp, t.zone);
    ok(local / 86400)
}
```

The basic form requires `YYYYMMDDThhmmss`, optionally a period and
1–9 ASCII digits, then `Z`, `+hhmm` or `-hhmm`. Use uppercase `T` and
`Z`. The maximum length is 30 bytes. It rejects mixed punctuation,
missing offsets and surrounding whitespace with `err(5)`. Within the
length limit, more than nine fractional digits produce `err(6)`.
`+0000` means UTC. The basic profile requires a known offset and
rejects `-0000` with `err(4)`. The RFC 3339 parser preserves `-00:00`.

Both profiles check the entire timestamp, including the calendar limits
after applying the offset. They reject year zero, 24:00 and leap seconds.

## Formatting

Add [format.oil](format.oil) after the calendar and arithmetic files.
`time_format_date(day, start, capacity)`, `time_format_week(day, start, capacity)`
and `time_format_ordinal(day, start, capacity)` produce the corresponding
date text above. Use `time_format_clock(seconds, start, capacity)` for
clock text.

Each formatter needs `native`. Supply a span of workspace cells. On
success `ok(width)` gives the number of cells written, one ASCII byte
per cell, without a trailing NUL. An error leaves all cells untouched.
Code 7 indicates a short or invalid destination span. The entire
capacity must fit the workspace, even if fewer cells would be written.

`time_format_zone(zone, start, capacity)` and
`time_format_stamp(stamp, nanos, zone, start, capacity)` emit an uppercase
`Z` for UTC, `-00:00` for an unknown zone and signed hours and minutes
otherwise. Supply at most 999,999,999 nanoseconds, or receive `err(6)`.
Fractional trailing zeros are removed. A capacity of 35 cells is enough
for any supported stamp with its fraction and offset.

## Monthly schedules

Build with `calendar.oil arithmetic.oil schedule.oil`. Both functions are
pure and need no workspace. Weekdays run from Monday 1 to Sunday 7.
Count an occurrence from 1 to 5, starting at the end of the month when
`from_end` is true.

- `time_month_weekday(year, month, weekday, nth, from_end)` returns a
  day number. For example, `time_month_weekday(2024, 2, 4, 1, true)`
  selects the last Thursday, February 29.
- `time_find_month_weekday(day, weekday, nth, from_end, backward)`
  searches strictly before or after `day`, skipping months without that
  occurrence. From February 29, 2024, the next fifth Thursday is May 30.
  At most 13 months are inspected.

Invalid inputs, absent occurrences and searches beyond the calendar
return `err(1)`.

## Workdays

Also in `schedule.oil`, choose a repeating week using bits 0 through 6
for Monday through Sunday. For example, 31 selects Monday to Friday
and 96 selects weekends. Masks outside 1–127 return `err(9)`.
There are no holiday exceptions.

- `time_workdays(first, stop, mask)` counts selected days in
  `[first, stop)`. Both boundaries may equal `time_day_limit()`.
  A reversed interval returns `err(8)`.
- `time_shift_workdays(day, backward, count, mask)` excludes the starting
  day for positive counts. A zero shift preserves any valid date.
  For example, `time_shift_workdays(4, false, 1, 31)` moves the first
  Friday to Monday, day 7.

Calendar overflow returns `err(1)`. Both functions use whole weeks and
a bounded partial week calculation regardless of the interval length.
They are pure and require no workspace.

## Fiscal quarters

Build with `calendar.oil fiscal.oil`. Choose a starting month from 1 to
12. A fiscal year starts on that month's first day and takes its name
from the starting year. Each quarter spans three calendar months.

- `time_fiscal_quarter(day, first_month)` gives decimal YYYYQ. With
  April as month 1 of the fiscal year, February 29, 2024 maps to
  `20234`, quarter 4 of the fiscal year starting in 2023.
- `time_quarter_start(year, quarter, first_month)` returns the first
  day of a quarter numbered 1 to 4. With the same example,
  `time_quarter_start(2023, 4, 4)` selects January 1, 2024.
- `time_quarter_stop(year, quarter, first_month)` returns the exclusive
  end, April 1, 2024 in this case. The result may be `time_day_limit()`.

Each function independently checks its inputs and requested result.
Invalid values, a fiscal year label before year 1 or an unrepresentable
boundary return `err(1)`. A partial final quarter can have a valid
start and no representable stop. These functions are pure and require
no workspace.

## Subsecond rounding

Build with `calendar.oil precision.oil`. Call
`time_rounded_stamp(stamp, nanos, digits, mode)` and
`time_rounded_nanos(stamp, nanos, digits, mode)` with identical original
arguments. The results are whole seconds and nanoseconds, ready for
`time_format_stamp`. Choose 0 to 9 decimal places of seconds.
For example, `digits = 3` gives millisecond precision.

- `time_round_floor()` rounds toward the earlier instant.
- `time_round_ceil()` rounds toward the later instant.
- `time_round_even()` chooses the nearest instant and breaks ties toward
  an even last retained digit. At zero places, 1.5 and 2.5 seconds both
  round to 2.

Exact instants stay unchanged. Both functions check carries, including
the final second of year 9999. A stamp outside the calendar returns
`err(3)`. Invalid nanoseconds, precision or mode return `err(6)`.
Rounding is pure and needs no workspace. Formatting still strips
trailing zeros.

## Signed Unix ticks

Build with `calendar.oil ticks.oil`. A tick count is a signed 64-bit
Unix timestamp passed as its `u64` bit pattern. Set `digits` from 0 to
9 to specify decimal places of seconds. Use 3 for milliseconds, 6 for
microseconds and 9 for nanoseconds.

- `time_from_unix_ticks(raw, digits)` and
  `time_from_unix_tick_nanos(raw, digits)` are pure. Both check the
  entire instant. For example, raw `18446744073709551615` with 3 places
  means −1 ms, yielding `time_epoch() - 1` and 999,000,000 ns.
- `time_write_unix_ticks(stamp, nanos, digits, start)` needs `native`.
  It writes the exact signed bit pattern into one workspace cell at
  `start` and returns `ok(1)`. Errors leave the cell unchanged.
  The full 64-bit result fits in a cell, including −2⁶³.

Code 3 means a calendar or signed tick count overflow. Nanosecond
counts cover a smaller range than the calendar. Code 6 means invalid
digits, invalid nanoseconds or precision loss. Round explicitly first
to permit lossy conversion. Code 7 means an invalid destination.

## Tests

Run `./verify.sh` for differential checks against Python's standard
library. The tests cover every day across one 400-year cycle, including
ISO week-year boundaries, all supported minute offsets and an unknown
offset. They check basic and extended timestamps against UTC, including
midnight crossings on leap day, and reparse both UTC and local
canonical output. Additional comparisons cover weekday
recurrences, all 127 workweek masks, every fiscal starting month, decimal
rounding ties, signed tick limits and local gaps and folds. Compiler
checks build all time modules together and verify that pure callers can
use calendar math, timestamp records and intervals. Workspace reads,
formatting and writing signed ticks require the explicit `native` effect.

On Linux x64 set `QEMU_AARCH64` to a user-mode emulator for
execution on ARM64 and byte-for-byte cross checks. On ARM64 set
`QEMU_X86_64` to reverse the check. Production code uses Oil alone.
