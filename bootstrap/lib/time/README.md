# Calendar and time

Use [calendar.oil](calendar.oil) before your application when building with
a freestanding Oil seed. All dates use the proleptic Gregorian calendar
from January 1 of year 1 through December 31 of year 9999. A day number is
zero-based. Day 0 is a Monday and `time_day_limit()` is exclusive.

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
| `time_month_days(year, month)` | Length of month 1–12 |
| `time_leap(year)` | Boolean, false for invalid years |

All numeric inputs use `u64`. Checked functions return `ok(value)` or
`err(code)`. Code 1 means an invalid civil date or day number. Code 2
means an invalid clock reading. The clock omits leap seconds.

Run `./verify.sh` for differential checks against Python's standard
library. On Linux x64 set `QEMU_AARCH64` to a user-mode emulator for
execution on ARM64 and byte-for-byte cross checks. On ARM64 set
`QEMU_X86_64` to reverse the check. Production code uses Oil alone.
