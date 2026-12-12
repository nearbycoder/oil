"""Compile all calendar modules together and audit their effect boundaries."""

import json
import subprocess


def check_api(directory, compiler, modules):
    source = directory / 'consumer.oil'
    command = [*compiler, 'check', '--json', *modules, source]
    pure = [
        'time_from_unix(0)',
        'time_shift_months(0, false, 1, true)',
        'time_parse_stamp("2030-01-01T00:00:00Z")',
        'time_parse_rfc3339("2030-01-01T00:00:00Z")',
        'time_parse_iso_basic("20300101T000000Z")',
        'time_elapsed_seconds(0, 0, 1, 0)',
        'time_find_month_weekday(0, 1, 5, false, false)',
        'time_workdays(1, 10, 31)',
        'time_shift_workdays(0, false, 12, 31)',
        'time_fiscal_quarter(12345, 7)',
        'time_quarter_stop(9999, 4, 1)',
        'time_rounded_stamp(1, 500000000, 0, time_round_even())',
        'time_rounded_nanos(0, 12, 3, time_round_floor())',
        'time_rounded_stamp(1, 999999999, 6, time_round_ceil())',
        'time_from_unix_ticks(0, 3)',
        'time_from_unix_tick_nanos(1, 9)',
        'time_transition_local(0, 1234, 1450, 1460)',
        'time_transition_count(0, 1, 1440, 1450)',
        'time_transition_utc(0, 1, 1440, 1460, false)',
    ]
    native = [
        'time_write_unix_ticks(0, 0, 3, 0)',
        'time_read_stamp("2030-01-01T00:00:00Z", 0)',
        'time_format_stamp(0, 1, time_utc(), 0, 35)',
        'time_format_zone(0, 0, 6)',
        'time_format_date(0, 0, 10)',
        'time_format_week(0, 0, 10)',
        'time_format_ordinal(0, 0, 8)',
        'time_format_clock(0, 0, 8)',
    ]
    tests = [(pure, '', None), (pure + native, 'needs { native }', None)]
    tests.extend(([call], '', 'missing effect') for call in native)
    tests.extend(([call], 'needs { native }', 'invalid arguments') for call in [
        'time_date(2000, 2, true)',
        'time_parse_stamp(1234)',
        'time_parse_rfc3339(1234)',
        'time_parse_iso_basic(1234)',
        'time_shift_days(0, 1, 1)',
        'time_format_stamp(0, 0, 0, 0, false)',
    ])
    for calls, effects, expected in tests:
        statements = [f'let field{i} = {call};' for i, call in enumerate(calls)]
        source.write_text(f'fn main() -> unit {effects} {{\n' + '\n'.join(statements) + '\n}\n')
        output = subprocess.run(command, capture_output=True, text=True, timeout=15)
        result = json.loads(output.stdout)
        if expected is None:
            if output.returncode != 0 or not result['ok']:
                raise AssertionError((calls, output))
        elif output.returncode != 2 or result['ok'] or result['diagnostics'][0]['message'] != expected:
            raise AssertionError((calls, expected, output))
    return len(tests)
